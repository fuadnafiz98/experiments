"""Static service keys with explicit namespace grants."""

import hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .store import check_name
from .writes import CONDITIONS, FILTER_FIELDS

# Write fields that evaluate filters over stored documents or report which documents
# matched; their results reveal document contents, so they also need read permission.
READ_DEPENDENT_WRITE_FIELDS = frozenset({*CONDITIONS, *FILTER_FIELDS, "return_affected_ids"})

# (method, path below the namespace) of the requests that the write permission allows.
WRITE_ROUTES = frozenset(
    {("POST", ""), ("POST", "schema"), ("POST", "async"), ("DELETE", ""), ("PATCH", "metadata")}
)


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
        if path == "/metrics":
            if self.prefix == "" and (self.allows("metrics") or self.allows("read")):
                return
            raise Forbidden("metrics or read permission on every namespace required")
        parts = path.split("/", 4)
        if (
            len(parts) < 4
            or parts[1] not in ("v1", "v2")
            or parts[2] != "namespaces"
            or not parts[3].startswith(self.prefix)
        ):
            raise Forbidden("Namespace access denied")
        tail = parts[4] if len(parts) == 5 else ""
        if tail == "hint_cache_warm":
            accepted = ("read", "write")
        elif request.method in ("GET", "HEAD") or (
            request.method == "POST" and tail in ("query", "explain_query", "_debug/recall")
        ):
            accepted = ("read",)
        elif (request.method, tail) in WRITE_ROUTES:
            accepted = ("write",)
        else:
            accepted = ("admin",)
        if not any(map(self.allows, accepted)):
            raise Forbidden(f"{' or '.join(accepted)} permission required")

    def metadata_answer(self, result, changed):
        """The answer to a change of metadata: without read permission only what the request set.

        The write permission covers changing metadata, but getting it takes the read permission.
        """
        return result if self.allows("read") else dict(changed)

    def check_reads_in_write(self, body):
        """Require read permission for write fields that reveal stored document contents."""
        if self.allows("read"):
            return
        used = {field for field in READ_DEPENDENT_WRITE_FIELDS if body.get(field) not in (None, False)}
        if used:
            raise Forbidden(f"read permission required for {min(used)}")

    def check_sources(self, body, grants, region):
        """Check the read access a write body needs: inspecting fields and copy sources."""
        self.check_reads_in_write(body)
        for field in ("copy_from_namespace", "branch_from_namespace"):
            if field not in body:
                continue
            source = body[field]
            grant = self
            if isinstance(source, dict):
                if field == "copy_from_namespace":
                    if "source_api_key" in source:
                        key = source["source_api_key"]
                        if (
                            not isinstance(key, str)
                            or not key
                            or not key.isascii()
                            or not key.isprintable()
                            or key.strip() != key
                        ):
                            raise ValueError("Invalid source API key")
                        grant = _lookup(f"Bearer {key}".encode(), grants)
                        if grant is None:
                            raise Forbidden("Source namespace access denied")
                    if "source_region" in source:
                        selected = source["source_region"]
                        if not isinstance(selected, str) or not selected.strip() or selected != region:
                            raise ValueError("Copy source region must match the configured local region")
                    body = {
                        **body,
                        field: {
                            k: v
                            for k, v in source.items()
                            if k not in {"source_api_key", "source_region"}
                        },
                    }
                source = source.get("source_namespace")
            if (
                not grant.allows("read")
                or not isinstance(source, str)
                or not source.startswith(grant.prefix)
            ):
                raise Forbidden("Source namespace access denied")
        return body


MIN_ADMIN_KEY_LENGTH = 16


def admin_key_from_env():
    """Return REEF_API_KEY, refusing a short key unless REEF_ALLOW_WEAK_KEY=1."""
    key = os.environ.get("REEF_API_KEY")
    if key and len(key) < MIN_ADMIN_KEY_LENGTH and os.environ.get("REEF_ALLOW_WEAK_KEY") != "1":
        raise RuntimeError(
            f"REEF_API_KEY must be at least {MIN_ADMIN_KEY_LENGTH} characters "
            "(for example openssl rand -hex 32); set REEF_ALLOW_WEAK_KEY=1 to override"
        )
    return key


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
            or any(p not in ("list", "read", "write", "admin", "metrics") for p in permissions)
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


def _lookup(auth, grants):
    return next((grant for key, grant in grants if hmac.compare_digest(auth, key)), None)


def authenticate(request, grants):
    return _lookup(request.headers.get("authorization", "").encode(), grants)
