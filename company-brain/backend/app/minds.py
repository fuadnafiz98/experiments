"""Ask the experts: two-stage retrieval over one small index per person.

The shape follows Delphi's search on turbopuffer, rebuilt with open-source parts:

* Every person has a mind: their own LanceDB table with their notes and every passage
  from a document that names them. Most minds are tiny and stay cold: a table is only
  files under MINDS_URI (a folder, or s3:// for object storage), and nothing is loaded
  until someone asks that person.
* Three company-wide indexes stay warm: content and themes, people and bios, and work
  history. A question searches all three in parallel. Each search is hybrid (vector plus
  full-text, both inside LanceDB) with its own fusion, and the people they point to are
  merged with reciprocal rank fusion.
* The chosen minds are then searched in parallel, the passages are reranked together,
  and the local model answers with citations.

Every search is filtered to the departments the asking person can read. Withheld
passages are counted by department name only; their text never leaves the store.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import threading
import time
from collections import OrderedDict
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import lancedb
import yaml
from lancedb.index import FTS
from lancedb.embeddings import TextEmbeddingFunction, get_registry, register
from lancedb.pydantic import LanceModel, Vector
from lancedb.rerankers import LinearCombinationReranker, RRFReranker

from .audit import audit
from .directory import ADMIN_ID, directory
from .jobs import Job
from .settings import settings

META_TABLES = {
    "content": "meta__content",
    "people": "meta__people",
    "work": "meta__work",
}
LEGS = [
    {"key": "content", "label": "Content and themes", "fusion": "Reciprocal rank fusion"},
    {"key": "people", "label": "People and bios", "fusion": "Weighted, 70% keyword"},
    {"key": "work", "label": "Work history", "fusion": "Reciprocal rank fusion"},
]
RRF_K = 60
# Documents that name many people are directories (an org chart, an overview). They do
# not say anything about one person, so they are left out of every mind.
DIRECTORY_DOC_PEOPLE = 6
HISTOGRAM = [(1, 10), (11, 100), (101, 1000), (1001, 10_000), (10_001, 100_000), (100_001, 1_000_000), (1_000_001, 10_000_000)]


@register("brain-ollama")
class OllamaEmbeddings(TextEmbeddingFunction):
    """LanceDB embedding function backed by the local Ollama embed endpoint.

    Registered with LanceDB, so the table embeds text itself on add and on search,
    like turbopuffer's built-in embeddings."""

    name: str = "nomic-embed-text:latest"
    host: str = "http://localhost:11434"
    _dims: int | None = None

    def ndims(self) -> int:
        if self._dims is None:
            self._dims = len(self.generate_embeddings(["dimension probe"])[0])
        return self._dims

    def generate_embeddings(self, texts) -> list[list[float]]:
        out: list[list[float]] = []
        texts = [t if t else " " for t in texts]
        for i in range(0, len(texts), 64):
            r = httpx.post(f"{self.host}/api/embed", json={"model": self.name, "input": texts[i:i + 64]}, timeout=300)
            r.raise_for_status()
            out.extend(r.json()["embeddings"])
        return out


def _schema(fn: OllamaEmbeddings):
    class Row(LanceModel):
        text: str = fn.SourceField()
        vector: Vector(fn.ndims()) = fn.VectorField()  # type: ignore[valid-type]
        mind: str
        dataset: str
        doc: str
        title: str
        kind: str

    return Row


def _sql_list(values: list[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]+", text)]


def _passages(text: str, limit: int = 700) -> list[tuple[str, str]]:
    """Split a document into (section title, passage) pairs at headings and paragraphs."""
    title, section, out, buf = "", "", [], ""
    for block in re.split(r"\n\s*\n", text.strip()):
        block = block.strip()
        if not block:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)", block)
        if heading and "\n" not in block:
            if buf:
                out.append((section or title, buf))
                buf = ""
            if heading.group(1) == "#" and not title:
                title = heading.group(2).strip()
            section = heading.group(2).strip()
            continue
        if buf and len(buf) + len(block) > limit:
            out.append((section or title, buf))
            buf = ""
        buf = f"{buf}\n\n{block}" if buf else block
    if buf:
        out.append((section or title, buf))
    return out


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


class TableCache:
    """Open table handles with least-recently-used eviction. Pinned tables never leave.

    A mind that is not in the cache is cold: it is only files in the store. Opening it
    and running its first query loads its manifest and indexes; that is the cold cost
    the interface shows next to each mind."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.handles: OrderedDict[str, Any] = OrderedDict()
        self.pinned: set[str] = set()
        self.lock = threading.Lock()
        self.last: dict[str, dict] = {}

    def get(self, db, name: str) -> tuple[Any, bool]:
        with self.lock:
            if name in self.handles:
                self.handles.move_to_end(name)
                return self.handles[name], False
        table = db.open_table(name)
        with self.lock:
            self.handles[name] = table
            self.handles.move_to_end(name)
            while len(self.handles) > self.capacity:
                victim = next((k for k in self.handles if k not in self.pinned), None)
                if victim is None:
                    break
                self.handles.pop(victim)
        return table, True

    def state(self, name: str) -> str:
        if name in self.pinned:
            return "pinned"
        return "warm" if name in self.handles else "cold"

    def drop(self, name: str) -> None:
        with self.lock:
            self.handles.pop(name, None)
            self.pinned.discard(name)

    def cool(self) -> int:
        with self.lock:
            victims = [k for k in self.handles if k not in self.pinned]
            for k in victims:
                self.handles.pop(k)
        return len(victims)


class MindStore:
    def __init__(self) -> None:
        self.uri = settings.minds_uri
        self.cache = TableCache(settings.minds_cache_size)
        self._db = None
        self._fn: OllamaEmbeddings | None = None
        self.manifest: dict = {}
        self._load_manifest()

    # ------------------------------------------------------------ plumbing

    @property
    def local_dir(self) -> Path | None:
        return None if "://" in self.uri else Path(self.uri)

    @property
    def manifest_path(self) -> Path:
        return settings.data_dir / "minds-manifest.json"

    def _load_manifest(self) -> None:
        try:
            self.manifest = json.loads(self.manifest_path.read_text())
        except (OSError, ValueError):
            self.manifest = {}

    def _save_manifest(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(self.manifest, indent=1))

    @property
    def ready(self) -> bool:
        return bool(self.manifest.get("minds"))

    def db(self):
        if self._db is None:
            if self.local_dir:
                self.local_dir.mkdir(parents=True, exist_ok=True)
            self._db = lancedb.connect(self.uri)
        return self._db

    def fn(self) -> OllamaEmbeddings:
        if self._fn is None:
            self._fn = get_registry().get("brain-ollama").create(name=settings.minds_embedding_model, host=settings.ollama_url)
        return self._fn

    def _create(self, name: str, rows: list[dict]):
        # Drop first: overwriting keeps the old versions on disk, and a rebuild would double the size.
        try:
            self.db().drop_table(name)
        except Exception:
            pass
        table = self.db().create_table(name, schema=_schema(self.fn()))
        if rows:
            table.add(rows)
            table.create_index("text", config=FTS(), replace=True)
        return table

    # --------------------------------------------------------------- build

    def profiles(self) -> list[dict]:
        path = settings.corpus_dir / "minds.yaml"
        if not path.exists():
            return []
        return yaml.safe_load(path.read_text()).get("people", [])

    async def build(self, job: Job, brain) -> None:
        """Build every mind and the three company-wide indexes from the stored documents."""
        job.start("profiles")
        people = self.profiles()
        if not people:
            raise RuntimeError("corpus/minds.yaml has no people.")
        known = set(directory.state.datasets)
        for p in people:
            if p["department"] not in known:
                raise RuntimeError(f"{p['name']}: department '{p['department']}' is not a dataset.")
        job.done("profiles", f"{len(people)} people from minds.yaml")

        job.start("minds")
        names = {p["slug"]: [p["name"], p["name"].removeprefix("Dr. ")] for p in people}
        rows: dict[str, list[dict]] = {p["slug"]: [] for p in people}
        linked: dict[str, set[str]] = {p["slug"]: set() for p in people}
        skipped: list[str] = []
        for name, info in directory.state.datasets.items():
            if info.memory_of or not info.id:
                continue
            for doc in await brain.documents(name):
                text = brain.read_text(doc)
                if not text:
                    continue
                named = [s for s, forms in names.items() if any(f in text for f in forms)]
                if len(named) > DIRECTORY_DOC_PEOPLE:
                    skipped.append(doc["name"])
                    continue
                for section, passage in _passages(text):
                    for s in named:
                        rows[s].append({"text": passage, "mind": s, "dataset": name, "doc": doc["name"],
                                        "title": section or doc["name"], "kind": "document"})
                for s in named:
                    linked[s].add(f"{name}/{doc['name']}")
        for p in people:
            for note in p.get("notes", []):
                rows[p["slug"]].append({"text": note["text"], "mind": p["slug"], "dataset": p["department"],
                                        "doc": f"note-{p['slug']}", "title": note["title"], "kind": "note"})

        built: dict[str, dict] = {}
        for i, p in enumerate(people, 1):
            s = p["slug"]
            table_name = f"mind__{s}"
            t0 = time.perf_counter()
            await asyncio.to_thread(self._create, table_name, rows[s])
            self.cache.drop(table_name)
            built[s] = {
                "slug": s, "name": p["name"], "title": p["title"], "department": p["department"],
                "table": table_name, "rows": len(rows[s]),
                "documents": len(linked[s]) + len(p.get("notes", [])),
                "datasets": sorted({r["dataset"] for r in rows[s]}),
                "bytes": _dir_size(self.local_dir / f"{table_name}.lance") if self.local_dir else 0,
                "build_ms": round((time.perf_counter() - t0) * 1000),
            }
            job.step("minds").detail = f"{i} of {len(people)} minds"
        job.done("minds", f"{len(people)} minds, {sum(len(r) for r in rows.values())} passages")

        job.start("meta")
        content = [dict(r) for rs in rows.values() for r in rs]
        for p in people:
            if p.get("themes"):
                content.append({"text": f"{p['name']} works on " + ", ".join(p["themes"]) + ".", "mind": p["slug"],
                                "dataset": "company_wide", "doc": f"profile-{p['slug']}", "title": "Themes", "kind": "theme"})
        bios = [{"text": f"{p['name']}, {p['title']}. {p.get('bio', '')}", "mind": p["slug"], "dataset": "company_wide",
                 "doc": f"profile-{p['slug']}", "title": "Profile", "kind": "profile"} for p in people]
        work = [{"text": f"{w['period']}: {w['text']}", "mind": p["slug"], "dataset": "company_wide",
                 "doc": f"profile-{p['slug']}", "title": "Work history", "kind": "work"}
                for p in people for w in p.get("work", [])]
        sizes = {}
        for key, rows_ in (("content", content), ("people", bios), ("work", work)):
            name = META_TABLES[key]
            self.cache.drop(name)
            await asyncio.to_thread(self._create, name, rows_)
            sizes[key] = {"table": name, "rows": len(rows_),
                          "bytes": _dir_size(self.local_dir / f"{name}.lance") if self.local_dir else 0}
        self.manifest = {"built": time.time(), "minds": built, "meta": sizes, "skipped_directory_docs": sorted(set(skipped)),
                         "embedding_model": settings.minds_embedding_model, "uri": self.uri}
        self._save_manifest()
        await self.warm_meta()
        job.done("meta", f"{len(content) + len(bios) + len(work)} rows in 3 indexes, kept warm")
        audit.record(ADMIN_ID, "build_minds", datasets=[], minds=len(built))

    async def warm_meta(self) -> None:
        if not self.ready:
            return
        for name in META_TABLES.values():
            self.cache.pinned.add(name)
            table, _ = await asyncio.to_thread(self.cache.get, self.db(), name)
            await asyncio.to_thread(lambda: table.search("warm up", query_type="hybrid").rerank(RRFReranker()).limit(1).to_list())

    # -------------------------------------------------------------- search

    def _hybrid(self, table_name: str, query: str, readable: list[str] | None, limit: int, reranker,
                vector: list[float] | None = None) -> tuple[list[dict], bool, float]:
        """One hybrid search. Pass the query vector when you have it, so a fan-out embeds the question once."""
        t0 = time.perf_counter()
        table, cold = self.cache.get(self.db(), table_name)
        q = table.search(query_type="hybrid").vector(vector).text(query) if vector is not None else table.search(query, query_type="hybrid")
        if readable is not None:
            q = q.where(f"dataset IN ({_sql_list(readable)})", prefilter=True)
        rows = q.rerank(reranker).limit(limit).to_list()
        ms = (time.perf_counter() - t0) * 1000
        self.cache.last[table_name] = {"ms": round(ms, 1), "cold": cold, "at": time.time()}
        return rows, cold, ms

    async def _leg(self, leg: dict, query: str, vector: list[float], readable: list[str], limit: int) -> dict:
        reranker = LinearCombinationReranker(weight=0.3) if leg["key"] == "people" else RRFReranker()
        rows, cold, ms = await asyncio.to_thread(self._hybrid, META_TABLES[leg["key"]], query, readable, limit, reranker, vector)
        ranked: list[dict] = []
        for r in rows:
            if any(h["mind"] == r["mind"] for h in ranked):
                continue
            ranked.append({"mind": r["mind"], "name": self._profile(r["mind"])["name"], "rank": len(ranked) + 1, "title": r["title"], "doc": r["doc"],
                           "dataset": r["dataset"], "kind": r["kind"], "text": r["text"][:240]})
        return {**leg, "ms": round(ms, 1), "cold": cold, "hits": ranked}

    async def _ask_mind(self, slug: str, query: str, vector: list[float], readable: list[str], per_mind: int) -> dict:
        table = self.manifest["minds"][slug]["table"]
        rows, cold, ms = await asyncio.to_thread(self._hybrid, table, query, readable, per_mind, RRFReranker(), vector)
        # Same search without the filter, to name the departments whose passages were held back.
        everything, _, _ = await asyncio.to_thread(self._hybrid, table, query, None, per_mind, RRFReranker(), vector)
        withheld: dict[str, int] = {}
        for r in everything:
            if r["dataset"] not in readable:
                withheld[r["dataset"]] = withheld.get(r["dataset"], 0) + 1
        return {"mind": slug, "ms": round(ms, 1), "cold": cold, "passages": [
            {"text": r["text"], "title": r["title"], "doc": r["doc"], "dataset": r["dataset"], "kind": r["kind"],
             "vector": r["vector"], "score": round(float(r.get("_relevance_score", 0)), 5)} for r in rows],
            "withheld": [{"dataset": d, "count": n} for d, n in sorted(withheld.items())]}

    async def search(self, person: str, question: str, readable: list[str], candidates: int = 4,
                     per_mind: int = 4, answer: bool = True) -> dict:
        if not self.ready:
            raise LookupError("The expert index is not built yet.")
        timings: dict[str, float] = {}
        t0 = time.perf_counter()
        vector = (await asyncio.to_thread(self.fn().generate_embeddings, [question]))[0]
        timings["embed"] = round((time.perf_counter() - t0) * 1000, 1)

        # Stage 1: three hybrid searches in parallel over the always-warm indexes.
        t1 = time.perf_counter()
        legs = await asyncio.gather(*(self._leg(leg, question, vector, readable, 24) for leg in LEGS))
        timings["indexes"] = round((time.perf_counter() - t1) * 1000, 1)

        # Fuse the people each leg points to with reciprocal rank fusion.
        fused: dict[str, dict] = {}
        for leg in legs:
            for hit in leg["hits"]:
                entry = fused.setdefault(hit["mind"], {"mind": hit["mind"], "score": 0.0, "ranks": {}, "why": hit})
                entry["score"] += 1.0 / (RRF_K + hit["rank"])
                entry["ranks"][leg["key"]] = hit["rank"]
        ordered = sorted(fused.values(), key=lambda e: -e["score"])
        chosen = [e["mind"] for e in ordered[:candidates] if e["mind"] in self.manifest["minds"]]
        for i, e in enumerate(ordered, 1):
            e["position"] = i
            e["chosen"] = e["mind"] in chosen
            e["score"] = round(e["score"], 5)
            e.update(self._profile(e["mind"]))

        # Stage 2: fan out to the chosen minds in parallel.
        t1 = time.perf_counter()
        fan = await asyncio.gather(*(self._ask_mind(s, question, vector, readable, per_mind) for s in chosen))
        timings["minds"] = round((time.perf_counter() - t1) * 1000, 1)

        # Stage 3: rerank all passages together.
        t2 = time.perf_counter()
        final = self._rerank(question, vector, fan, chosen)
        timings["rerank"] = round((time.perf_counter() - t2) * 1000, 1)
        for f in fan:
            f.update(self._profile(f["mind"]))
            for p in f["passages"]:
                p.pop("vector", None)

        text = ""
        if answer and final:
            t3 = time.perf_counter()
            text = await self._answer(question, final)
            timings["answer"] = round((time.perf_counter() - t3) * 1000, 1)
        timings["total"] = round((time.perf_counter() - t0) * 1000, 1)
        audit.record(person, "ask_experts", datasets=readable, question=question[:200], minds=chosen)
        return {"question": question, "legs": legs, "candidates": ordered[:12], "fanout": fan,
                "passages": final, "answer": text, "timings": timings, "readable": readable}

    def _profile(self, slug: str) -> dict:
        m = self.manifest.get("minds", {}).get(slug, {})
        return {"name": m.get("name", slug), "title": m.get("title", ""), "department": m.get("department", ""),
                "documents": m.get("documents", 0)}

    def _rerank(self, question: str, qv: list[float], fan: list[dict], chosen: list[str], limit: int = 8) -> list[dict]:
        """Fuse three rankings over all passages: meaning, shared words and how well the person matched."""
        pool: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for f in fan:
            for p in f["passages"]:
                key = (p["doc"], p["text"][:80])
                if key in seen:
                    continue
                seen.add(key)
                pool.append({**p, "mind": f["mind"]})
        if not pool:
            return []
        qn = math.sqrt(sum(x * x for x in qv)) or 1.0
        terms = set(_words(question))

        def cosine(v):
            vn = math.sqrt(sum(x * x for x in v)) or 1.0
            return sum(a * b for a, b in zip(qv, v)) / (qn * vn)

        by_meaning = sorted(pool, key=lambda p: -cosine(p["vector"]))
        by_words = sorted(pool, key=lambda p: -len(terms & set(_words(p["text"]))))
        by_person = sorted(pool, key=lambda p: chosen.index(p["mind"]))
        score: dict[int, float] = {}
        for ranking in (by_meaning, by_words, by_person):
            for rank, p in enumerate(ranking, 1):
                score[id(p)] = score.get(id(p), 0.0) + 1.0 / (RRF_K + rank)
        out = sorted(pool, key=lambda p: -score[id(p)])[:limit]
        for i, p in enumerate(out, 1):
            p["n"] = i
            p["fused"] = round(score[id(p)], 5)
            p["name"] = self._profile(p["mind"])["name"]
            p.pop("vector", None)
        return out

    async def _answer(self, question: str, passages: list[dict]) -> str:
        context = "\n\n".join(f"[{p['n']}] {p['name']} · {p['title']}\n{p['text']}" for p in passages)
        body = {
            "model": settings.chat_model,
            "stream": False,
            "options": {"num_ctx": settings.context_window, "temperature": 0.1},
            "messages": [
                {"role": "system", "content": (
                    "You answer questions from what named colleagues know. Use only the numbered passages. "
                    "Say whose knowledge each point comes from, and cite passages by number in square brackets, "
                    "for example [1] or [2][3]. If the passages do not answer the question, say what is missing. "
                    "Keep the answer short and plain.")},
                {"role": "user", "content": f"Passages:\n\n{context}\n\nQuestion: {question}"},
            ],
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as client:
            r = await client.post(f"{settings.ollama_url}/api/chat", json=body)
            r.raise_for_status()
            return r.json().get("message", {}).get("content", "").strip()

    # ----------------------------------------------------------- managing

    def stats(self) -> dict:
        minds = list(self.manifest.get("minds", {}).values())
        hist = []
        for lo, hi in HISTOGRAM:
            hist.append({"range": f"{lo:,}–{hi:,}" if hi > 10 else f"{lo}–{hi}", "min": lo, "max": hi,
                         "count": sum(1 for m in minds if lo <= m["documents"] <= hi)})
        meta = [{"key": leg["key"], "label": leg["label"], "fusion": leg["fusion"], **self.manifest.get("meta", {}).get(leg["key"], {}),
                 "state": self.cache.state(META_TABLES[leg["key"]]), "last": self.cache.last.get(META_TABLES[leg["key"]])}
                for leg in LEGS]
        rows = []
        for m in sorted(minds, key=lambda m: m["name"]):
            rows.append({**m, "state": self.cache.state(m["table"]), "last": self.cache.last.get(m["table"])})
        docs = sorted(m["documents"] for m in minds)
        return {
            "ready": self.ready, "uri": self.uri, "embedding_model": self.manifest.get("embedding_model", settings.minds_embedding_model),
            "built": self.manifest.get("built"), "cache_capacity": self.cache.capacity,
            "minds": rows, "meta": meta, "histogram": hist,
            "warm": sum(1 for r in rows if r["state"] != "cold"),
            "median_documents": docs[len(docs) // 2] if docs else 0,
            "bytes": sum(m["bytes"] for m in minds) + sum(v.get("bytes", 0) for v in self.manifest.get("meta", {}).values()),
            "skipped_directory_docs": self.manifest.get("skipped_directory_docs", []),
        }

    async def warm(self, slug: str) -> dict:
        m = self.manifest["minds"][slug]
        probe = [1.0] + [0.0] * (self.fn().ndims() - 1)
        _, cold, ms = await asyncio.to_thread(self._hybrid, m["table"], "warm up", None, 1, RRFReranker(), probe)
        return {"mind": slug, "cold": cold, "ms": round(ms, 1)}

    def cool(self) -> int:
        return self.cache.cool()

    def delete(self, slug: str) -> dict:
        """Remove a person's mind and every row about them in the company-wide indexes."""
        m = self.manifest["minds"].pop(slug)
        self.cache.drop(m["table"])
        self.db().drop_table(m["table"])
        removed = 0
        for key, name in META_TABLES.items():
            table, _ = self.cache.get(self.db(), name)
            before = table.count_rows()
            table.delete(f"mind = {_sql_list([slug])}")
            after = table.count_rows()
            removed += before - after
            self.manifest["meta"][key]["rows"] = after
            # A delete only marks rows as deleted, and older table versions keep them too. Rewrite the
            # files that held them, rebuild the keyword index from what is left, then remove old
            # versions and old index files, so the person's text is gone from disk.
            table.to_lance().optimize.compact_files(materialize_deletions_threshold=1e-9)
            table.checkout_latest()
            if after:
                table.create_index("text", config=FTS(), replace=True)
            table.optimize(cleanup_older_than=timedelta(0))
        self._save_manifest()
        return {"mind": slug, "name": m["name"], "index_rows_removed": removed}

    def scale_report(self) -> dict | None:
        for path in (settings.data_dir / "minds-scale.json", settings.root / "docs" / "minds-scale.json"):
            if path.exists():
                return json.loads(path.read_text())
        return None

    def reset(self) -> None:
        self.cache = TableCache(settings.minds_cache_size)
        self._db = None
        self.manifest = {}
        if self.local_dir and self.local_dir.exists():
            shutil.rmtree(self.local_dir)
        self.manifest_path.unlink(missing_ok=True)


minds = MindStore()
