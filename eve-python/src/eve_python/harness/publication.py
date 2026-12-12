"""The events of a publication.

Port of ``harness/publication.ts`` (upstream-eve/packages/eve/src).
"""

from eve_python.harness.types import SessionEvent, SessionPublication


def events_of(publication: SessionPublication) -> list[SessionEvent]:
    return list(publication) if isinstance(publication, list) else [publication]
