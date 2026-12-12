"""The public JSON form of an interaction, without private fields such as a sign-in's callback.

Port of ``protocol/interaction-json.ts`` (upstream-eve/packages/eve/src). eve builds the input,
``Interaction``, in ``session-projection/ui-selectors.ts``, which is not ported; any dict with
these fields will do. Unknown keys are dropped, as zod's ``parse`` drops them.
"""

from typing import Any

from eve_python.protocol.events.families.interaction import (
    INTERACTION_OUTCOMES_LIST,
    interaction_request_schema,
    sign_in_schema,
)
from eve_python.protocol.schema import JsonValue, Lit, Num, Obj, Str

interaction_json_schema = Obj(
    {
        "interactionId": Str(),
        "request": interaction_request_schema.extend(
            signIn=sign_in_schema.omit("callbackUrl").optional()
        ),
        "call": Obj({"callId": Str(), "name": Str(), "input": JsonValue().optional()}).optional(),
        "status": Lit("open", "settled"),
        "outcome": Lit(*INTERACTION_OUTCOMES_LIST).optional(),
        "reason": Str().optional(),
        "answer": Obj(
            {"interactionId": Str(), "optionId": Str().optional(), "text": Str().optional()}
        ).optional(),
        "turnId": Str(),
        "stepIndex": Num(integer=True, nonnegative=True),
        "taskId": Str().optional(),
    }
)


def interaction_json(value: dict[str, Any]) -> dict[str, Any]:
    """The interaction as clients may see it. Raises ``SchemaError`` for a malformed one."""
    parsed: dict[str, Any] = interaction_json_schema.parse(value)
    return parsed
