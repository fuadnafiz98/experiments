"""eve's session events, stream protocol v27: builders, types, catalog, schemas and checker.

Port of ``protocol/session-events/`` (upstream-eve/packages/eve/src).

Events are plain JSON dicts: ``{"data": {...}, "type": "family.verb", "scope"?: {...}}``, with
camelCase keys exactly as eve writes them. Build them with the functions below; each family
module documents its lifecycle. Group the facts of one transition into a commit line with
:func:`eve_python.protocol.lines.lines_of`.
"""

from eve_python.protocol.events.catalog import (
    FACT_CATALOG,
    PROGRESS_CATALOG,
    TERMINAL_OUTCOMES,
    content_phase,
    is_fact_type,
    is_known_outcome,
    is_progress_type,
    is_terminal_type,
)
from eve_python.protocol.events.checker import (
    SessionEventContractError,
    StreamChecker,
    Violation,
    ViolationRule,
    create_stream_checker,
    register_stream_contract_checker,
)
from eve_python.protocol.events.envelope import (
    HEARTBEAT_RECORD,
    LEASE_ENDED_RECORD,
    MAX_SESSION_LINE_BYTES,
    STREAM_ENDED_RECORD,
    Cause,
    CommitLine,
    ErrorInfo,
    Principal,
    ProgressLine,
    Scope,
    SessionLineTooLargeError,
    StoredLine,
    TransportRecord,
    Usage,
    UserPart,
    ValueReference,
    cause,
    classify_record,
    encode_line,
    encode_line_bytes,
    error_info,
    file_part,
    is_stored_line,
    position_marker,
    scope,
    text_part,
    usage,
    value_reference,
)
from eve_python.protocol.events.facts import (
    Fact,
    Progress,
    SessionEvent,
    SessionEventMeta,
    SessionStreamEvent,
)
from eve_python.protocol.events.families.call import (
    call_input,
    call_progress,
    call_requested,
    call_settled,
    call_started,
    capability,
)
from eve_python.protocol.events.families.child import child_opened, child_sent
from eve_python.protocol.events.families.content import content_completed, content_delta
from eve_python.protocol.events.families.context import (
    UNCHANGED,
    context_settled,
    context_started,
)
from eve_python.protocol.events.families.data import data_emitted, validate_custom_data_payload
from eve_python.protocol.events.families.delivery import (
    delivery_admitted,
    delivery_consumed,
    delivery_settled,
)
from eve_python.protocol.events.families.interaction import (
    interaction_opened,
    interaction_option,
    interaction_request,
    interaction_settled,
)
from eve_python.protocol.events.families.model import (
    model_requested,
    model_retried,
    model_settled,
    model_started,
)
from eve_python.protocol.events.families.response import (
    answer,
    response_admitted,
    response_settled,
    response_submitted,
)
from eve_python.protocol.events.families.session import (
    runtime_identity,
    session_ended,
    session_started,
    trace_context,
)
from eve_python.protocol.events.families.task import task_ended, task_started
from eve_python.protocol.events.families.turn import turn_paused, turn_settled, turn_started
from eve_python.protocol.events.families.usage import usage_recorded
from eve_python.protocol.events.guards import is_completed, is_terminal
from eve_python.protocol.events.schemas import FACT_SCHEMAS, PROGRESS_SCHEMAS, schema_violation

FACT_BUILDERS = {
    "session.started": session_started,
    "session.ended": session_ended,
    "delivery.admitted": delivery_admitted,
    "delivery.consumed": delivery_consumed,
    "delivery.settled": delivery_settled,
    "turn.started": turn_started,
    "turn.paused": turn_paused,
    "turn.settled": turn_settled,
    "model.requested": model_requested,
    "model.started": model_started,
    "model.retried": model_retried,
    "model.settled": model_settled,
    "content.completed": content_completed,
    "call.requested": call_requested,
    "call.started": call_started,
    "call.settled": call_settled,
    "task.started": task_started,
    "task.ended": task_ended,
    "interaction.opened": interaction_opened,
    "interaction.settled": interaction_settled,
    "response.submitted": response_submitted,
    "response.admitted": response_admitted,
    "response.settled": response_settled,
    "child.opened": child_opened,
    "child.sent": child_sent,
    "context.started": context_started,
    "context.settled": context_settled,
    "data.emitted": data_emitted,
    "usage.recorded": usage_recorded,
}
"""The builder of every fact type."""

PROGRESS_BUILDERS = {
    "content.delta": content_delta,
    "call.input": call_input,
    "call.progress": call_progress,
}
"""The builder of every progress type."""

__all__ = [
    "FACT_BUILDERS",
    "FACT_CATALOG",
    "FACT_SCHEMAS",
    "HEARTBEAT_RECORD",
    "LEASE_ENDED_RECORD",
    "MAX_SESSION_LINE_BYTES",
    "PROGRESS_BUILDERS",
    "PROGRESS_CATALOG",
    "PROGRESS_SCHEMAS",
    "STREAM_ENDED_RECORD",
    "TERMINAL_OUTCOMES",
    "UNCHANGED",
    "Cause",
    "CommitLine",
    "ErrorInfo",
    "Fact",
    "Principal",
    "Progress",
    "ProgressLine",
    "Scope",
    "SessionEvent",
    "SessionEventContractError",
    "SessionEventMeta",
    "SessionLineTooLargeError",
    "SessionStreamEvent",
    "StoredLine",
    "StreamChecker",
    "TransportRecord",
    "Usage",
    "UserPart",
    "ValueReference",
    "Violation",
    "ViolationRule",
    "answer",
    "call_input",
    "call_progress",
    "call_requested",
    "call_settled",
    "call_started",
    "capability",
    "cause",
    "child_opened",
    "child_sent",
    "classify_record",
    "content_completed",
    "content_delta",
    "content_phase",
    "context_settled",
    "context_started",
    "create_stream_checker",
    "data_emitted",
    "delivery_admitted",
    "delivery_consumed",
    "delivery_settled",
    "encode_line",
    "encode_line_bytes",
    "error_info",
    "file_part",
    "interaction_opened",
    "interaction_option",
    "interaction_request",
    "interaction_settled",
    "is_completed",
    "is_fact_type",
    "is_known_outcome",
    "is_progress_type",
    "is_stored_line",
    "is_terminal",
    "is_terminal_type",
    "model_requested",
    "model_retried",
    "model_settled",
    "model_started",
    "position_marker",
    "register_stream_contract_checker",
    "response_admitted",
    "response_settled",
    "response_submitted",
    "runtime_identity",
    "schema_violation",
    "scope",
    "session_ended",
    "session_started",
    "task_ended",
    "task_started",
    "text_part",
    "trace_context",
    "turn_paused",
    "turn_settled",
    "turn_started",
    "usage",
    "usage_recorded",
    "validate_custom_data_payload",
    "value_reference",
]
