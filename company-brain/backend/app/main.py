"""HTTP API for the company brain.

Run with: uv run uvicorn app.main:app --port 8000

This is a local demo: the interface chooses who you act as with the X-Person header,
and there is no login. cognee still checks that person's permissions on every read.
"""

from __future__ import annotations

from .settings import apply_environment, settings

apply_environment()

import asyncio  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import time  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402
from dataclasses import asdict  # noqa: E402
from pathlib import Path  # noqa: E402

import httpx  # noqa: E402
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from . import ontology  # noqa: E402
from .agent import agent  # noqa: E402
from .audit import audit  # noqa: E402
from .brain import SEARCH_TYPES, TEXT_SUFFIXES, brain  # noqa: E402
from .directory import ADMIN_ID, directory, slug  # noqa: E402
from .jobs import jobs  # noqa: E402
from .minds import NeedsRebuild, minds  # noqa: E402
from .timeline import timeline  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    await brain.start()
    try:
        await minds.warm_meta()
    except Exception as error:  # the expert index can be rebuilt from the interface
        print(f"Could not warm the expert indexes: {error}")
    yield


app = FastAPI(title="Company brain", lifespan=lifespan)


def acting(person: str | None) -> str:
    person = (person or ADMIN_ID).strip()
    if not directory.ready:
        raise HTTPException(409, "The brain is not set up yet. Run setup from the home page.")
    if person != ADMIN_ID and person not in directory.state.people:
        raise HTTPException(404, f"Unknown person {person}")
    return person


# ------------------------------------------------------------------ status


async def ollama_status() -> dict:
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            tags = (await client.get(f"{settings.ollama_url}/api/tags")).json()
        names = {m.get("name") for m in tags.get("models", [])} | {m.get("model") for m in tags.get("models", [])}

        def has(model: str) -> bool:
            return model in names or f"{model}:latest" in names or model.removesuffix(":latest") in names

        return {
            "reachable": True,
            "models": sorted(n for n in names if n),
            "chat_model_ready": has(settings.chat_model),
            "embedding_model_ready": has(settings.embedding_model),
        }
    except Exception as error:
        return {"reachable": False, "error": str(error), "models": [], "chat_model_ready": False,
                "embedding_model_ready": False}


@app.get("/api/status")
async def status():
    from importlib.metadata import version

    groups = [n for n, d in directory.state.datasets.items() if not d.memory_of]
    counts = await timeline.counts(groups) if directory.ready else {"episodes": 0, "facts": 0}
    stats = await brain.stats() if directory.ready else {}
    return {
        "ollama": {"url": settings.ollama_url, "chat_model": settings.chat_model,
                   "embedding_model": settings.embedding_model, **(await ollama_status())},
        "ready": directory.ready,
        "ingested": any(s["documents"] for s in stats.values()),
        "tenant": directory.state.tenant_name,
        "datasets": len([d for d in directory.state.datasets.values() if not d.memory_of]),
        "documents": sum(s["documents"] for n, s in stats.items() if not directory.state.datasets[n].memory_of),
        "people": len(directory.state.people),
        "timeline": counts,
        "busy": jobs.busy(),
        "versions": {pkg: version(pkg) for pkg in ("cognee", "lancedb", "graphiti-core", "fastapi")},
        "stores": {
            "vectors": "LanceDB, one database per dataset",
            "graph": "Ladybug (embedded), one database per dataset",
            "relational": "SQLite: users, tenant, roles, permissions",
            "timeline": "Graphiti on embedded FalkorDB",
            "data_dir": str(settings.data_dir),
        },
        "show_withheld_sources": settings.show_withheld_sources,
        "sample_questions": directory.state.sample_questions,
    }


# ------------------------------------------------------------------- setup


class SetupRequest(BaseModel):
    include_timeline: bool = True


@app.post("/api/setup")
async def setup(req: SetupRequest):
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    steps = [
        ("directory", "Create tenant, roles and people in cognee"),
        ("add", "Store documents (cognee add)"),
        ("cognify", "Build knowledge graphs with the ontology (cognee cognify)"),
        ("grants", "Grant roles read access to datasets"),
        ("timeline", "Build the timeline with Graphiti"),
    ] + MIND_STEPS

    async def run(j):
        await brain.ingest_corpus(j, req.include_timeline)
        await minds.build(j, brain)

    job = jobs.submit("setup", "Load the sample company", steps, run)
    return job.to_dict()


@app.post("/api/timeline/build")
async def build_timeline():
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    datasets = [n for n, d in directory.state.datasets.items() if d.id and not d.memory_of]
    job = jobs.submit("timeline", "Build the timeline with Graphiti", [("timeline", "Add documents to Graphiti")],
                      lambda j: brain.build_timeline(j, datasets))
    return job.to_dict()


@app.post("/api/reset")
async def reset():
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    await brain.reset()
    minds.reset()
    uploads = settings.data_dir / "uploads"
    if uploads.exists():
        shutil.rmtree(uploads)
    return {"ok": True}


@app.get("/api/jobs")
async def list_jobs():
    return jobs.list()


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    if job_id not in jobs.jobs:
        raise HTTPException(404, "No such job")
    return jobs.jobs[job_id].to_dict()


# ---------------------------------------------------------- people, access


@app.get("/api/people")
async def people():
    if not directory.ready:
        return []
    out = [{"id": ADMIN_ID, "name": "Brain administrator", "title": "Owns every dataset", "roles": [],
            "email": settings.admin_email, "readable": [n for n, d in directory.state.datasets.items() if not d.memory_of]}]
    for pid, p in directory.state.people.items():
        readable = await directory.readable_names(pid)
        out.append({**asdict(p), "readable": [d for d in readable if not directory.state.datasets.get(d) or not directory.state.datasets[d].memory_of]})
    return out


@app.get("/api/access")
async def access():
    acting(ADMIN_ID)
    matrix = await directory.access_matrix()
    matrix["role_definitions"] = directory.state.role_datasets
    return matrix


class GrantRequest(BaseModel):
    kind: str = Field(pattern="^(role|person)$")
    key: str
    dataset: str
    grant: bool = True


@app.post("/api/access/grant")
async def grant(req: GrantRequest):
    acting(ADMIN_ID)
    if req.dataset not in directory.state.datasets:
        raise HTTPException(404, "Unknown dataset")
    if req.kind == "role" and req.key not in directory.state.roles:
        raise HTTPException(404, "Unknown role")
    if req.kind == "person" and req.key not in directory.state.people:
        raise HTTPException(404, "Unknown person")
    if req.grant:
        await directory.grant(req.kind, req.key, req.dataset)
    else:
        await directory.revoke(req.kind, req.key, req.dataset)
    directory.forget_cached_users()
    audit.record(ADMIN_ID, "grant" if req.grant else "revoke", principal=f"{req.kind}:{req.key}", datasets=[req.dataset])
    matrix = await directory.access_matrix()
    matrix["role_definitions"] = directory.state.role_datasets
    return matrix


@app.get("/api/audit")
async def audit_log(person: str | None = None):
    return audit.list(person)


# --------------------------------------------------------------- datasets


@app.get("/api/datasets")
async def datasets(x_person: str | None = Header(default=None)):
    person = acting(x_person)
    readable = set(await brain.readable_names(person))
    stats = await brain.stats()
    out = []
    for name, info in directory.state.datasets.items():
        if info.memory_of and info.memory_of != person:
            continue
        roles = sorted(r for r, ds in directory.state.role_datasets.items() if name in ds)
        out.append({**asdict(info), "readable": name in readable, "roles": roles, **stats.get(name, {})})
    return out


@app.get("/api/datasets/{dataset}/documents")
async def dataset_documents(dataset: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    if dataset not in await brain.readable_names(person):
        audit.record(person, "list_documents_denied", denied=[dataset])
        raise HTTPException(403, f"You cannot read {dataset}")
    return [{k: v for k, v in d.items() if k != "location"} for d in await brain.documents(dataset)]


@app.get("/api/datasets/{dataset}/documents/{name}")
async def document(dataset: str, name: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    try:
        return {"dataset": dataset, "name": name, "text": await brain.document_text(person, dataset, name)}
    except PermissionError:
        audit.record(person, "read_document_denied", denied=[dataset], document=name)
        raise HTTPException(403, f"You cannot read {dataset}")
    except KeyError:
        raise HTTPException(404, "No such document")


# -------------------------------------------------------------- ingestion


def _dataset_name(raw: str) -> str:
    name = slug(raw)
    if not name or not re.match(r"^[a-z]", name):
        raise HTTPException(400, "Dataset names start with a letter and use letters, digits and underscores.")
    if name.startswith("memory_"):
        raise HTTPException(400, "Dataset names starting with memory_ are reserved for personal memory.")
    return name


@app.post("/api/ingest/upload")
async def upload(
    dataset: str = Form(...),
    roles: str = Form(""),
    title: str = Form(""),
    description: str = Form(""),
    include_timeline: bool = Form(False),
    files: list[UploadFile] = File(...),
):
    acting(ADMIN_ID)
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    name = _dataset_name(dataset)
    target = settings.data_dir / "uploads" / name / time.strftime("%Y%m%d-%H%M%S")
    saved: list[Path] = []
    skipped = []
    for f in files:
        rel = Path(f.filename or "file").as_posix().lstrip("/")
        if ".." in Path(rel).parts or Path(rel).suffix.lower() not in TEXT_SUFFIXES:
            skipped.append(rel)
            continue
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        saved.append(dest)
    if not saved:
        raise HTTPException(400, f"No supported files. Supported: {', '.join(sorted(TEXT_SUFFIXES))}")
    role_list = [r for r in roles.split(",") if r]
    steps = [("add", "Store files (cognee add)"), ("cognify", "Build the knowledge graph (cognee cognify)"),
             ("grants", "Grant read access"), ("timeline", "Add to the Graphiti timeline"),
             ("minds", "Update the expert index")]
    job = jobs.submit("upload", f"Add {len(saved)} file(s) to {name}", steps,
                      lambda j: ingest_then_update(j, name, saved, role_list, include_timeline, title, description))
    result = job.to_dict()
    result["skipped"] = skipped
    return result


async def ingest_then_update(job, name, files, roles, include_timeline, title, description):
    await brain.ingest_uploads(job, name, files, roles, include_timeline, title, description)
    await minds.update(job, brain)


class PathRequest(BaseModel):
    path: str
    dataset: str
    roles: list[str] = []
    title: str = ""
    description: str = ""
    include_timeline: bool = False


@app.post("/api/ingest/path")
async def ingest_path(req: PathRequest):
    """Import a folder on this machine. Use it for thousands of files."""
    acting(ADMIN_ID)
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    root = Path(req.path).expanduser().resolve()
    if not root.exists():
        raise HTTPException(404, f"{root} does not exist on the server")
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES and not any(part.startswith(".") for part in p.relative_to(root).parts))
    if not files:
        raise HTTPException(400, "No supported files found")
    name = _dataset_name(req.dataset)
    steps = [("add", "Store files (cognee add)"), ("cognify", "Build the knowledge graph (cognee cognify)"),
             ("grants", "Grant read access"), ("timeline", "Add to the Graphiti timeline"),
             ("minds", "Update the expert index")]
    job = jobs.submit("import", f"Import {len(files)} file(s) from {root} into {name}", steps,
                      lambda j: ingest_then_update(j, name, files, req.roles, req.include_timeline, req.title, req.description))
    return job.to_dict()


# ------------------------------------------------------------------- agent


class AskRequest(BaseModel):
    question: str
    history: list[dict] = []
    session_id: str | None = None


@app.post("/api/ask")
async def ask(req: AskRequest, x_person: str | None = Header(default=None)):
    person = acting(x_person)

    async def events():
        try:
            async for event in agent.run(person, req.question, req.history, req.session_id):
                yield f"data: {json.dumps(event, default=str)}\n\n"
        except Exception as error:
            yield f"data: {json.dumps({'type': 'error', 'message': f'{type(error).__name__}: {error}'})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class FeedbackRequest(BaseModel):
    session_id: str
    qa_id: str
    score: int = Field(ge=1, le=5)
    text: str = ""


@app.post("/api/feedback")
async def feedback(req: FeedbackRequest, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    return {"ok": await brain.feedback(person, req.session_id, req.qa_id, req.score, req.text)}


@app.get("/api/memory/{session_id}")
async def memory(session_id: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    return {"dataset": brain.memory_dataset(person), "entries": await brain.session(person, session_id)}


class ImproveRequest(BaseModel):
    session_ids: list[str]


@app.post("/api/memory/improve")
async def improve(req: ImproveRequest, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    try:
        return await brain.improve(person, req.session_ids)
    except Exception as error:
        raise HTTPException(400, f"{type(error).__name__}: {error}")


# ------------------------------------------------------------------ search


@app.get("/api/search/types")
async def search_types():
    return [t for t in SEARCH_TYPES if t["id"] not in {"CYPHER", "NATURAL_LANGUAGE"} or settings.allow_cypher]


class SearchRequest(BaseModel):
    query: str
    search_type: str = "GRAPH_COMPLETION"
    datasets: list[str] | None = None
    top_k: int = 10
    only_context: bool = False


@app.post("/api/search")
async def search(req: SearchRequest, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    if req.search_type not in {t["id"] for t in SEARCH_TYPES}:
        raise HTTPException(400, "Unknown search type")
    return await brain.search(person, req.query, req.search_type, req.datasets, req.top_k, req.only_context)


# ------------------------------------------------------- graph, ontology, time


@app.get("/api/graph")
async def graph(datasets: str = "", kinds: str = "Entity,EntityType", limit: int = 400,
                x_person: str | None = Header(default=None)):
    person = acting(x_person)
    chosen = [d for d in datasets.split(",") if d] or None
    return await brain.graph(person, chosen, set(k for k in kinds.split(",") if k), limit)


@app.get("/api/ontology")
async def get_ontology(x_person: str | None = Header(default=None)):
    person = acting(x_person)
    data = ontology.load()
    g = await brain.graph(person, None, {"Entity", "EntityType"}, 5000)
    return {**data, "grounding": ontology.grounding(g)}


@app.get("/api/timeline")
async def get_timeline(query: str = "", x_person: str | None = Header(default=None)):
    person = acting(x_person)
    groups = [d for d in await brain.readable_names(person) if not directory.state.datasets[d].memory_of]
    try:
        facts = await (timeline.search(query, groups, 20) if query else timeline.facts(groups))
        episodes = await timeline.episodes(groups)
    except Exception as error:
        raise HTTPException(500, f"Graphiti error: {error}")
    audit.record(person, "timeline", datasets=groups, query=query)
    hidden = [d for d, info in directory.state.datasets.items() if d not in groups and not info.memory_of]
    return {"datasets": groups, "not_readable": hidden, "facts": facts, "episodes": episodes}


# ------------------------------------------------------------- experts

MIND_STEPS = [
    ("profiles", "Read people profiles"),
    ("minds", "Build one LanceDB table per person"),
    ("meta", "Build the content, people and work history indexes"),
]


def building_minds() -> bool:
    return any(j.kind in {"minds", "setup"} and j.status in {"queued", "running"} for j in jobs.jobs.values())


def can_delete(person: str, mind: dict) -> bool:
    if person == ADMIN_ID:
        return True
    me = directory.state.people.get(person)
    if me is None:
        return False
    return "executive" in me.roles or me.name == mind["name"].removeprefix("Dr. ")


def is_executive(person: str) -> bool:
    me = directory.state.people.get(person)
    return person == ADMIN_ID or (me is not None and "executive" in me.roles)


@app.post("/api/minds/build")
async def build_minds():
    if not directory.ready:
        raise HTTPException(409, "The brain is not set up yet. Run setup from the home page.")
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    job = jobs.submit("minds", "Build the expert index", MIND_STEPS, lambda j: minds.build(j, brain))
    return job.to_dict()


@app.get("/api/minds")
async def minds_stats(x_person: str | None = Header(default=None)):
    if not directory.ready:
        return minds.stats([])
    person = acting(x_person)
    stats = minds.stats(await brain.readable_names(person))
    for row in stats["minds"]:
        row["can_delete"] = can_delete(person, row)
    stats["can_restore"] = is_executive(person)
    stats["building"] = building_minds()
    stats["stale"] = await minds.stale(brain) if minds.ready else {"added": 0, "changed": 0, "removed": 0}
    return stats


@app.post("/api/minds/update")
async def update_minds():
    if not minds.ready:
        raise HTTPException(409, "The expert index is not built yet.")
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    job = jobs.submit("minds", "Update the expert index", [("minds", "Index added, changed and removed documents")],
                      lambda j: minds.update(j, brain))
    return job.to_dict()


@app.get("/api/minds/eval")
async def minds_eval():
    for path in (settings.data_dir / "minds-eval.json", settings.root / "docs" / "minds-eval.json"):
        if path.exists():
            return json.loads(path.read_text())
    return {}


@app.get("/api/minds/scale")
async def minds_scale():
    return minds.scale_report() or {}


class ExpertRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    candidates: int = Field(4, ge=1, le=8)
    per_mind: int = Field(4, ge=1, le=10)
    answer: bool = True


@app.post("/api/minds/search")
async def minds_search(req: ExpertRequest, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    question = req.question.strip()
    if not question:
        raise HTTPException(422, "Type a question.")
    if not minds.ready:
        raise HTTPException(409, "The expert index is not built yet.")
    readable = await brain.readable_names(person)
    try:
        return await minds.search(person, question, readable, req.candidates, req.per_mind, req.answer)
    except NeedsRebuild as error:
        raise HTTPException(409, str(error))
    except httpx.HTTPError as error:
        raise HTTPException(502, f"The local model did not answer: {error}")


@app.post("/api/minds/cool")
async def minds_cool(x_person: str | None = Header(default=None)):
    person = acting(x_person)
    cooled = minds.cool()
    audit.record(person, "unload_minds", datasets=[], count=cooled)
    return {"cooled": cooled}


@app.post("/api/minds/{slug}/warm")
async def minds_warm(slug: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    if slug not in minds.manifest.get("minds", {}):
        raise HTTPException(404, f"No index for {slug}")
    result = await minds.warm(slug)
    audit.record(person, "load_mind", datasets=[], mind=slug)
    return result


@app.delete("/api/minds/{slug}")
async def minds_delete(slug: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    mind = minds.manifest.get("minds", {}).get(slug)
    if not mind:
        raise HTTPException(404, f"No index for {slug}")
    if not can_delete(person, mind):
        raise HTTPException(403, "Only the person themselves or an executive can delete a personal index.")
    if building_minds():
        raise HTTPException(409, "The expert index is being rebuilt. Try again when it finishes.")
    try:
        result = await minds.delete(slug, person)
    except KeyError:
        raise HTTPException(404, f"No index for {slug}")
    audit.record(person, "delete_mind", datasets=[], mind=slug, rows=result["index_rows_removed"])
    return result


@app.post("/api/minds/{slug}/restore")
async def minds_restore(slug: str, x_person: str | None = Header(default=None)):
    person = acting(x_person)
    if not is_executive(person):
        raise HTTPException(403, "Only an executive can restore a deleted personal index.")
    if slug not in minds.deleted:
        raise HTTPException(404, f"{slug} is not deleted")
    if jobs.busy():
        raise HTTPException(409, "Another job is running.")
    entry = minds.restore(slug)
    audit.record(person, "restore_mind", datasets=[], mind=slug)
    job = jobs.submit("minds", f"Restore {entry['name']}", MIND_STEPS, lambda j: minds.build(j, brain))
    return job.to_dict()


# --------------------------------------------------------- built interface

if settings.web_dist.exists():
    app.mount("/assets", StaticFiles(directory=settings.web_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        candidate = settings.web_dist / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(settings.web_dist / "index.html")
