"""Static service keys with explicit namespace grants."""

import hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .store import check_name


class Forbidden(Exception):
    pass


@dataclass(frozen=True)
class Grant:
    prefix: str
    permissions: frozenset[str]

    def allows(self, permission):
        return "admin" in self.permissions or permission in self.permissions

    def authorize(self, request):
        path = request.scope["path"]
        if self.prefix == "" and self.allows("admin"):
            return
        if path == "/v1/namespaces":
            if self.allows("list"):
                return
            raise Forbidden("List permission required")
        if path == "/" and self.allows("read"):
            return
        parts = path.split("/", 4)
        if (
            len(parts) < 4
            or parts[1] not in ("v1", "v2")
            or parts[2] != "namespaces"
            or not parts[3].startswith(self.prefix)
        ):
            raise Forbidden("Namespace access denied")
        tail = parts[4] if len(parts) == 5 else ""
        if request.method in ("GET", "HEAD") or (
            request.method == "POST" and tail in ("query", "explain_query", "_debug/recall")
        ):
            permission = "read"
        elif request.method == "POST" and tail in ("", "schema", "async"):
            permission = "write"
        else:
            permission = "admin"
        if not self.allows(permission):
            raise Forbidden(f"{permission} permission required")

    def check_sources(self, body):
        for field in ("copy_from_namespace", "branch_from_namespace"):
            if field not in body:
                continue
            source = body[field]
            if isinstance(source, dict):
                source = source.get("source_namespace")
            if (
                not self.allows("read")
                or not isinstance(source, str)
                or not source.startswith(self.prefix)
            ):
                raise Forbidden("Source namespace access denied")


def load(admin):
    grants = {}

    def add(key, prefix, permissions):
        if (
            not isinstance(key, str)
            or not key
            or not key.isascii()
            or not key.isprintable()
            or key.strip() != key
        ):
            raise RuntimeError("Expected a nonempty ASCII bearer token")
        if key in grants:
            raise RuntimeError("API keys must be distinct")
        if prefix != "":
            check_name(prefix)
        if (
            not isinstance(permissions, list)
            or not permissions
            or any(p not in ("list", "read", "write", "admin") for p in permissions)
        ):
            raise RuntimeError("Invalid permissions")
        grants[key] = Grant(prefix, frozenset(permissions))

    add(admin, "", ["admin"])
    if reader := os.getenv("REEF_READ_KEY"):
        add(reader, "", ["read"])
    if path := os.getenv("REEF_ACCESS_FILE"):
        entries = json.loads(Path(path).read_text())
        if not isinstance(entries, list):
            raise RuntimeError("Expected API key grants")
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"key", "prefix", "permissions"}:
                raise RuntimeError("Each grant requires key, prefix and permissions")
            add(**entry)
    return [(f"Bearer {key}".encode(), grant) for key, grant in grants.items()]


def authenticate(request, grants):
    auth = request.headers.get("authorization", "").encode()
    return next((grant for key, grant in grants if hmac.compare_digest(auth, key)), None)
