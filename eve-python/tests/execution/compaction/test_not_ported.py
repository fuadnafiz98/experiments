"""The compaction test files whose modules are not ported: compaction is roadmap 3.4 in
docs/plan.md. One skipped placeholder per upstream file:

- ``check.test.ts`` (``checkHistory``, the check of a compaction result)
- ``fixed-part.test.ts`` (``strategies/budget.ts``)
- ``strategy.test.ts`` and ``strategies/*.test.ts`` (compaction strategies)
- ``call``, ``native``, ``step``, ``threshold`` and ``compaction-evals`` integration tests
"""

import pytest

pytestmark = pytest.mark.skip(reason="compaction is roadmap 3.4 in docs/plan.md")


def test_check_history() -> None:
    pass


def test_fixed_part() -> None:
    pass


def test_strategy() -> None:
    pass


def test_strategies() -> None:
    pass


def test_compaction_integration() -> None:
    pass
