"""Invocation ownership keys and attributes.

Port of ``execution/invocation/metadata.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from eve_python.shared.principal_identity import principal_identity
from eve_python.shared.sha256 import sha256_hex

INVOCATION_TOKEN_ATTRIBUTE = "$eve.invocation_token"
INVOCATION_OWNER_ATTRIBUTE = "$eve.invocation_owner"


def invocation_owner_key(auth: Mapping[str, Any] | None) -> str:
    identity = ["anonymous"] if auth is None else principal_identity(auth)
    return sha256_hex(json.dumps(identity, separators=(",", ":"), ensure_ascii=False))


def build_invocation_attributes(metadata: Mapping[str, Any]) -> dict[str, str]:
    return {
        INVOCATION_OWNER_ATTRIBUTE: metadata["ownerKey"],
        INVOCATION_TOKEN_ATTRIBUTE: metadata["continuationToken"],
    }
