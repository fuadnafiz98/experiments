"""Schemas for every fact and progress type, and ``schema_violation``.

Port of ``protocol/session-events/schemas.ts`` (upstream-eve/packages/eve/src). Pass
``schema_violation`` as the stream checker's ``validate`` to check payloads as well as the
lifecycle; eve does so in its integration tests.
"""

from typing import Final, Literal

from eve_python.protocol.events.families.call import CALL_PROGRESS_SCHEMAS, CALL_SCHEMAS
from eve_python.protocol.events.families.child import CHILD_SCHEMAS
from eve_python.protocol.events.families.content import CONTENT_PROGRESS_SCHEMAS, CONTENT_SCHEMAS
from eve_python.protocol.events.families.context import CONTEXT_SCHEMAS
from eve_python.protocol.events.families.data import DATA_SCHEMAS
from eve_python.protocol.events.families.delivery import DELIVERY_SCHEMAS
from eve_python.protocol.events.families.interaction import INTERACTION_SCHEMAS
from eve_python.protocol.events.families.model import MODEL_SCHEMAS
from eve_python.protocol.events.families.response import RESPONSE_SCHEMAS
from eve_python.protocol.events.families.session import SESSION_SCHEMAS
from eve_python.protocol.events.families.task import TASK_SCHEMAS
from eve_python.protocol.events.families.turn import TURN_SCHEMAS
from eve_python.protocol.events.families.usage import USAGE_SCHEMAS
from eve_python.protocol.schema import Obj, prettify

FACT_SCHEMAS: Final[dict[str, Obj]] = {
    **SESSION_SCHEMAS,
    **DELIVERY_SCHEMAS,
    **TURN_SCHEMAS,
    **MODEL_SCHEMAS,
    **CONTENT_SCHEMAS,
    **CALL_SCHEMAS,
    **TASK_SCHEMAS,
    **INTERACTION_SCHEMAS,
    **RESPONSE_SCHEMAS,
    **CHILD_SCHEMAS,
    **CONTEXT_SCHEMAS,
    **DATA_SCHEMAS,
    **USAGE_SCHEMAS,
}

PROGRESS_SCHEMAS: Final[dict[str, Obj]] = {
    **CONTENT_PROGRESS_SCHEMAS,
    **CALL_PROGRESS_SCHEMAS,
}


def schema_violation(record: object, kind: Literal["fact", "progress"]) -> str | None:
    """Why a fact or progress record does not match its type's schema, or ``None``.

    A record of a type the catalog does not know passes.
    """
    type = record.get("type") if isinstance(record, dict) else None
    if not isinstance(type, str):
        return f"A {kind} has no type."
    schemas = FACT_SCHEMAS if kind == "fact" else PROGRESS_SCHEMAS
    schema = schemas.get(type)
    if schema is None:
        return None
    issues = schema.issues(record)
    return None if not issues else f"{type}: {prettify(issues)}"
