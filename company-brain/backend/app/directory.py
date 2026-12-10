"""People, roles and dataset permissions.

cognee is the source of truth for who can read what: users, the tenant, roles, and
read grants on datasets all live in cognee's relational store and cognee enforces them
on every search. This module seeds them from corpus/access.yaml and keeps a small
directory.json with display details (names, titles) that cognee does not store.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from dataclasses import asdict, dataclass, field
from typing import Any
from uuid import UUID

import yaml
from sqlalchemy import select

from cognee.infrastructure.databases.relational import get_relational_engine
from cognee.modules.data.models import Dataset
from cognee.modules.users.methods import create_user, get_user
from cognee.modules.users.models import ACL, Permission, Role, User
from cognee.modules.users.models.Principal import Principal
from cognee.modules.users.permissions.methods.get_all_user_permission_datasets import (
    get_all_user_permission_datasets,
)
from cognee.modules.users.permissions.methods.give_permission_on_dataset import give_permission_on_dataset
from cognee.modules.users.permissions.methods.revoke_permission_on_dataset import revoke_permission_on_dataset
from cognee.modules.users.roles.methods import add_user_to_role, create_role
from cognee.modules.users.tenants.methods import add_user_to_tenant, create_tenant

from .settings import settings

ADMIN_ID = "admin"
STATE_FILE = "directory.json"


def check_access_map(spec: dict) -> None:
    """Find every problem in access.yaml before creating anything, so a bad entry cannot leave a half-built brain."""
    from email_validator import EmailNotValidError, validate_email

    problems = []
    roles = spec.get("roles") or {}
    datasets = spec.get("datasets") or {}
    for role, names in roles.items():
        problems += [f"role {role}: unknown dataset {d}" for d in names or [] if d not in datasets]
    seen = set()
    for entry in spec.get("people") or []:
        who = entry.get("name") or entry.get("email") or "a person"
        try:
            validate_email(entry.get("email", ""), check_deliverability=False)
        except EmailNotValidError as error:
            problems.append(f"{who}: {error}")
        pid = (entry.get("email") or "").split("@")[0]
        if pid in seen:
            problems.append(f"{who}: another person has the same email name {pid}")
        seen.add(pid)
        problems += [f"{who}: unknown role {r}" for r in entry.get("roles") or [] if r not in roles]
    if problems:
        raise ValueError("access.yaml has problems, nothing was created:\n" + "\n".join(problems))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


@dataclass
class Person:
    id: str
    name: str
    email: str
    title: str
    roles: list[str]
    user_id: str = ""


@dataclass
class DatasetInfo:
    name: str
    title: str
    description: str
    id: str = ""
    source: str = "corpus"
    memory_of: str | None = None


@dataclass
class DirectoryState:
    tenant_name: str = ""
    tenant_id: str = ""
    admin_user_id: str = ""
    roles: dict[str, str] = field(default_factory=dict)
    role_datasets: dict[str, list[str]] = field(default_factory=dict)
    people: dict[str, Person] = field(default_factory=dict)
    datasets: dict[str, DatasetInfo] = field(default_factory=dict)
    sample_questions: list[dict] = field(default_factory=list)


class Directory:
    def __init__(self) -> None:
        self.state = DirectoryState()
        self._lock = asyncio.Lock()
        self._users: dict[str, User] = {}

    # ------------------------------------------------------------ persistence

    @property
    def path(self):
        return settings.data_dir / STATE_FILE

    def load(self) -> bool:
        if not self.path.exists():
            return False
        raw = json.loads(self.path.read_text())
        self.state = DirectoryState(
            tenant_name=raw["tenant_name"],
            tenant_id=raw["tenant_id"],
            admin_user_id=raw["admin_user_id"],
            roles=raw["roles"],
            role_datasets=raw["role_datasets"],
            people={k: Person(**v) for k, v in raw["people"].items()},
            datasets={k: DatasetInfo(**v) for k, v in raw["datasets"].items()},
            sample_questions=raw.get("sample_questions", []),
        )
        return True

    def save(self) -> None:
        data = asdict(self.state)
        self.path.write_text(json.dumps(data, indent=2))

    @property
    def ready(self) -> bool:
        return bool(self.state.admin_user_id)

    def access_map(self) -> dict[str, Any]:
        return yaml.safe_load((settings.corpus_dir / "access.yaml").read_text())

    # -------------------------------------------------------------- bootstrap

    async def bootstrap(self, log=print) -> None:
        """Create the admin, tenant, roles and people in cognee from access.yaml."""
        async with self._lock:
            if self.ready:
                return
            spec = self.access_map()
            check_access_map(spec)
            admin = await create_user(settings.admin_email, secrets.token_urlsafe(16), is_superuser=True, is_verified=True)
            log(f"Created brain administrator {settings.admin_email}")
            tenant_id = await create_tenant(spec["tenant"], admin.id)
            log(f"Created tenant {spec['tenant']}")
            state = DirectoryState(
                tenant_name=spec["tenant"],
                tenant_id=str(tenant_id),
                admin_user_id=str(admin.id),
                role_datasets={r: list(ds) for r, ds in spec["roles"].items()},
                sample_questions=spec.get("sample_questions", []),
            )
            for role_name in spec["roles"]:
                state.roles[role_name] = str(await create_role(role_name, admin.id))
            log(f"Created roles: {', '.join(spec['roles'])}")
            for entry in spec["people"]:
                user = await create_user(entry["email"], secrets.token_urlsafe(16), is_verified=True)
                await add_user_to_tenant(user.id, tenant_id, admin.id, set_as_active_tenant=True)
                for role_name in entry["roles"]:
                    await add_user_to_role(user.id, UUID(state.roles[role_name]), admin.id)
                pid = entry["email"].split("@")[0]
                state.people[pid] = Person(
                    id=pid, name=entry["name"], email=entry["email"], title=entry.get("title") or "",
                    roles=list(entry["roles"]), user_id=str(user.id),
                )
            log(f"Created {len(spec['people'])} people and added them to the tenant")
            for name, meta in spec["datasets"].items():
                state.datasets[name] = DatasetInfo(name=name, title=meta.get("title") or name, description=meta.get("description") or "")
            self.state = state
            self._users.clear()
            self.save()

    # ------------------------------------------------------------------ users

    async def user(self, person_id: str) -> User:
        """The cognee user for a person id, or the administrator for 'admin'."""
        user_id = self.state.admin_user_id if person_id == ADMIN_ID else self.person(person_id).user_id
        if user_id not in self._users:
            self._users[user_id] = await get_user(UUID(user_id))
        return self._users[user_id]

    def forget_cached_users(self) -> None:
        self._users.clear()

    def person(self, person_id: str) -> Person:
        if person_id not in self.state.people:
            raise KeyError(f"Unknown person {person_id}")
        return self.state.people[person_id]

    async def admin(self) -> User:
        return await self.user(ADMIN_ID)

    # ------------------------------------------------------------ permissions

    async def readable(self, person_id: str) -> list[Dataset]:
        """Datasets cognee lets this person read, through roles or direct grants."""
        user = await self.user(person_id)
        found = await get_all_user_permission_datasets(user, "read")
        unique = {d.id: d for d in found}
        return sorted(unique.values(), key=lambda d: d.name)

    async def readable_names(self, person_id: str) -> list[str]:
        return [d.name for d in await self.readable(person_id)]

    def record_dataset(self, name: str, dataset_id: UUID, **meta) -> DatasetInfo:
        info = self.state.datasets.get(name) or DatasetInfo(
            name=name, title=meta.get("title") or name.replace("_", " ").capitalize(),
            description=meta.get("description", ""),
        )
        info.id = str(dataset_id)
        for key in ("source", "memory_of"):
            if key in meta:
                setattr(info, key, meta[key])
        if meta.get("title"):
            info.title = meta.get("title") or name
        if meta.get("description"):
            info.description = meta.get("description") or ""
        self.state.datasets[name] = info
        self.save()
        return info

    async def _principal(self, kind: str, key: str) -> Principal:
        engine = get_relational_engine()
        async with engine.get_async_session() as session:
            if kind == "role":
                return await session.get(Role, UUID(self.state.roles[key]))
            return await session.get(User, UUID(self.person(key).user_id))

    async def grant(self, kind: str, key: str, dataset: str, permission: str = "read") -> None:
        info = self.state.datasets[dataset]
        principal = await self._principal(kind, key)
        await give_permission_on_dataset(principal, UUID(info.id), permission)
        if kind == "role" and dataset not in self.state.role_datasets.setdefault(key, []):
            self.state.role_datasets[key].append(dataset)
            self.save()

    async def revoke(self, kind: str, key: str, dataset: str, permission: str = "read") -> None:
        info = self.state.datasets[dataset]
        principal = await self._principal(kind, key)
        await revoke_permission_on_dataset(principal, UUID(info.id), permission)
        if kind == "role" and dataset in self.state.role_datasets.get(key, []):
            self.state.role_datasets[key].remove(dataset)
            self.save()

    async def apply_role_grants(self, dataset: str, log=print) -> list[str]:
        """Give every role that lists this dataset read permission on it."""
        granted = []
        for role_name, datasets in self.state.role_datasets.items():
            if dataset in datasets:
                await self.grant("role", role_name, dataset)
                granted.append(role_name)
        if granted:
            log(f"Granted read on {dataset} to roles: {', '.join(granted)}")
        return granted

    async def acl_rows(self) -> list[dict]:
        """Every grant cognee holds, read straight from its ACL table."""
        engine = get_relational_engine()
        async with engine.get_async_session() as session:
            rows = await session.execute(
                select(ACL.principal_id, ACL.dataset_id, Permission.name, Principal.type)
                .join(Permission, Permission.id == ACL.permission_id)
                .join(Principal, Principal.id == ACL.principal_id)
            )
            return [
                {"principal_id": str(p), "dataset_id": str(d), "permission": perm, "principal_type": t}
                for p, d, perm, t in rows.all()
            ]

    async def access_matrix(self) -> dict:
        """Who can read each dataset, and whether the grant comes from a role or is direct."""
        rows = await self.acl_rows()
        by_dataset_id = {info.id: name for name, info in self.state.datasets.items() if info.id}
        role_by_id = {rid: name for name, rid in self.state.roles.items()}
        person_by_user = {p.user_id: pid for pid, p in self.state.people.items()}
        role_grants: dict[str, set[str]] = {r: set() for r in self.state.roles}
        direct: dict[str, set[str]] = {p: set() for p in self.state.people}
        for row in rows:
            if row["permission"] != "read" or row["dataset_id"] not in by_dataset_id:
                continue
            ds = by_dataset_id[row["dataset_id"]]
            if row["principal_id"] in role_by_id:
                role_grants[role_by_id[row["principal_id"]]].add(ds)
            elif row["principal_id"] in person_by_user:
                direct[person_by_user[row["principal_id"]]].add(ds)
        people = []
        for pid, person in self.state.people.items():
            cells = {}
            for ds in self.state.datasets:
                via = [r for r in person.roles if ds in role_grants.get(r, set())]
                if ds in direct[pid]:
                    via.append("direct grant")
                cells[ds] = via
            people.append({"person": pid, "cells": cells})
        return {
            "datasets": [asdict(d) for d in self.state.datasets.values()],
            "roles": {r: sorted(v) for r, v in role_grants.items()},
            "direct": {p: sorted(v) for p, v in direct.items()},
            "people": people,
        }


directory = Directory()
