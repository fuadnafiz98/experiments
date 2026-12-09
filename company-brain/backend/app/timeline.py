"""Temporal knowledge graph with Graphiti.

cognee builds the document knowledge graph. Graphiti adds the time axis: every
document becomes an episode at the date it describes, facts carry `valid_at` and
`invalid_at`, and a later document that contradicts an earlier fact closes it. For
example, "Tarn Alloys supplies Al-2Sc for NV-7A" is valid from 2026-02-01 and
invalidated when aerospace grades return to Borealis Metals on 2026-05-01.

Graphiti runs on an embedded FalkorDB (falkordblite), so it needs no server. Each
cognee dataset is a Graphiti group, so the same read permissions apply: a search only
covers the groups for the datasets the person can read.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

from pydantic import BaseModel

from .settings import settings

DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")


# Entity types for Graphiti, taken from the top classes of ontology/materials.ttl.
class Material(BaseModel):
    """An alloy, master alloy, ceramic, coating or raw material, such as NV-7A, TBC-9, Al-2Sc or yttria."""


class Organization(BaseModel):
    """A company: a supplier such as Borealis Metals or a customer such as Kestrel Aerospace."""


class Facility(BaseModel):
    """A plant, laboratory or piece of equipment, such as Plant Duisburg or furnace F2."""


class Person(BaseModel):
    """An employee or contact, named in full."""


class QualityEvent(BaseModel):
    """A nonconformance (NCR), 8D root cause report, customer complaint (CCR) or supplier audit."""


class ChangeNotice(BaseModel):
    """An engineering change notice (ECN) or a process specification revision."""


class SafetyIncident(BaseModel):
    """A health and safety incident report."""


ENTITY_TYPES = {
    "Material": Material,
    "Organization": Organization,
    "Facility": Facility,
    "Person": Person,
    "QualityEvent": QualityEvent,
    "ChangeNotice": ChangeNotice,
    "SafetyIncident": SafetyIncident,
}


def reference_time(text: str) -> datetime:
    """The first ISO date in a document, which is when it was written."""
    match = DATE.search(text)
    if match:
        return datetime.fromisoformat(match.group(1)).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


class Timeline:
    def __init__(self) -> None:
        self._graphiti = None
        self._lock = asyncio.Lock()
        self.error: str | None = None

    async def graphiti(self):
        async with self._lock:
            if self._graphiti is not None:
                return self._graphiti
            from graphiti_core import Graphiti
            from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
            from graphiti_core.driver.falkordb_driver import FalkorDriver
            from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
            from graphiti_core.llm_client.config import LLMConfig
            from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
            from redislite.async_falkordb_client import AsyncFalkorDB

            folder = settings.data_dir / "graphiti"
            folder.mkdir(parents=True, exist_ok=True)
            db = AsyncFalkorDB(str(folder / "timeline.db"))
            driver = FalkorDriver(falkor_db=db, database="company_brain")
            llm = LLMConfig(
                api_key="ollama",
                model=settings.chat_model,
                small_model=settings.chat_model,
                base_url=settings.openai_base_url,
                temperature=0.0,
            )
            g = Graphiti(
                graph_driver=driver,
                llm_client=OpenAIGenericClient(config=llm, max_tokens=4096),
                embedder=OpenAIEmbedder(
                    OpenAIEmbedderConfig(
                        api_key="ollama",
                        embedding_model=settings.embedding_model,
                        embedding_dim=settings.embedding_dimensions,
                        base_url=settings.openai_base_url,
                    )
                ),
                cross_encoder=OpenAIRerankerClient(config=llm),
            )
            await g.build_indices_and_constraints()
            self._graphiti = g
            return g

    async def add_document(self, dataset: str, name: str, text: str) -> dict:
        g = await self.graphiti()
        from graphiti_core.nodes import EpisodeType

        result = await g.add_episode(
            name=f"{dataset}/{name}",
            episode_body=text[:12000],
            source=EpisodeType.text,
            source_description=f"{dataset} document {name}",
            reference_time=reference_time(text),
            group_id=dataset,
            entity_types=ENTITY_TYPES,
        )
        return {"entities": len(result.nodes), "facts": len(result.edges)}

    async def _query(self, group: str, cypher: str, **params) -> list[dict]:
        """Run a query on one group. FalkorDB keeps each Graphiti group in its own graph."""
        g = await self.graphiti()
        records, _, _ = await g.driver.clone(database=group).execute_query(cypher, **params)
        return [dict(r) for r in records or []]

    async def _each(self, groups: list[str], cypher: str, **params) -> list[dict]:
        rows: list[dict] = []
        for group in groups:
            try:
                rows.extend(await self._query(group, cypher, **params))
            except Exception as error:  # a group with no episodes has no graph yet
                if "empty" not in str(error).lower() and "not exist" not in str(error).lower():
                    self.error = str(error)
        return rows

    async def facts(self, groups: list[str], limit: int = 400) -> list[dict]:
        if not groups:
            return []
        rows = await self._each(
            groups,
            """
            MATCH (a:Entity)-[e:RELATES_TO]->(b:Entity)
            RETURN e.uuid AS id, e.fact AS fact, e.name AS relation, e.group_id AS dataset,
                   a.name AS source, b.name AS target, e.valid_at AS valid_at,
                   e.invalid_at AS invalid_at, e.expired_at AS expired_at, e.created_at AS created_at
            LIMIT $limit
            """,
            limit=limit,
        )
        for r in rows:
            for k in ("valid_at", "invalid_at", "expired_at", "created_at"):
                r[k] = _iso(r.get(k))
        rows.sort(key=lambda r: (r.get("valid_at") or r.get("created_at") or ""))
        return rows

    async def episodes(self, groups: list[str]) -> list[dict]:
        if not groups:
            return []
        rows = await self._each(
            groups,
            """
            MATCH (ep:Episodic)
            RETURN ep.uuid AS id, ep.name AS name, ep.group_id AS dataset, ep.valid_at AS valid_at
            """,
        )
        for r in rows:
            r["valid_at"] = _iso(r.get("valid_at"))
        rows.sort(key=lambda r: r.get("valid_at") or "")
        return rows

    async def search(self, query: str, groups: list[str], limit: int = 10) -> list[dict]:
        if not groups:
            return []
        g = await self.graphiti()
        edges = await g.search(query, group_ids=groups, num_results=limit)
        return [
            {
                "id": e.uuid,
                "fact": e.fact,
                "relation": e.name,
                "dataset": e.group_id,
                "valid_at": _iso(e.valid_at),
                "invalid_at": _iso(e.invalid_at),
                "expired_at": _iso(e.expired_at),
            }
            for e in edges
        ]

    async def counts(self, groups: list[str]) -> dict:
        try:
            episodes = await self._each(groups, "MATCH (ep:Episodic) RETURN count(ep) AS n")
            facts = await self._each(groups, "MATCH ()-[e:RELATES_TO]->() RETURN count(e) AS n")
            return {"episodes": sum(r["n"] for r in episodes), "facts": sum(r["n"] for r in facts)}
        except Exception as error:  # the timeline is optional; report instead of failing status
            self.error = str(error)
            return {"episodes": 0, "facts": 0}

    async def clear(self, groups: list[str]) -> None:
        await self._each(groups, "MATCH (n) DETACH DELETE n")


timeline = Timeline()
