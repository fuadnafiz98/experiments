"""The marker on eve's default model-retry ``next`` layers.

Port of ``execution/core/default-model-retry-layer.ts`` (upstream-eve/packages/eve/src). eve keys
the marker with ``Symbol.for("eve.harness.next.default-retry-layer")``; here it is a reserved
string key on the harness definition dict, which authored definitions cannot set.
"""

from typing import Final, Literal, NotRequired, TypedDict

DefaultModelRetryLayer: Final = "eve.harness.next.default-retry-layer"

type AfterModelRetry = Literal["length", "missing_final_output"]


class ModelRetry(TypedDict):
    reason: str
    notice: str
    anchorNotice: NotRequired[Literal[True]]
