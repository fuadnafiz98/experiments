"""Ask the experts: two-stage retrieval over one small index per person.

The shape follows Delphi's search on turbopuffer, rebuilt with open-source parts:

* Every person has a mind: their own LanceDB table with their notes and every passage
  from a document that names them. Most minds are tiny and stay cold: a table is only
  files under MINDS_URI (a folder, or s3:// for object storage), and nothing is loaded
  until someone asks that person.
* Three company-wide indexes stay warm: content and themes, people and bios, and work
  history. A question searches all three in parallel. Each search runs a vector search and
  a keyword search inside LanceDB and fuses them with its own weights, and the people the
  three lists point to are merged with reciprocal rank fusion.
* The chosen minds are then searched in parallel, the passages are reranked together,
  and the local model answers with citations.

Searches use LanceDB's async API, so parallel searches run in LanceDB's own threads
instead of waiting on each other in Python.

Every search is filtered to the departments the asking person can read. What a person's
index holds from other departments is reported as fixed totals per department, never
per question, so the totals say nothing about which hidden passages match a question.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import lancedb
import pyarrow as pa
import yaml
from lancedb.index import FTS, IvfPq

from .audit import audit
from .directory import ADMIN_ID, directory
from .jobs import Job
from .settings import settings

META_TABLES = {
    "content": "meta__content",
    "people": "meta__people",
    "work": "meta__work",
}
# keyword_weight: share of the fused score that comes from the keyword search.
# weight: how much the leg counts when the three lists of people are merged.
LEGS = [
    {"key": "content", "label": "Content and themes", "fusion": "Reciprocal rank fusion", "keyword_weight": 0.5, "weight": 1.0},
    {"key": "people", "label": "People and bios", "fusion": "Reciprocal rank fusion, 70% keyword", "keyword_weight": 0.7, "weight": 1.0},
    {"key": "work", "label": "Work history", "fusion": "Reciprocal rank fusion", "keyword_weight": 0.5, "weight": 0.7},
]
RRF_K = 60
# Rows fetched per leg. A passage that names three people is stored once for each, so a leg
# fetches several rows per person it should return.
LEG_ROWS_PER_PERSON = 6
LEG_MIN_ROWS = 24
# A person's score in a leg adds up their best few rows, not only the first.
LEG_TOP_ROWS = 3
VECTOR_ONLY_WEIGHT = 0.3
# Question words that say nothing about the topic. A question that shares no other word
# with the passages found is treated as not covered, and the model is not asked.
STOPWORDS = set("""a about after all also an and any are as at be been best but by can could did do does
for from had has have how i if in into is it its me my no not of on or our should so some than that the their
them then there these they this to us was we were what when where which who whom why will with would you your
team know knows tell explain anyone someone people person talk ask""".split())
# Documents that name many people are directories (an org chart, an overview). They do
# not say anything about one person, so they are left out of every mind.
DIRECTORY_DOC_PEOPLE = 6
# Company-wide indexes get a vector index once they are this large; below it a full scan is faster.
VECTOR_INDEX_MIN_ROWS = 10_000
HISTOGRAM = [(1, 10), (11, 100), (101, 1000), (1001, 10_000), (10_001, 100_000), (100_001, 1_000_000), (1_000_001, 10_000_000)]


class NotBuilt(LookupError):
    pass


class NeedsRebuild(RuntimeError):
    pass


# ------------------------------------------------------------------ helpers


def _sql_list(values: list[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]+", text)]


def _split_long(block: str, limit: int) -> list[str]:
    """Split a paragraph longer than the limit at sentence ends."""
    if len(block) <= limit:
        return [block]
    out, buf = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", block):
        if buf and len(buf) + len(sentence) > limit:
            out.append(buf)
            buf = ""
        buf = f"{buf} {sentence}".strip()
    if buf:
        out.append(buf)
    return out


def _passages(text: str, limit: int = 700) -> list[tuple[str, str]]:
    """Split a document into (section title, passage) pairs at headings and paragraphs."""
    title, section, out, buf = "", "", [], ""
    for raw in re.split(r"\n\s*\n", text.strip()):
        raw = raw.strip()
        if not raw:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)", raw)
        if heading and "\n" not in raw:
            if buf:
                out.append((section or title, buf))
                buf = ""
            if heading.group(1) == "#" and not title:
                title = heading.group(2).strip()
            section = heading.group(2).strip()
            continue
        for block in _split_long(raw, limit):
            if buf and len(buf) + len(block) > limit:
                out.append((section or title, buf))
                buf = ""
            buf = f"{buf}\n\n{block}" if buf else block
    if buf:
        out.append((section or title, buf))
    return out


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def _schema(dims: int) -> pa.Schema:
    return pa.schema([
        pa.field("text", pa.string()),
        pa.field("vector", pa.list_(pa.float32(), dims)),
        pa.field("mind", pa.string()),
        pa.field("dataset", pa.string()),
        pa.field("doc", pa.string()),
        pa.field("title", pa.string()),
        pa.field("kind", pa.string()),
    ])


class Embedder:
    """Ollama embeddings. Some models are trained with task prefixes; nomic-embed-text
    expects "search_query: " on questions and "search_document: " on passages."""

    def __init__(self, model: str, host: str) -> None:
        self.model = model
        self.host = host
        nomic = "nomic" in model.lower()
        self.query_prefix = "search_query: " if nomic else ""
        self.document_prefix = "search_document: " if nomic else ""

    async def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        prefix = self.query_prefix if kind == "query" else self.document_prefix
        out: list[list[float]] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as client:
            for i in range(0, len(texts), 64):
                batch = [prefix + (t or " ") for t in texts[i:i + 64]]
                r = await client.post(f"{self.host}/api/embed", json={"model": self.model, "input": batch})
                r.raise_for_status()
                out.extend(r.json()["embeddings"])
        return out


class ReadWriteLock:
    """Many searches at once, or one writer (a rebuild or a delete) with no searches running.

    A writer replaces files under open table handles; letting a search run at the same
    time would read files that no longer exist."""

    def __init__(self) -> None:
        self._gate = asyncio.Lock()
        self._readers = 0
        self._idle = asyncio.Event()
        self._idle.set()

    @asynccontextmanager
    async def read(self):
        async with self._gate:
            self._readers += 1
            self._idle.clear()
        try:
            yield
        finally:
            self._readers -= 1
            if self._readers == 0:
                self._idle.set()

    @asynccontextmanager
    async def write(self):
        async with self._gate:
            await self._idle.wait()
            yield


class HandleCache:
    """Open async table handles with least-recently-used eviction. Pinned tables never leave.

    A mind that is not in the cache is cold: it is only files in the store. Opening it and
    running its first query reads its manifest and indexes; that is the cold cost the
    interface shows next to each mind."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.handles: OrderedDict[str, Any] = OrderedDict()
        self.pinned: set[str] = set()
        self.last: dict[str, dict] = {}

    async def get(self, db, name: str) -> tuple[Any, bool]:
        if name in self.handles:
            self.handles.move_to_end(name)
            return self.handles[name], False
        table = await db.open_table(name)
        self.handles[name] = table
        self.handles.move_to_end(name)
        while len(self.handles) > self.capacity:
            victim = next((k for k in self.handles if k not in self.pinned), None)
            if victim is None:
                break
            self.handles.pop(victim)
        return table, True

    def state(self, name: str) -> str:
        if name in self.pinned and name in self.handles:
            return "pinned"
        return "warm" if name in self.handles else "cold"

    def forget(self, name: str) -> None:
        self.handles.pop(name, None)

    def clear(self) -> None:
        self.handles.clear()

    def cool(self) -> int:
        victims = [k for k in self.handles if k not in self.pinned]
        for k in victims:
            self.handles.pop(k)
        return len(victims)


async def hybrid(table, query: str, vector: list[float], where: str | None, limit: int, keyword_weight: float) -> list[dict]:
    """One vector search and one keyword search on an async LanceDB table, run together and
    fused by weighted reciprocal rank. The filter is applied before the search, so hidden
    rows never take a place in the results."""
    vq = table.query().nearest_to(vector).distance_type("cosine").limit(limit * 2)
    fq = table.query().nearest_to_text(query).limit(limit * 2)
    if where:
        vq, fq = vq.where(where), fq.where(where)
    by_vector, by_words = await asyncio.gather(vq.to_list(), fq.to_list(), return_exceptions=True)
    if isinstance(by_vector, BaseException):
        raise by_vector
    if isinstance(by_words, BaseException):
        by_words = []  # an empty table has no keyword index; the vector results still count
    fused: dict[tuple, dict] = {}
    for weight, results, by_keyword in ((1 - keyword_weight, by_vector, False), (keyword_weight, by_words, True)):
        for rank, r in enumerate(results, 1):
            key = (r["mind"], r["doc"], r["title"], r["text"][:120])
            entry = fused.setdefault(key, {**r, "_score": 0.0, "_keyword": False})
            entry["_score"] += weight / (RRF_K + rank)
            entry["_keyword"] |= by_keyword
    return sorted(fused.values(), key=lambda r: -r["_score"])[:limit]


def _name_forms(people: list[dict]) -> dict[str, list[str]]:
    return {p["slug"]: [p["name"], p["name"].removeprefix("Dr. ")] for p in people}


def _signature(doc: dict) -> str:
    return f"{doc.get('id', '')}:{doc.get('size', 0)}"


async def _current_docs(brain) -> dict[str, tuple[str, dict]]:
    out = {}
    for name, info in directory.state.datasets.items():
        if info.memory_of or not info.id:
            continue
        for doc in await brain.documents(name):
            out[f"{name}/{doc['name']}"] = (name, doc)
    return out


def _doc_rows(dataset: str, doc: dict, text: str, names: dict[str, list[str]]) -> tuple[dict, list[dict]]:
    """The rows one document adds to people's indexes, and what to remember about it."""
    entry = {"sig": _signature(doc), "minds": []}
    if not text:
        return entry, []
    named = [s for s, forms in names.items() if any(f in text for f in forms)]
    if len(named) > DIRECTORY_DOC_PEOPLE:
        return {**entry, "skipped": True}, []
    entry["minds"] = named
    rows = [{"text": passage, "mind": s, "dataset": dataset, "doc": doc["name"], "title": section or doc["name"], "kind": "document"}
            for section, passage in _passages(text) for s in named]
    return entry, rows


def matched_terms(question: str, passages: list[dict]) -> list[str]:
    """Topic words of the question that appear in the passages found."""
    terms = {w for w in _words(question) if w not in STOPWORDS and len(w) > 2}
    found = set()
    for p in passages:
        found |= terms & set(_words(p["text"] + " " + p.get("title", "")))
    return sorted(found)


def ground(answer: str, passages: list[dict]) -> tuple[str, dict]:
    """Check the model's citations against the passages it was given.

    Citation numbers that point at no passage are removed from the text and counted.
    Sentences with no citation are counted, and the people the cited passages belong to
    are listed, so the page can show whose knowledge the answer actually used."""
    by_n = {p["n"]: p for p in passages}
    invalid: list[int] = []

    def check(m: re.Match) -> str:
        n = int(m.group(1))
        if n in by_n:
            return m.group(0)
        invalid.append(n)
        return ""

    text = re.sub(r"\[(\d+)\]", check, answer)
    text = re.sub(r"[ \t]+([.,;:])", r"\1", text).strip()
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})
    # Models put citations both before and after the full stop; read "fact. [1]" as "fact [1]."
    analysed = re.sub(r"([.!?])((?:\s*\[\d+\])+)", r"\2\1", text)
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", analysed) if len(_words(s)) >= 4]
    uncited = [s.strip() for s in sentences if not re.search(r"\[\d+\]", s)]
    people: dict[str, dict] = {}
    for n in cited:
        p = by_n[n]
        people.setdefault(p["mind"], {"mind": p["mind"], "name": p["name"], "passages": []})["passages"].append(n)
    return text, {
        "cited": cited,
        "invalid": sorted(set(invalid)),
        "uncited_sentences": uncited,
        "sentences": len(sentences),
        "people": list(people.values()),
        "grounded": bool(cited) and not invalid and not uncited,
    }


# -------------------------------------------------------------------- store


class MindStore:
    def __init__(self) -> None:
        self.uri = settings.minds_uri
        self.cache = HandleCache(settings.minds_cache_size)
        self.lock = ReadWriteLock()
        self.embedder = Embedder(settings.minds_embedding_model, settings.ollama_url)
        self._db = None
        self._adb = None
        self.manifest: dict = {}
        self.deleted: dict[str, dict] = {}
        self._load()

    # ------------------------------------------------------------ plumbing

    @property
    def local_dir(self) -> Path | None:
        return None if "://" in self.uri else Path(self.uri)

    @property
    def manifest_path(self) -> Path:
        return settings.data_dir / "minds-manifest.json"

    @property
    def deleted_path(self) -> Path:
        return settings.data_dir / "minds-deleted.json"

    def _load(self) -> None:
        for attr, path in (("manifest", self.manifest_path), ("deleted", self.deleted_path)):
            try:
                setattr(self, attr, json.loads(path.read_text()))
            except (OSError, ValueError):
                setattr(self, attr, {})

    def _save(self) -> None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(self.manifest, indent=1))
        self.deleted_path.write_text(json.dumps(self.deleted, indent=1))

    @property
    def ready(self) -> bool:
        return bool(self.manifest.get("minds"))

    def db(self):
        """Synchronous connection, used for writes (builds and deletes) in worker threads."""
        if self._db is None:
            if self.local_dir:
                self.local_dir.mkdir(parents=True, exist_ok=True)
            self._db = lancedb.connect(self.uri)
        return self._db

    async def adb(self):
        """Async connection, used for every search."""
        if self._adb is None:
            if self.local_dir:
                self.local_dir.mkdir(parents=True, exist_ok=True)
            self._adb = await lancedb.connect_async(self.uri)
        return self._adb

    def _table_bytes(self, name: str) -> int:
        return _dir_size(self.local_dir / f"{name}.lance") if self.local_dir else 0

    def _write(self, name: str, rows: list[dict], dims: int, vector_index: bool = False) -> None:
        db = self.db()
        # Drop first: overwriting keeps the old versions on disk, and a rebuild would double the size.
        try:
            db.drop_table(name)
        except Exception:
            pass
        table = db.create_table(name, data=pa.Table.from_pylist(rows, schema=_schema(dims)) if rows else None, schema=_schema(dims))
        if rows:
            table.create_index("text", config=FTS(), replace=True)
        if vector_index and len(rows) >= VECTOR_INDEX_MIN_ROWS:
            partitions = max(16, int(math.sqrt(len(rows))) // 2)
            table.create_index("vector", config=IvfPq(distance_type="cosine", num_partitions=partitions, num_sub_vectors=max(1, dims // 16)))

    def _all_tables(self) -> list[str]:
        db, names, token = self.db(), [], None
        while True:
            page = db.list_tables(page_token=token, limit=1000)
            names.extend(page.tables)
            token = page.page_token
            if not token:
                return names

    def _drop_orphans(self, keep: set[str]) -> list[str]:
        """Remove mind tables for people no longer in the profiles (or deleted)."""
        db = self.db()
        dropped = []
        for name in self._all_tables():
            if name.startswith("mind__") and name not in keep:
                db.drop_table(name)
                dropped.append(name)
        return dropped

    # --------------------------------------------------------------- build

    def profiles(self) -> list[dict]:
        path = settings.corpus_dir / "minds.yaml"
        if not path.exists():
            return []
        return yaml.safe_load(path.read_text()).get("people", [])

    async def build(self, job: Job, brain) -> None:
        """Build every mind and the three company-wide indexes from the stored documents."""
        job.start("profiles")
        everyone = self.profiles()
        if not everyone:
            raise RuntimeError("corpus/minds.yaml has no people.")
        known = set(directory.state.datasets)
        for p in everyone:
            if p["department"] not in known:
                raise RuntimeError(f"{p['name']}: department '{p['department']}' is not a dataset.")
        people = [p for p in everyone if p["slug"] not in self.deleted]
        note = f", {len(everyone) - len(people)} deleted and left out" if len(people) < len(everyone) else ""
        job.done("profiles", f"{len(people)} people from minds.yaml{note}")

        job.start("minds")
        names = _name_forms(people)
        rows: dict[str, list[dict]] = {p["slug"]: [] for p in people}
        linked: dict[str, set[str]] = {p["slug"]: set() for p in people}
        skipped: list[dict] = []
        docs_seen: dict[str, dict] = {}
        for key, (name, doc) in (await _current_docs(brain)).items():
            entry, doc_rows = _doc_rows(name, doc, brain.read_text(doc), names)
            docs_seen[key] = entry
            if entry.get("skipped"):
                skipped.append({"dataset": name, "doc": doc["name"]})
            for r in doc_rows:
                rows[r["mind"]].append(r)
            for s in entry["minds"]:
                linked[s].add(key)
        for p in people:
            for n in p.get("notes", []):
                rows[p["slug"]].append({"text": n["text"], "mind": p["slug"], "dataset": p["department"],
                                        "doc": f"note-{p['slug']}", "title": n["title"], "kind": "note"})
        themes = [{"text": f"{p['name']} works on " + ", ".join(p["themes"]) + ".", "mind": p["slug"],
                   "dataset": "company_wide", "doc": f"profile-{p['slug']}", "title": "Themes", "kind": "theme"}
                  for p in people if p.get("themes")]
        bios = [{"text": f"{p['name']}, {p['title']}. {p.get('bio', '')}", "mind": p["slug"], "dataset": "company_wide",
                 "doc": f"profile-{p['slug']}", "title": "Profile", "kind": "profile"} for p in people]
        work = [{"text": f"{w['period']}: {w['text']}", "mind": p["slug"], "dataset": "company_wide",
                 "doc": f"profile-{p['slug']}", "title": "Work history", "kind": "work"}
                for p in people for w in p.get("work", [])]

        # Embed every distinct text once. A passage that names three people is stored in
        # three minds and three content rows, but it is embedded only once.
        distinct = sorted({r["text"] for rs in rows.values() for r in rs} | {r["text"] for r in themes + bios + work})
        job.step("minds").detail = f"Embedding {len(distinct)} distinct passages"
        vectors = dict(zip(distinct, await self.embedder.embed(distinct, "document")))
        dims = len(next(iter(vectors.values())))
        for r in [r for rs in rows.values() for r in rs] + themes + bios + work:
            r["vector"] = vectors[r["text"]]

        async with self.lock.write():
            self.cache.clear()
            self.cache.pinned.clear()
            built: dict[str, dict] = {}
            for i, p in enumerate(people, 1):
                s = p["slug"]
                table_name = f"mind__{s}"
                t0 = time.perf_counter()
                await asyncio.to_thread(self._write, table_name, rows[s], dims)
                per_dataset: dict[str, int] = {}
                for r in rows[s]:
                    per_dataset[r["dataset"]] = per_dataset.get(r["dataset"], 0) + 1
                built[s] = {
                    "slug": s, "name": p["name"], "title": p["title"], "department": p["department"],
                    "table": table_name, "rows": len(rows[s]),
                    "documents": len(linked[s]) + len(p.get("notes", [])),
                    "datasets": sorted(per_dataset), "dataset_rows": per_dataset,
                    "bytes": self._table_bytes(table_name),
                    "build_ms": round((time.perf_counter() - t0) * 1000),
                }
                job.step("minds").detail = f"{i} of {len(people)} personal indexes"
            orphans = await asyncio.to_thread(self._drop_orphans, {f"mind__{p['slug']}" for p in people})
            job.done("minds", f"{len(people)} personal indexes, {sum(len(r) for r in rows.values())} passages, "
                              f"{len(distinct)} embedded" + (f", {len(orphans)} old removed" if orphans else ""))

            job.start("meta")
            content = [dict(r) for rs in rows.values() for r in rs] + themes
            sizes = {}
            for key, rows_ in (("content", content), ("people", bios), ("work", work)):
                name = META_TABLES[key]
                await asyncio.to_thread(self._write, name, rows_, dims, True)
                sizes[key] = {"table": name, "rows": len(rows_), "bytes": self._table_bytes(name)}
            self.manifest = {"built": time.time(), "minds": built, "meta": sizes, "skipped_directory_docs": skipped,
                             "embedding_model": self.embedder.model, "dims": dims, "uri": self.uri, "docs": docs_seen}
            self._save()
            self.cache.clear()
        await self.warm_meta()
        job.done("meta", f"{len(content) + len(bios) + len(work)} rows in 3 indexes, kept warm")
        audit.record(ADMIN_ID, "build_minds", datasets=[], minds=len(built))

    async def stale(self, brain) -> dict:
        """Documents added, changed or removed since the expert index last saw them."""
        if not self.ready or "docs" not in self.manifest:
            return {"added": 0, "changed": 0, "removed": 0}
        known = self.manifest["docs"]
        current = await _current_docs(brain)
        return {
            "added": sum(1 for k in current if k not in known),
            "changed": sum(1 for k, (_, d) in current.items() if k in known and known[k]["sig"] != _signature(d)),
            "removed": sum(1 for k in known if k not in current),
        }

    async def update(self, job: Job, brain, step: str = "minds") -> dict:
        """Bring the expert index up to date with the stored documents without a rebuild.

        Only documents that were added, changed or removed are read and embedded, and only
        the people they name and the content index are written. Every other person's
        table is left as it is."""
        job.start(step)
        if not self.ready:
            job.done(step, "No expert index yet", status="skipped")
            return {"documents": 0}
        if self.manifest.get("embedding_model") != self.embedder.model:
            raise NeedsRebuild("The embedding model changed. Rebuild the expert index.")
        people = [p for p in self.profiles() if p["slug"] in self.manifest["minds"]]
        names = _name_forms(people)
        known: dict[str, dict] = dict(self.manifest.get("docs", {}))
        current = await _current_docs(brain)
        changed = [k for k, (_, d) in current.items() if k not in known or known[k]["sig"] != _signature(d)]
        removed = [k for k in known if k not in current]
        if not changed and not removed:
            job.done(step, "Already up to date")
            return {"documents": 0, "embedded": 0, "minds": []}

        new_rows: list[dict] = []
        entries: dict[str, dict] = {}
        for k in changed:
            name, doc = current[k]
            entries[k], rows = _doc_rows(name, doc, brain.read_text(doc), names)
            new_rows += rows
        distinct = sorted({r["text"] for r in new_rows})
        vectors = dict(zip(distinct, await self.embedder.embed(distinct, "document"))) if distinct else {}
        for r in new_rows:
            r["vector"] = vectors[r["text"]]
        drop = [(k.split("/", 1)[0], k.split("/", 1)[1]) for k in changed + removed if k in known]
        touched = sorted({m for k in changed + removed for m in known.get(k, {}).get("minds", [])}
                         | {r["mind"] for r in new_rows})

        async with self.lock.write():
            await asyncio.to_thread(self._apply_update, drop, new_rows, touched)
            for k in removed:
                known.pop(k, None)
            known.update(entries)
            self.manifest["docs"] = known
            linked: dict[str, int] = {}
            for entry in known.values():
                for m in entry.get("minds", []):
                    linked[m] = linked.get(m, 0) + 1
            notes = {p["slug"]: len(p.get("notes", [])) for p in people}
            for m in touched:
                info = self.manifest["minds"][m]
                per_dataset = await asyncio.to_thread(self._dataset_counts, info["table"])
                info.update({"rows": sum(per_dataset.values()), "dataset_rows": per_dataset, "datasets": sorted(per_dataset),
                             "documents": linked.get(m, 0) + notes.get(m, 0), "bytes": self._table_bytes(info["table"])})
                self.cache.forget(info["table"])
            content = self.manifest["meta"]["content"]
            content["rows"] = await asyncio.to_thread(lambda: self.db().open_table(META_TABLES["content"]).count_rows())
            content["bytes"] = self._table_bytes(META_TABLES["content"])
            self.cache.forget(META_TABLES["content"])
            self._save()
        await self.warm_meta()
        names_touched = [self.manifest["minds"][m]["name"] for m in touched]
        job.done(step, f"{len(changed)} added or changed, {len(removed)} removed, {len(distinct)} passages embedded; "
                       f"updated {len(touched)} personal " + ("index" if len(touched) == 1 else "indexes"))
        audit.record(ADMIN_ID, "update_minds", datasets=[], documents=len(changed) + len(removed), minds=touched)
        return {"documents": len(changed) + len(removed), "embedded": len(distinct), "minds": touched, "names": names_touched}

    def _dataset_counts(self, table_name: str) -> dict[str, int]:
        table = self.db().open_table(table_name)
        counts: dict[str, int] = {}
        for d in table.to_arrow().column("dataset").to_pylist() if table.count_rows() else []:
            counts[d] = counts.get(d, 0) + 1
        return counts

    def _apply_update(self, drop: list[tuple[str, str]], rows: list[dict], minds: list[str]) -> None:
        db = self.db()
        where = " OR ".join(f"(dataset = {_sql_list([d])} AND doc = {_sql_list([n])})" for d, n in drop)
        dims = self.manifest["dims"]
        targets = [(self.manifest["minds"][m]["table"], [r for r in rows if r["mind"] == m]) for m in minds]
        targets.append((META_TABLES["content"], rows))
        for name, add in targets:
            table = db.open_table(name)
            if where:
                table.delete(where)
            if add:
                table.add(pa.Table.from_pylist(add, schema=_schema(dims)))
            if table.count_rows():
                table.create_index("text", config=FTS(), replace=True)

    def _probe(self) -> list[float]:
        dims = self.manifest.get("dims", 1)
        return [1.0] + [0.0] * (dims - 1)

    async def warm_meta(self) -> None:
        """Pin the three company-wide indexes and load them. Needs no model."""
        if not self.ready:
            return
        self.cache.pinned.update(META_TABLES.values())
        for name in META_TABLES.values():
            await self._search(name, "warm up", self._probe(), None, 1, 0.5, record=False)

    # -------------------------------------------------------------- search

    async def _search(self, table_name: str, query: str, vector: list[float], readable: list[str] | None,
                      limit: int, keyword_weight: float, record: bool = True) -> tuple[list[dict], bool, float]:
        t0 = time.perf_counter()
        table, cold = await self.cache.get(await self.adb(), table_name)
        where = f"dataset IN ({_sql_list(readable)})" if readable is not None else None
        rows = await hybrid(table, query, vector, where, limit, keyword_weight)
        ms = (time.perf_counter() - t0) * 1000
        if record:
            self.cache.last[table_name] = {"ms": round(ms, 1), "cold": cold, "at": time.time()}
        return rows, cold, ms

    async def _leg(self, leg: dict, query: str, vector: list[float], readable: list[str], people: int) -> dict:
        limit = max(LEG_MIN_ROWS, people * LEG_ROWS_PER_PERSON)
        rows, cold, ms = await self._search(META_TABLES[leg["key"]], query, vector, readable, limit, leg["keyword_weight"])
        # Score each person by their best few rows, so one person with many matching passages
        # ranks above one with a single lucky match, and nobody is crowded out by duplicates.
        per: dict[str, list[dict]] = {}
        for r in rows:
            per.setdefault(r["mind"], []).append(r)
        scored = sorted(per.items(), key=lambda kv: -sum(r["_score"] for r in kv[1][:LEG_TOP_ROWS]))
        hits = []
        for rank, (mind, rs) in enumerate(scored, 1):
            best = rs[0]
            hits.append({"mind": mind, "name": self._profile(mind)["name"], "rank": rank, "rows": len(rs),
                         "keyword": any(r["_keyword"] for r in rs[:LEG_TOP_ROWS]),
                         "score": round(sum(r["_score"] for r in rs[:LEG_TOP_ROWS]), 5),
                         "title": best["title"], "doc": best["doc"], "dataset": best["dataset"], "kind": best["kind"],
                         "text": best["text"][:240]})
        return {"key": leg["key"], "label": leg["label"], "fusion": leg["fusion"], "weight": leg["weight"],
                "ms": round(ms, 1), "cold": cold, "rows": len(rows), "hits": hits}

    async def _ask_mind(self, slug: str, query: str, vector: list[float], readable: list[str], per_mind: int) -> dict:
        m = self.manifest["minds"][slug]
        withheld = [{"dataset": d, "count": n} for d, n in sorted(m.get("dataset_rows", {}).items()) if d not in readable]
        if not m["rows"]:
            return {"mind": slug, "ms": 0.0, "cold": False, "passages": [], "withheld": withheld}
        rows, cold, ms = await self._search(m["table"], query, vector, readable, per_mind, 0.5)
        return {"mind": slug, "ms": round(ms, 1), "cold": cold, "passages": [
            {"text": r["text"], "title": r["title"], "doc": r["doc"], "dataset": r["dataset"], "kind": r["kind"],
             "vector": r["vector"], "score": round(r["_score"], 5)} for r in rows],
            "withheld": withheld}

    async def search(self, person: str, question: str, readable: list[str], candidates: int = 4,
                     per_mind: int = 4, answer: bool = True) -> dict:
        if not self.ready:
            raise NotBuilt("The expert index is not built yet.")
        if self.manifest.get("embedding_model") != self.embedder.model:
            raise NeedsRebuild(f"The expert index was built with {self.manifest.get('embedding_model')}, but the embedding model is "
                               f"now {self.embedder.model}. Rebuild the expert index.")
        timings: dict[str, float] = {}
        empty = {"question": question, "legs": [], "candidates": [], "fanout": [], "passages": [], "answer": "",
                 "timings": {"total": 0.0}, "readable": readable}
        if not readable:
            return empty
        t0 = time.perf_counter()
        vector = (await self.embedder.embed([question], "query"))[0]
        if len(vector) != self.manifest.get("dims"):
            raise NeedsRebuild("The embedding model returns vectors of a different size than the expert index. Rebuild it.")
        timings["embed"] = round((time.perf_counter() - t0) * 1000, 1)

        async with self.lock.read():
            # Stage 1: three searches in parallel over the always-warm indexes.
            t1 = time.perf_counter()
            legs = await asyncio.gather(*(self._leg(leg, question, vector, readable, max(candidates, 4)) for leg in LEGS))
            timings["indexes"] = round((time.perf_counter() - t1) * 1000, 1)

            # Fuse the people each leg points to with reciprocal rank fusion.
            fused: dict[str, dict] = {}
            for leg in legs:
                for hit in leg["hits"]:
                    entry = fused.setdefault(hit["mind"], {"mind": hit["mind"], "score": 0.0, "ranks": {}})
                    # A person matched on meaning alone counts 30% as much as one whose passages
                    # also share words with the question.
                    entry["score"] += leg["weight"] * (1.0 if hit["keyword"] else VECTOR_ONLY_WEIGHT) / (RRF_K + hit["rank"])
                    entry["ranks"][leg["key"]] = hit["rank"]
            ordered = sorted((e for e in fused.values() if e["mind"] in self.manifest["minds"]), key=lambda e: -e["score"])
            chosen = [e["mind"] for e in ordered[:candidates]]
            for i, e in enumerate(ordered, 1):
                e["position"] = i
                e["chosen"] = e["mind"] in chosen
                e["score"] = round(e["score"], 5)
                e.update(self._profile(e["mind"]))

            # Stage 2: fan out to the chosen minds in parallel.
            t2 = time.perf_counter()
            fan = await asyncio.gather(*(self._ask_mind(s, question, vector, readable, per_mind) for s in chosen))
            timings["minds"] = round((time.perf_counter() - t2) * 1000, 1)

        # Stage 3: rerank all passages together.
        t3 = time.perf_counter()
        final = self._rerank(question, vector, fan, chosen)
        timings["rerank"] = round((time.perf_counter() - t3) * 1000, 1)
        for f in fan:
            f.update(self._profile(f["mind"]))
            for p in f["passages"]:
                p.pop("vector", None)

        matched = matched_terms(question, final)
        covered = bool(final) and bool(matched)
        text, grounding = "", None
        if answer and covered:
            t4 = time.perf_counter()
            text = await self._answer(question, final)
            timings["answer"] = round((time.perf_counter() - t4) * 1000, 1)
            text, grounding = ground(text, final)
        timings["total"] = round((time.perf_counter() - t0) * 1000, 1)
        audit.record(person, "ask_experts", datasets=readable, question=question[:200], minds=chosen)
        return {"question": question, "legs": legs, "candidates": ordered[:12], "fanout": fan,
                "passages": final, "answer": text, "grounding": grounding, "covered": covered,
                "matched_terms": matched, "timings": timings, "readable": readable}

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

    def stats(self, readable: list[str] | None = None) -> dict:
        minds = list(self.manifest.get("minds", {}).values())
        hist = []
        for lo, hi in HISTOGRAM:
            hist.append({"range": f"{lo:,}–{hi:,}" if hi > 10 else f"{lo}–{hi}", "min": lo, "max": hi,
                         "count": sum(1 for m in minds if lo <= m["documents"] <= hi)})
        meta = [{"key": leg["key"], "label": leg["label"], "fusion": leg["fusion"], **self.manifest.get("meta", {}).get(leg["key"], {}),
                 "state": self.cache.state(META_TABLES[leg["key"]]), "last": self.cache.last.get(META_TABLES[leg["key"]])}
                for leg in LEGS]
        rows = [{**{k: v for k, v in m.items() if k != "dataset_rows"}, "state": self.cache.state(m["table"]),
                 "last": self.cache.last.get(m["table"])} for m in sorted(minds, key=lambda m: m["name"])]
        docs = sorted(m["documents"] for m in minds)
        skipped = [s["doc"] for s in self.manifest.get("skipped_directory_docs", [])
                   if isinstance(s, dict) and (readable is None or s["dataset"] in readable)]
        return {
            "ready": self.ready, "uri": self.uri, "embedding_model": self.manifest.get("embedding_model", self.embedder.model),
            "needs_rebuild": self.ready and self.manifest.get("embedding_model") != self.embedder.model,
            "built": self.manifest.get("built"), "cache_capacity": self.cache.capacity,
            "minds": rows, "meta": meta, "histogram": hist,
            "warm": sum(1 for r in rows if r["state"] != "cold"),
            "median_documents": docs[len(docs) // 2] if docs else 0,
            "bytes": sum(m["bytes"] for m in minds) + sum(v.get("bytes", 0) for v in self.manifest.get("meta", {}).values()),
            "skipped_directory_docs": skipped,
            "deleted": sorted(self.deleted.values(), key=lambda d: d["name"]),
        }

    async def warm(self, slug: str) -> dict:
        m = self.manifest["minds"][slug]
        async with self.lock.read():
            _, cold, ms = await self._search(m["table"], "warm up", self._probe(), None, 1, 0.5)
        return {"mind": slug, "cold": cold, "ms": round(ms, 1)}

    def cool(self) -> int:
        return self.cache.cool()

    def _delete_rows(self, slug: str, table_name: str) -> dict[str, int]:
        db = self.db()
        try:
            db.drop_table(table_name)
        except Exception:
            pass  # already gone; still clean the company-wide indexes
        removed: dict[str, int] = {}
        for key, name in META_TABLES.items():
            table = db.open_table(name)
            before = table.count_rows()
            table.delete(f"mind = {_sql_list([slug])}")
            after = table.count_rows()
            removed[key] = after
            # A delete only marks rows as deleted, and older table versions keep them too. Rewrite the
            # files that held them, rebuild the keyword index from what is left, then remove old
            # versions and old index files, so the person's rows are gone from disk.
            table.to_lance().optimize.compact_files(materialize_deletions_threshold=1e-9)
            table.checkout_latest()
            if after:
                table.create_index("text", config=FTS(), replace=True)
            table.optimize(cleanup_older_than=timedelta(0))
            removed[f"{key}_removed"] = before - after
        return removed

    async def delete(self, slug: str, by: str) -> dict:
        """Remove a person's mind and every row about them in the company-wide indexes.

        Company documents that mention them stay in the departments that own them, and in the
        indexes of other people those documents name. The person stays out of future rebuilds
        until restored."""
        m = self.manifest["minds"].get(slug)
        if not m:
            raise KeyError(slug)
        async with self.lock.write():
            result = await asyncio.to_thread(self._delete_rows, slug, m["table"])
            self.cache.forget(m["table"])
            for name in META_TABLES.values():
                self.cache.forget(name)
            self.manifest["minds"].pop(slug, None)
            for key, name in META_TABLES.items():
                self.manifest["meta"][key]["rows"] = result[key]
                self.manifest["meta"][key]["bytes"] = self._table_bytes(name)
            self.deleted[slug] = {"slug": slug, "name": m["name"], "title": m["title"], "by": by, "at": time.time()}
            self._save()
        await self.warm_meta()
        return {"mind": slug, "name": m["name"], "index_rows_removed": sum(v for k, v in result.items() if k.endswith("_removed"))}

    def restore(self, slug: str) -> dict:
        entry = self.deleted.pop(slug)
        self._save()
        return entry

    def scale_report(self) -> dict | None:
        for path in (settings.data_dir / "minds-scale.json", settings.root / "docs" / "minds-scale.json"):
            if path.exists():
                return json.loads(path.read_text())
        return None

    def reset(self) -> None:
        if self.ready or self.local_dir is None:
            try:
                db = self.db()
                for name in self._all_tables():
                    db.drop_table(name)
            except Exception:
                pass
        self.cache = HandleCache(settings.minds_cache_size)
        self._db = None
        self._adb = None
        self.manifest = {}
        self.deleted = {}
        if self.local_dir and self.local_dir.exists():
            shutil.rmtree(self.local_dir)
        self.manifest_path.unlink(missing_ok=True)
        self.deleted_path.unlink(missing_ok=True)


minds = MindStore()
