"""Recall, answer quality and latency on 100,000 or more real passages with answers marked by people.

    python -m benchmarks.use_cases.labelled_questions embed --work DIR --data DATA --rows 150000 \\
        --embed-url http://127.0.0.1:8080/v1 --model NAME --dims 1024
    python -m benchmarks.use_cases.labelled_questions exact --work DIR --data DATA --rows 150000 ...
    python -m benchmarks.use_cases.labelled_questions load --work DIR --data DATA --rows 150000 ...
    python -m benchmarks.use_cases.labelled_questions search --work DIR --data DATA --rows 150000 ... \\
        --server-env REEF_ANN_PROBES=64

DATA holds `corpus.jsonl` and `queries.jsonl` ({"_id", "text"} a line) and `test.tsv` (query, passage and
score, with a heading) in the form of https://github.com/beir-cellar/beir. It was written for its Quora set:
questions that people asked, and for each the ones that people marked as the same question.

The passages are all the marked ones and a random choice of the others. `embed` can be stopped and continued.
`exact` finds the true nearest passages, `load` writes the database once, and `search` measures it under
different settings.
"""

import argparse
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np

from benchmarks.harness import Server
from benchmarks.use_cases import real_embeddings as base

PART = 4096


def lines(path):
    """The ids and texts of a file of the set."""
    with open(path) as file:
        return {str(item["_id"]): item["text"] for item in map(json.loads, file)}


class Labelled:
    """The chosen passages, the chosen questions and the places of the passages that answer them."""

    def __init__(self, args):
        rng = np.random.default_rng(args.seed)
        passages, questions = lines(args.data / "corpus.jsonl"), lines(args.data / "queries.jsonl")
        marked = {}
        with open(args.data / "test.tsv") as file:
            for row in list(csv.reader(file, delimiter="\t"))[1:]:
                if int(row[2]) > 0 and row[1] in passages:
                    marked.setdefault(row[0], set()).add(row[1])
        needed = set().union(*marked.values())
        others = sorted(passages.keys() - needed)
        more = max(0, args.rows - len(needed))
        chosen = sorted(needed) + [others[i] for i in rng.permutation(len(others))[:more]]
        place = {name: i for i, name in enumerate(chosen)}
        asked = [sorted(marked)[i] for i in rng.permutation(len(marked))[: args.questions]]
        self.passages = [passages[name] for name in chosen]
        self.questions = [questions[name] for name in asked]
        self.wanted = [{place[name] for name in marked[name_of]} for name_of in asked]


def embedded(args, name, texts):
    """The vectors of some texts, from the parts kept on disk and the embedding server."""
    folder = args.work / f"{name}-{args.rows}-{args.seed}"
    folder.mkdir(parents=True, exist_ok=True)
    tokens, start, sent = 0, time.perf_counter(), 0
    with (
        httpx.Client(base_url=args.embed_url, timeout=120) as client,
        ThreadPoolExecutor(args.concurrency) as pool,
    ):
        for first in range(0, len(texts), PART):
            path = folder / f"{first:08}.npy"
            if path.exists():
                continue
            part = texts[first : first + PART]
            batches = [part[at : at + args.batch] for at in range(0, len(part), args.batch)]
            answers = list(pool.map(lambda batch: base.embed_batch(client, args, batch), batches))
            np.save(path, np.array([v for vectors, _, _ in answers for v in vectors], np.float32))
            tokens += sum(count for _, count, _ in answers)
            sent += len(part)
    seconds = time.perf_counter() - start
    vectors = np.concatenate([np.load(path) for path in sorted(folder.glob("*.npy"))])
    return vectors, {"sent": sent, "tokens": tokens, "seconds": round(seconds, 1)}


def nearest_ten(vectors, asked, block=10_000):
    """The places of the ten nearest vectors of each question, nearest first, with ties for the last."""
    norms = base.Exact(vectors).norms
    asked = np.asarray(asked, np.float64)
    asked = (asked / np.linalg.norm(asked, axis=1, keepdims=True)).T
    parts = [
        vectors[first : first + block].astype(np.float64) @ asked / norms[first : first + block, None]
        for first in range(0, len(vectors), block)
    ]
    distances = 1 - np.concatenate(parts)
    cutoffs = np.partition(distances, 9, axis=0)[9] + 1e-7
    near = [
        np.flatnonzero(column <= cutoff) for column, cutoff in zip(distances.T, cutoffs, strict=True)
    ]
    return [ids[np.argsort(distances[ids, i], kind="stable")].tolist() for i, ids in enumerate(near)]


def embed(args):
    """Embed what has no kept vector."""
    found = Labelled(args)
    _, passages = embedded(args, "passages", found.passages)
    _, questions = embedded(args, "questions", [args.query_prefix + q for q in found.questions])
    return {"passages": passages, "questions": questions}


def exact(args):
    """Find the ten nearest passages of each question, and how well they answer it."""
    found = Labelled(args)
    vectors, _ = embedded(args, "passages", found.passages)
    asked, _ = embedded(args, "questions", [args.query_prefix + q for q in found.questions])
    nearest = nearest_ten(vectors, asked)
    (args.work / "labelled-nearest.json").write_text(json.dumps(nearest))
    return {"questions": len(asked)} | base.quality([ids[:10] for ids in nearest], found.wanted)[0]


def load(args):
    """Write the database."""
    found = Labelled(args)
    vectors, _ = embedded(args, "passages", found.passages)
    rows = [
        {"id": i, "text": text, "source": f"part {i % 10}", "document": "quora"}
        for i, text in enumerate(found.passages)
    ]
    with Server(base.fresh(args, "labelled"), base.environment(args)) as server:
        space = base.connect(server).namespace("documentation")
        took = base.write(space, rows, vectors, base.text_schema(args), size=2000)
        waited = base.settle(server)
        size = server.disk()
    return {
        "rows": len(rows),
        "write_seconds": round(took, 1),
        "settle_seconds": round(waited, 1),
        "database_mb": round(size / 1e6),
    }


def search(args):
    """Recall against the exact answers, quality against the marked ones, and latency."""
    found = Labelled(args)
    asked, _ = embedded(args, "questions", [args.query_prefix + q for q in found.questions])
    nearest = json.loads((args.work / "labelled-nearest.json").read_text())[: args.ask]
    questions, asked, wanted = found.questions[: args.ask], asked[: args.ask], found.wanted[: args.ask]
    result = {"server_env": args.server_env}
    with Server(args.work / "labelled", base.environment(args)) as server:
        space = base.connect(server).namespace("documentation")
        base.settle(server)
        for kind in args.kinds:
            specs = [
                base.body(kind, vector.tolist(), question)
                for question, vector in zip(questions, asked, strict=True)
            ]
            base.ask(space, specs[0])
            answers = [base.ask(space, spec) for spec in specs]
            rankings = [ids for _, ids in answers]
            result[kind] = base.quality(rankings, wanted)[0] | base.summary([s for s, _ in answers])
            if kind == "vector":
                recalls = [base.found(a, b) for a, b in zip(rankings, nearest, strict=True)]
                result[kind] |= {
                    "plan": base.plan(server, specs[0]),
                    "recall@10": round(float(np.mean(recalls)), 4),
                    "worst": round(min(recalls), 2),
                    "questions_below_half": sum(recall < 0.5 for recall in recalls),
                    "questions_without_any": sum(recall == 0 for recall in recalls),
                }
        result["metrics"] = [
            line
            for line in server.client.get("/metrics").text.splitlines()
            if line.startswith("reef_ann_recall")
        ]
        result |= server.memory()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--embed-url", required=True, help="OpenAI-compatible server, up to /v1")
    parser.add_argument("--model", required=True, help="Embedding model")
    parser.add_argument("--dims", type=int, required=True, help="Size of its vectors")
    parser.add_argument("--query-prefix", default="", help="Instruction before each question")
    parser.add_argument("--rows", type=int, default=150_000)
    parser.add_argument("--questions", type=int, default=500)
    parser.add_argument("--ask", type=int, help="Ask only so many of the questions in `search`")
    parser.add_argument("--batch", type=int, default=64, help="Texts per embedding request")
    parser.add_argument("--concurrency", type=int, default=2, help="Embedding requests at a time")
    parser.add_argument("--kinds", nargs="+", default=["vector"], choices=["vector", "bm25", "hybrid"])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--server-env", action="append", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    args.query_prefix = args.query_prefix.replace("\\n", "\n")
    args.work.mkdir(parents=True, exist_ok=True)
    print(json.dumps(PHASES[args.phase](args), indent=1))


PHASES = {"embed": embed, "exact": exact, "load": load, "search": search}

if __name__ == "__main__":
    main()
