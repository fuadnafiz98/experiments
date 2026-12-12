"""Combining policy decisions under a restriction law.

Port of ``shared/restriction.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

type Policy[Q, D] = Callable[[Q], D]


@dataclass(frozen=True)
class Restriction[D]:
    open: D
    meet: Callable[[D, D], D]


def decide[Q, D](law: Restriction[D], policies: Sequence[Policy[Q, D]], question: Q) -> D:
    decision = law.open
    for policy in policies:
        decision = law.meet(decision, policy(question))
    return decision
