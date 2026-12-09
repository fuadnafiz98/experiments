"""The company brain on cognee: ingestion, permission-scoped retrieval and graph views.

Ingestion runs as the brain administrator, who owns every department dataset. Reads
run as the person asking: cognee checks their read permission on each dataset, and
with access control on each dataset has its own LanceDB vector store and Ladybug
graph database, so a search physically cannot reach a dataset that was not granted.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import UUID

import cognee
from cognee import SearchType
from cognee.modules.graph.methods.get_formatted_graph_data import get_formatted_graph_data

from .audit import audit
from .directory import ADMIN_ID, directory, slug
from .jobs import Job
from .settings import settings
from .timeline import timeline

TEXT_SUFFIXES = {".md", ".txt", ".csv", ".json", ".html", ".xml", ".pdf", ".docx", ".pptx", ".xlsx", ".eml", ".rst"}

SEARCH_TYPES: list[dict[str, Any]] = [
    {"id": "GRAPH_COMPLETION", "label": "Graph completion", "llm": True,
     "about": "Finds the closest entities and their relations in the graph, then answers from those triplets."},
    {"id": "HYBRID_COMPLETION", "label": "Hybrid completion", "llm": True,
     "about": "Document passages plus entity neighbourhoods. cognee's default."},
    {"id": "RAG_COMPLETION", "label": "Passage completion (RAG)", "llm": True,
     "about": "Classic retrieval-augmented generation over document chunks."},
    {"id": "GRAPH_COMPLETION_COT", "label": "Graph chain of thought", "llm": True,
     "about": "Several rounds of graph retrieval and reasoning before answering."},
    {"id": "GRAPH_COMPLETION_CONTEXT_EXTENSION", "label": "Graph context extension", "llm": True,
     "about": "Extends the graph context in several rounds to reach further connections."},
    {"id": "GRAPH_COMPLETION_DECOMPOSITION", "label": "Question decomposition", "llm": True,
     "about": "Splits the question into sub-questions and answers each from the graph."},
    {"id": "GRAPH_SUMMARY_COMPLETION", "label": "Graph summary completion", "llm": True,
     "about": "Graph context combined with precomputed summaries."},
    {"id": "TEMPORAL", "label": "Temporal", "llm": True,
     "about": "Time-aware search over dates and events extracted into the graph."},
    {"id": "NATURAL_LANGUAGE", "label": "Natural language to Cypher", "llm": True,
     "about": "The model writes a Cypher query for the graph and runs it."},
    {"id": "CYPHER", "label": "Cypher", "llm": False,
     "about": "Runs your Cypher query on each dataset's graph. Example: MATCH (n:Node) WHERE n.type = 'Entity' RETURN n.name LIMIT 20"},
    {"id": "CHUNKS", "label": "Passages (vector)", "llm": False,
     "about": "Nearest document chunks in LanceDB by embedding."},
    {"id": "CHUNKS_LEXICAL", "label": "Passages (keyword)", "llm": False,
     "about": "Exact-term BM25 matching over chunks."},
    {"id": "SUMMARIES", "label": "Summaries", "llm": False,
     "about": "Precomputed summaries of each chunk."},
    {"id": "GRAPH_REPORT", "label": "Graph report", "llm": False,
     "about": "Hubs, cross-set links and suggested questions for the graph."},
    {"id": "FEELING_LUCKY", "label": "Let cognee choose", "llm": True,
     "about": "cognee picks a strategy for the question."},
]


def _clean(value: Any) -> Any:
    """Make cognee results JSON friendly."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items() if k not in {"vector", "embedding"}}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in value]
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "model_dump"):
        return _clean(value.model_dump())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _location(raw: str | None) -> Path | None:
    if not raw:
        return None
    if raw.startswith("file://"):
        return Path(unquote(urlparse(raw).path))
    return Path(raw)


class Brain:
    def __init__(self) -> None:
        self._doc_cache: dict[str, list[dict]] = {}

    async def start(self) -> None:
        from cognee.modules.engine.operations.setup import setup

        await setup()
        directory.load()

    # ------------------------------------------------------------- ingestion

    async def _add_and_cognify(self, job: Job, dataset: str, sources: list[str | Path], *, step_add: str, step_graph: str) -> None:
        admin = await directory.admin()
        job.start(step_add, f"{len(sources)} item(s) into {dataset}")
        await cognee.add([str(s) for s in sources], dataset_name=dataset, user=admin, node_set=[dataset])
        found = [d for d in await cognee.datasets.list_datasets(user=admin) if d.name == dataset]
        if not found:
            raise RuntimeError(f"cognee did not create dataset {dataset}")
        directory.record_dataset(dataset, found[0].id)
        self._doc_cache.pop(dataset, None)
        job.done(step_add, f"{dataset}: {len(await self.documents(dataset))} documents stored")
        job.start(step_graph, f"Extracting entities and relations for {dataset} with {settings.chat_model}")
        started = time.time()
        await cognee.cognify(
            datasets=[dataset],
            user=admin,
            ontology_file_path=str(settings.ontology_file) if settings.ontology_file.exists() else None,
        )
        job.done(step_graph, f"{dataset}: graph built in {time.time() - started:.0f}s")

    async def ingest_corpus(self, job: Job, include_timeline: bool) -> None:
        job.start("directory")
        if not directory.ready:
            await directory.bootstrap(log=job.say)
        job.done("directory", f"{len(directory.state.people)} people, {len(directory.state.roles)} roles")

        datasets = [d for d in directory.state.datasets.values() if d.source == "corpus"]
        for info in datasets:
            folder = settings.corpus_dir / info.name
            files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES)
            await self._add_and_cognify(job, info.name, files, step_add="add", step_graph="cognify")
            job.step("add").status = "running"
            job.step("cognify").status = "running"
            await directory.apply_role_grants(info.name, log=job.say)
        job.done("add", f"{len(datasets)} datasets stored in LanceDB")
        job.done("cognify", "Knowledge graphs built and grounded in the ontology")

        job.start("grants")
        job.done("grants", "Read permissions applied from access.yaml")

        if include_timeline:
            await self.build_timeline(job, [d.name for d in datasets], step="timeline")
        else:
            job.done("timeline", "Skipped", status="skipped")

    async def build_timeline(self, job: Job, datasets: list[str], step: str = "timeline") -> None:
        docs = [(ds, d) for ds in datasets for d in await self.documents(ds)]
        job.start(step, f"{len(docs)} documents to Graphiti")
        totals = {"entities": 0, "facts": 0}
        for i, (ds, doc) in enumerate(docs, 1):
            text = self.read_text(doc)
            if not text.strip():
                continue
            result = await timeline.add_document(ds, doc["name"], text)
            totals["entities"] += result["entities"]
            totals["facts"] += result["facts"]
            job.step(step).detail = f"{i}/{len(docs)} episodes, {totals['facts']} facts so far"
            job.say(f"Timeline: {ds}/{doc['name']} → {result['entities']} entities, {result['facts']} facts")
        job.done(step, f"{len(docs)} episodes, {totals['facts']} facts")

    async def ingest_uploads(self, job: Job, dataset: str, files: list[Path], roles: list[str], include_timeline: bool, title: str = "", description: str = "") -> None:
        new = dataset not in directory.state.datasets
        await self._add_and_cognify(job, dataset, files, step_add="add", step_graph="cognify")
        info = directory.state.datasets[dataset]
        directory.record_dataset(dataset, UUID(info.id), source="upload" if new else info.source,
                                 title=title, description=description)
        job.start("grants")
        wanted = set(roles) | {"executive"}
        for role in sorted(wanted):
            if role in directory.state.roles:
                await directory.grant("role", role, dataset)
        job.done("grants", f"Read granted to roles: {', '.join(sorted(wanted))}")
        if include_timeline:
            await self.build_timeline(job, [dataset], step="timeline")
        else:
            job.done("timeline", "Skipped", status="skipped")

    # ------------------------------------------------------------- documents

    async def documents(self, dataset: str) -> list[dict]:
        if dataset in self._doc_cache:
            return self._doc_cache[dataset]
        info = directory.state.datasets.get(dataset)
        if not info or not info.id:
            return []
        owner = await directory.user(info.memory_of) if info.memory_of else await directory.admin()
        items = await cognee.datasets.list_data(UUID(info.id), user=owner)
        docs = []
        for item in items:
            loc = _location(getattr(item, "raw_data_location", None))
            docs.append({
                "id": str(item.id),
                "name": item.name,
                "extension": getattr(item, "extension", ""),
                "dataset": dataset,
                "location": str(loc) if loc else "",
                "size": loc.stat().st_size if loc and loc.exists() else 0,
            })
        docs.sort(key=lambda d: d["name"])
        self._doc_cache[dataset] = docs
        return docs

    def read_text(self, doc: dict) -> str:
        path = Path(doc["location"]) if doc.get("location") else None
        if not path or not path.exists():
            return ""
        if path.suffix.lower() in {".md", ".txt", ".csv", ".json", ".rst", ".html", ".xml", ".eml"}:
            return path.read_text(errors="replace")
        return ""

    async def document_text(self, person: str, dataset: str, name: str) -> str:
        if dataset not in await self.readable_names(person):
            raise PermissionError(f"{person} cannot read {dataset}")
        doc = next((d for d in await self.documents(dataset) if d["name"] == name), None)
        if not doc:
            raise KeyError(name)
        audit.record(person, "read_document", datasets=[dataset], document=name)
        return self.read_text(doc)

    async def readable_names(self, person: str) -> list[str]:
        if person == ADMIN_ID:
            return list(directory.state.datasets)
        return await directory.readable_names(person)

    async def _readable(self, person: str) -> list:
        if person == ADMIN_ID:
            admin = await directory.admin()
            return [d for d in await cognee.datasets.list_datasets(user=admin)]
        return await directory.readable(person)

    # --------------------------------------------------------------- search

    async def search(self, person: str, query: str, search_type: str, datasets: list[str] | None = None,
                     top_k: int = 10, only_context: bool = False, session_id: str | None = None) -> dict:
        user = await directory.user(person)
        readable = await self._readable(person)
        allowed = {d.name: d.id for d in readable}
        wanted = datasets or list(allowed)
        denied = [d for d in wanted if d not in allowed]
        ids = [allowed[d] for d in wanted if d in allowed]
        started = time.time()
        results: list = []
        error = ""
        if ids:
            try:
                results = await cognee.search(
                    query_text=query,
                    query_type=SearchType[search_type],
                    user=user,
                    dataset_ids=ids,
                    top_k=top_k,
                    only_context=only_context,
                    session_id=session_id or f"lab-{int(time.time() * 1000)}",
                )
            except Exception as exc:  # show cognee's own message in the search lab
                error = f"{type(exc).__name__}: {exc}"
        audit.record(person, "search", search_type=search_type, query=query,
                     datasets=[d for d in wanted if d in allowed], denied=denied)
        return {
            "search_type": search_type,
            "query": query,
            "searched": [d for d in wanted if d in allowed],
            "denied": denied,
            "elapsed_ms": int((time.time() - started) * 1000),
            "error": error,
            "results": _clean(results),
        }

    async def passages(self, person: str, query: str, datasets: list[str], top_k: int = 4) -> list[dict]:
        """Nearest chunks per dataset, each tagged with the document it came from."""
        if not datasets:
            return []
        user = await directory.user(person)
        readable = {d.name: d.id for d in await self._readable(person)}
        ids = [readable[d] for d in datasets if d in readable]
        if not ids:
            return []
        raw = await cognee.search(query_text=query, query_type=SearchType.CHUNKS, user=user, dataset_ids=ids,
                                  top_k=top_k, session_id=f"passages-{int(time.time() * 1000)}")
        out = []
        for block in raw:
            ds = block.get("dataset_name") if isinstance(block, dict) else None
            items = block.get("search_result", []) if isinstance(block, dict) else []
            for item in items if isinstance(items, list) else [items]:
                text = item.get("text", "") if isinstance(item, dict) else str(item)
                if not text:
                    continue
                doc = await self._document_for(ds, text)
                out.append({"dataset": ds, "document": doc, "text": text})
        return out

    async def _document_for(self, dataset: str | None, text: str) -> str:
        if not dataset:
            return ""
        probe = re.sub(r"\s+", " ", text.strip())[:80]
        for doc in await self.documents(dataset):
            body = re.sub(r"\s+", " ", self.read_text(doc))
            if probe and probe in body:
                return doc["name"]
        return ""

    async def graph_context(self, person: str, query: str, datasets: list[str], session_id: str) -> list[dict]:
        """Graph triplets around the question, per dataset, without an LLM call."""
        if not datasets:
            return []
        user = await directory.user(person)
        readable = {d.name: d.id for d in await self._readable(person)}
        ids = [readable[d] for d in datasets if d in readable]
        raw = await cognee.search(query_text=query, query_type=SearchType.GRAPH_COMPLETION, user=user,
                                  dataset_ids=ids, only_context=True, top_k=8, session_id=session_id)
        out = []
        for block in raw:
            if isinstance(block, dict):
                ctx = block.get("search_result")
                text = ctx if isinstance(ctx, str) else "\n".join(map(str, ctx or []))
                text = re.sub(r"Previous conversation:.*?(?=\n\n[^\[]|\Z)", "", text, flags=re.S).strip()
                out.append({"dataset": block.get("dataset_name"), "context": text[:4000]})
        return out

    async def withheld(self, person: str, query: str) -> list[dict]:
        """Datasets the person cannot read that also look relevant.

        Only dataset titles are returned, never content, so the person can ask the
        dataset owner for access. Turn off with SHOW_WITHHELD_SOURCES=false.
        """
        if not settings.show_withheld_sources or person == ADMIN_ID:
            return []
        readable = set(await self.readable_names(person))
        hidden = [n for n, d in directory.state.datasets.items() if n not in readable and d.id and not d.memory_of]
        if not hidden:
            return []
        terms = {t.lower() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{2,}", query)} - STOP
        if not terms:
            return []
        admin = await directory.admin()
        found = []
        try:
            raw = await cognee.search(query_text=query, query_type=SearchType.CHUNKS_LEXICAL, user=admin,
                                      dataset_ids=[UUID(directory.state.datasets[n].id) for n in hidden], top_k=3,
                                      session_id=f"withheld-{int(time.time() * 1000)}")
        except Exception:
            return []
        for block in raw:
            if not isinstance(block, dict):
                continue
            texts = " ".join(i.get("text", "") for i in block.get("search_result", []) if isinstance(i, dict)).lower()
            hits = [t for t in terms if t in texts]
            if len(hits) >= max(2, len(terms) // 3):
                info = directory.state.datasets[block.get("dataset_name")]
                found.append({"dataset": info.name, "title": info.title, "matching_terms": len(hits)})
        return sorted(found, key=lambda f: -f["matching_terms"])

    # ---------------------------------------------------------------- graph

    async def graph(self, person: str, datasets: list[str] | None = None, kinds: set[str] | None = None, limit: int = 600) -> dict:
        user = await directory.user(person)
        readable = {d.name: d for d in await self._readable(person)}
        chosen = [d for d in (datasets or list(readable)) if d in readable]
        kinds = kinds or {"Entity", "EntityType"}
        nodes: dict[str, dict] = {}
        edges: dict[tuple, dict] = {}
        errors: dict[str, str] = {}
        for name in chosen:
            try:
                data = await get_formatted_graph_data(readable[name].id, user)
            except Exception as error:
                errors[name] = f"{type(error).__name__}: {error}"
                continue
            for n in data["nodes"]:
                if n["type"] not in kinds:
                    continue
                entry = nodes.setdefault(n["id"], {
                    "id": n["id"], "label": n["label"], "type": n["type"], "datasets": [],
                    "ontology_uri": n["properties"].get("ontology_uri"),
                    "description": n["properties"].get("description", ""),
                })
                if name not in entry["datasets"]:
                    entry["datasets"].append(name)
            for e in data["edges"]:
                key = (e["source"], e["target"], e["label"])
                edge = edges.setdefault(key, {**e, "datasets": []})
                if name not in edge["datasets"]:
                    edge["datasets"].append(name)
        kept = {k: v for k, v in nodes.items()}
        links = [e for e in edges.values() if e["source"] in kept and e["target"] in kept and e["source"] != e["target"]]
        degree: dict[str, int] = {}
        for e in links:
            degree[e["source"]] = degree.get(e["source"], 0) + 1
            degree[e["target"]] = degree.get(e["target"], 0) + 1
        ranked = sorted(kept.values(), key=lambda n: -degree.get(n["id"], 0))[:limit]
        ids = {n["id"] for n in ranked}
        for n in ranked:
            n["degree"] = degree.get(n["id"], 0)
        audit.record(person, "graph", datasets=chosen)
        return {
            "datasets": chosen,
            "nodes": ranked,
            "edges": [e for e in links if e["source"] in ids and e["target"] in ids],
            "shared_entities": sum(1 for n in ranked if len(n["datasets"]) > 1),
            "errors": errors,
        }

    # --------------------------------------------------------------- memory

    def memory_dataset(self, person: str) -> str:
        return f"memory_{slug(person)}"

    async def remember_turn(self, person: str, session_id: str, question: str, answer: str, context: str) -> str | None:
        """Store an answered turn in the person's own cognee session memory."""
        from cognee.memory.entries import QAEntry

        user = await directory.user(person)
        name = self.memory_dataset(person)
        result = await cognee.remember(QAEntry(question=question, answer=answer, context=context[:6000]),
                                       dataset_name=name, session_id=session_id, user=user, self_improvement=False)
        await self._record_memory_dataset(person, name, user)
        return getattr(result, "entry_id", None)

    async def remember_trace(self, person: str, session_id: str, tool: str, params: dict, summary: str) -> None:
        from cognee.memory.entries import TraceEntry

        user = await directory.user(person)
        await cognee.remember(TraceEntry(origin_function=tool, method_params=params, method_return_value=summary[:2000],
                                         memory_query=params.get("query", "")),
                              dataset_name=self.memory_dataset(person), session_id=session_id, user=user,
                              self_improvement=False)

    async def _record_memory_dataset(self, person: str, name: str, user) -> None:
        if name in directory.state.datasets and directory.state.datasets[name].id:
            return
        for d in await cognee.datasets.list_datasets(user=user):
            if d.name == name:
                title = "Personal memory" if person == ADMIN_ID else f"{directory.person(person).name}: memory"
                directory.record_dataset(name, d.id, source="memory", memory_of=person, title=title,
                                         description="Conversation turns, feedback and agent traces. Only the owner can read it.")

    async def feedback(self, person: str, session_id: str, qa_id: str, score: int, text: str = "") -> bool:
        from cognee.memory.entries import FeedbackEntry

        user = await directory.user(person)
        result = await cognee.remember(FeedbackEntry(qa_id=qa_id, feedback_score=score, feedback_text=text or None),
                                       dataset_name=self.memory_dataset(person), session_id=session_id, user=user,
                                       self_improvement=False)
        audit.record(person, "feedback", session=session_id, score=score)
        return getattr(result, "status", "") != "errored"

    async def session(self, person: str, session_id: str) -> list[dict]:
        user = await directory.user(person)
        try:
            entries = await cognee.session.get_session(session_id=session_id, user=user)
        except Exception:
            return []
        return [_clean(e) for e in entries]

    async def improve(self, person: str, session_ids: list[str]) -> dict:
        user = await directory.user(person)
        name = self.memory_dataset(person)
        result = await cognee.improve(dataset=name, session_ids=session_ids, user=user)
        self._doc_cache.pop(name, None)
        audit.record(person, "improve", datasets=[name], sessions=session_ids)
        return {"dataset": name, "result": _clean(result)}

    # ---------------------------------------------------------------- status

    async def stats(self) -> dict:
        out = {}
        for name, info in directory.state.datasets.items():
            if not info.id:
                continue
            docs = await self.documents(name)
            base = settings.data_dir / "cognee-system" / "databases"
            lance = list(base.glob(f"*/{info.id}.lance.db"))
            graph = list(base.glob(f"*/{info.id}.lbug"))
            out[name] = {
                "documents": len(docs),
                "lancedb_path": str(lance[0]) if lance else "",
                "graph_path": str(graph[0]) if graph else "",
                "lancedb_tables": sorted(p.name.removesuffix(".lance") for p in lance[0].iterdir()) if lance else [],
            }
        return out

    async def reset(self) -> None:
        await cognee.prune.prune_data()
        await cognee.prune.prune_system(graph=True, vector=True, metadata=True, cache=True)
        try:
            await timeline.clear(list(directory.state.datasets))
        except Exception:
            pass
        for name in ("directory.json", "audit.jsonl"):
            path = settings.data_dir / name
            if path.exists():
                path.unlink()
        directory.__init__()
        audit.clear()
        self._doc_cache.clear()
        from cognee.modules.engine.operations.setup import setup

        await setup()


STOP = {
    "the", "and", "for", "with", "what", "why", "who", "how", "did", "does", "was", "were", "are", "our",
    "this", "that", "from", "into", "which", "when", "where", "today", "cost", "about", "have", "has",
}

brain = Brain()
