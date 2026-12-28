"""Measure how well Ask the experts finds the right people.

Asks every question in corpus/minds-eval.yaml through the running app and checks who was
chosen against who should have been:

  * found first: an expected person is the first one chosen,
  * found in the top 4: an expected person is among the four people searched,
  * mean reciprocal rank: 1 / position of the first expected person (0 if not in the list),
  * per index: how often each company-wide index alone puts an expected person in its top 4,
  * passages: how often the final passages include one from an expected person,
  * declined: off-topic questions (expect: []) where the brain did not answer.

With the offline stand-in model the embeddings are word hashes, so these numbers measure
the plumbing and the keyword side well and the meaning side poorly. Run it again with
real Ollama models to measure the real thing.

    uv run python devtools/mind_eval.py --url http://localhost:8000 --out ../docs/minds-eval.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Callable

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PERSON = "sofia.marchetti"
TOP = 4


def load_questions(path: Path | None = None) -> list[dict]:
    return yaml.safe_load((path or ROOT / "corpus" / "minds-eval.yaml").read_text())["questions"]


def evaluate(ask: Callable[[str, str], dict], questions: list[dict]) -> dict:
    rows = []
    leg_hits: dict[str, int] = {}
    for item in questions:
        person = item.get("as", DEFAULT_PERSON)
        expect = set(item["expect"])
        r = ask(person, item["q"])
        order = [c["mind"] for c in r["candidates"]]
        chosen = [c["mind"] for c in r["candidates"] if c["chosen"]]
        if not expect:
            rows.append({"q": item["q"], "as": person, "expect": [], "chosen": chosen, "declined": not r.get("answer"),
                         "matched_terms": r.get("matched_terms", [])})
            continue
        position = next((i for i, m in enumerate(order, 1) if m in expect), None)
        for leg in r["legs"]:
            if expect & {h["mind"] for h in leg["hits"][:TOP]}:
                leg_hits[leg["key"]] = leg_hits.get(leg["key"], 0) + 1
        rows.append({
            "q": item["q"], "as": person, "expect": sorted(expect), "chosen": chosen,
            "first": bool(chosen) and chosen[0] in expect,
            "top": bool(expect & set(chosen[:TOP])),
            "rr": round(1 / position, 3) if position else 0.0,
            "passage": any(p["mind"] in expect for p in r["passages"]),
        })
    scored = [r for r in rows if r["expect"]]
    off = [r for r in rows if not r["expect"]]
    n = len(scored) or 1
    return {
        "ran_at": time.strftime("%Y-%m-%d %H:%M"),
        "questions": len(rows),
        "found_first": round(sum(r["first"] for r in scored) / n, 3),
        "found_top4": round(sum(r["top"] for r in scored) / n, 3),
        "mrr": round(sum(r["rr"] for r in scored) / n, 3),
        "passage_recall": round(sum(r["passage"] for r in scored) / n, 3),
        "per_index_top4": {k: round(v / n, 3) for k, v in sorted(leg_hits.items())},
        "declined": f"{sum(r['declined'] for r in off)} of {len(off)}",
        "misses": [{"q": r["q"], "expect": r["expect"], "chosen": r["chosen"]} for r in scored if not r["top"]],
        "rows": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--out", default="")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    client = httpx.Client(base_url=args.url, timeout=600)

    def ask(person: str, question: str) -> dict:
        r = client.post("/api/minds/search", headers={"x-person": person}, json={"question": question})
        r.raise_for_status()
        return r.json()

    status = client.get("/api/status").json()
    report = evaluate(ask, load_questions())
    o = status.get("ollama", {})
    report["models"] = {"chat": o.get("chat_model"), "embedding": o.get("embedding_model"), "server": o.get("url")}
    if args.note:
        report["note"] = args.note
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
