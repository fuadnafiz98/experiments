"""Committing ``data.emitted`` facts, in a turn's commit or out of band.

Port of ``harness/session-machine/data.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import SessionPublication
from eve_python.protocol.events.envelope import encode_line_bytes
from eve_python.protocol.events.families.data import validate_custom_data_payload


def commit_data_fact(
    data: Mapping[str, Any], scope: Mapping[str, Any] | None = None
) -> SessionPublication:
    normalized_scope = scope if scope is not None and len(scope) > 0 else None
    fact: dict[str, Any] = {"type": "data.emitted"}
    if normalized_scope is not None:
        fact["scope"] = normalized_scope
    fact["data"] = data
    return commit_of([fact])


def build_out_of_band_data_line_bytes(input: Mapping[str, Any], at: str | None = None) -> bytes:
    from eve_python.harness.session_machine.current import iso_now

    data = validate_custom_data_payload(
        input["kind"], input["value"], None if input.get("id") is None else {"id": input["id"]}
    )
    line = {
        "at": at if at is not None else iso_now(),
        "facts": [{"type": "data.emitted", "data": data}],
        "outOfBand": True,
    }
    return encode_line_bytes(line)
