"""Static service keys with explicit namespace grants.

READ_DEPENDENT_WRITE_FIELDS also need read permission, because their results reveal document
contents.
"""

import hmac
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from .store import check_name
from .writes import CONDITIONS, FILTER_FIELDS

logger = logging.getLogger(__name__)

READ_DEPENDENT_WRITE_FIELDS = frozenset({*CONDITIONS, *FILTER_FIELDS, "return_affected_ids"})

WRITE_ROUTES = frozenset(
    {("POST", ""), ("POST", "schema"), ("POST", "async"), ("DELETE", ""), ("PATCH", "metadata")}
)


NOT_PERMITTED = "Your API key does not have permission to perform this action."
NOT_PERMITTED_TO_LIST = (
    "Your API key does not have permission to list namespaces. "
    "Please create a new key with the list permission."
)


class Forbidden(Exception):
    """The key may not do what the request asks for (HTTP 403); the message is for the client."""


def _refusal(reason):
    return Forbidden(f"{NOT_PERMITTED} ({reason})")


@dataclass(frozen=True)
class Grant:
    """What a key may do, and the namespaces it may do it to: exact names and beginnings of names."""

    names: frozenset[str]
    prefixes: tuple[str, ...]
    permissions: frozenset[str]

    @property
    def everywhere(self):
        """Whether the grant covers every namespace."""
        return "" in self.prefixes

    def covers(self, name):
        """Whether a namespace is one of the names or starts with one of the prefixes."""
        return name in self.names or name.startswith(self.prefixes)

    def below(self, asked):
        """(prefixes, names) that cover what the grant covers of the namespaces starting with `asked`."""
        prefixes = {asked if asked.startswith(own) else own for own in self.prefixes}
        return (
            [prefix for prefix in prefixes if prefix.startswith(asked)],
            [name for name in self.names if name.startswith(asked)],
        )

    def allows(self, permission):
        return "admin" in self.permissions or permission in self.permissions

    def authorize(self, request):
        path = request.scope["path"]
        if self.everywhere and self.allows("admin"):
            return
        if path == "/v1/namespaces":
            if self.allows("list"):
                return
            raise Forbidden(NOT_PERMITTED_TO_LIST)
        if path == "/" and self.allows("read"):
            return
        if path == "/metrics":
            if self.everywhere and (self.allows("metrics") or self.allows("read")):
                return
            raise _refusal("metrics or read permission on every namespace required")
        parts = path.split("/", 4)
        if (
            len(parts) < 4
            or parts[1] not in ("v1", "v2")
            or parts[2] != "namespaces"
            or not self.covers(parts[3])
        ):
            raise _refusal("Namespace access denied")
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
            raise _refusal(f"{' or '.join(accepted)} permission required")

    def change_answer(self, result, changed):
        """The answer to a change of metadata or schema: without read permission only the request itself.

        The write permission covers changing them, but seeing their stored values takes the read
        permission.
        """
        return result if self.allows("read") else dict(changed)

    def check_reads_in_write(self, body):
        """Require read permission for write fields that reveal stored document contents."""
        if self.allows("read"):
            return
        used = {field for field in READ_DEPENDENT_WRITE_FIELDS if body.get(field) not in (None, False)}
        if used:
            raise _refusal(f"read permission required for {min(used)}")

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
                            raise _refusal("Source namespace access denied")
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
            if not grant.allows("read") or not isinstance(source, str) or not grant.covers(source):
                raise _refusal("Source namespace access denied")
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


SCOPE_FIELDS = frozenset({"prefix", "prefixes", "names"})


def _scope(entry):
    """The (names, prefixes) of an entry of the access file, which states at least one of either."""
    scope = {field: entry[field] for field in SCOPE_FIELDS & entry.keys()}
    if "prefix" in scope:
        scope["prefix"] = [scope["prefix"]]
    if (
        not scope
        or not all(isinstance(values, list) and values for values in scope.values())
        or entry.keys() - SCOPE_FIELDS != {"key", "permissions"}
    ):
        raise RuntimeError(
            "Each grant requires key, permissions and a prefix, a list of prefixes or a list of names"
        )
    names = scope.get("names", [])
    prefixes = scope.get("prefix", []) + scope.get("prefixes", [])
    for text in [*names, *(prefix for prefix in prefixes if prefix != "")]:
        check_name(text)
    return frozenset(names), tuple(prefixes)


def _warn_about_prefixes(grants):
    """Log each prefix that also begins a longer prefix or a name of another grant.

    The empty prefix is left out, since it means every namespace.
    """
    owners, named = {}, {}
    for number, grant in enumerate(grants):
        for text in {*grant.names, *grant.prefixes}:
            owners.setdefault(text, set()).add(number)
        for text in grant.names:
            named.setdefault(text, set()).add(number)
    ordered = sorted(owners)
    places = {text: place for place, text in enumerate(ordered)}
    for number, grant in enumerate(grants):
        for prefix in sorted(set(grant.prefixes) - {""}):
            for place in range(places[prefix], len(ordered)):
                other = ordered[place]
                if not other.startswith(prefix):
                    break
                if (named.get(prefix, set()) if other == prefix else owners[other]) - {number}:
                    logger.warning(
                        "REEF_ACCESS_FILE: the prefix %r of one grant also covers %r of another grant; "
                        "use names to cover a namespace alone",
                        prefix,
                        other,
                    )
                    break


def load(admin):
    """The configured (authorization header, grant) pairs; raises an error for a malformed setting."""
    grants = {}

    def add(key, names, prefixes, permissions):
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
        if (
            not isinstance(permissions, list)
            or not permissions
            or any(p not in ("list", "read", "write", "admin", "metrics") for p in permissions)
        ):
            raise RuntimeError("Invalid permissions")
        grants[key] = Grant(names, prefixes, frozenset(permissions))

    add(admin, frozenset(), ("",), ["admin"])
    if reader := os.getenv("REEF_READ_KEY"):
        add(reader, frozenset(), ("",), ["read"])
    if path := os.getenv("REEF_ACCESS_FILE"):
        entries = json.loads(Path(path).read_text())
        if not isinstance(entries, list):
            raise RuntimeError("Expected API key grants")
        for entry in entries:
            if not isinstance(entry, dict):
                raise RuntimeError("Each grant must be a JSON object")
            names, prefixes = _scope(entry)
            add(entry["key"], names, prefixes, entry["permissions"])
        _warn_about_prefixes(list(grants.values()))
    return [(f"Bearer {key}".encode(), grant) for key, grant in grants.items()]


def _lookup(auth, grants):
    return next((grant for key, grant in grants if hmac.compare_digest(auth, key)), None)


def authenticate(request, grants):
    return _lookup(request.headers.get("authorization", "").encode(), grants)
