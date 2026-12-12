"""Rules for durable workflow errors.

Port of ``execution/model-port/semantic-errors/rules/workflow.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from eve_python.execution.model_port.semantic_errors.rule import SemanticErrorRule, name_is

WORKFLOW_RULES: tuple[SemanticErrorRule, ...] = (
    SemanticErrorRule(
        id="workflow-store-version-mismatch",
        name="Local session store incompatible",
        tags=("workflow",),
        when=name_is("NewerSchemaError"),
        message=(
            "The local workflow store (`.eve/.workflow-data`) was written by a newer eve version."
        ),
        hint="Upgrade eve, or remove that directory to reset local sessions, then retry.",
    ),
    SemanticErrorRule(
        id="workflow-store-inaccessible",
        name="Local session store inaccessible",
        tags=("workflow",),
        when=name_is("DataDirAccessError"),
        message="The local workflow store (`.eve/.workflow-data`) could not be created or accessed.",  # noqa: E501
        hint="Check filesystem permissions and free disk space, then retry.",
    ),
    SemanticErrorRule(
        id="workflow-replay-divergence",
        name="Durable replay diverged",
        tags=("workflow",),
        when=name_is("ReplayDivergenceError"),
        message=(
            "The durable workflow replay diverged from the recorded run — usually caused by code "
            "changing mid-session in a way the runtime cannot reconcile."
        ),
        hint="Start a fresh session (`/new` in `eve dev`).",
    ),
    SemanticErrorRule(
        id="workflow-event-log-corrupted",
        name="Durable event log corrupted",
        tags=("workflow",),
        when=name_is("CorruptedEventLogError"),
        message="The durable event log for this run is corrupted.",
        hint="Remove `.eve/.workflow-data` to reset local sessions, then retry.",
    ),
    SemanticErrorRule(
        id="workflow-run-not-found",
        name="Session run not found",
        tags=("workflow",),
        when=name_is("WorkflowRunNotFoundError"),
        message=(
            "This session's durable run no longer exists (the local store was reset or pruned)."
        ),
        hint="Start a new session.",
    ),
)
