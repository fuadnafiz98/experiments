"""Compaction errors for histories that stay over the model's limit.

Port of ``shared/compaction-over-limit-error.ts`` (upstream-eve/packages/eve/src).
"""


class CompactionOverLimitError(Exception):
    name: str = "CompactionOverLimitError"


class CompactionResultOverLimitError(CompactionOverLimitError):
    name = "CompactionResultOverLimitError"
