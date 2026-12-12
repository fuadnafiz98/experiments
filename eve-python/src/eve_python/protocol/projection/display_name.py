"""Display names for tool and agent identifiers.

Port of ``protocol/session-projection/display-name.ts`` (upstream-eve/packages/eve/src).
"""

import re

_SEPARATORS = re.compile(r"[\s_-]+")


def display_name(identifier: str) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", _last_segment(identifier))
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    words = [
        word if len(word) > 1 and word == word.upper() else word.lower()
        for word in _SEPARATORS.split(text)
        if word != ""
    ]
    return identifier if len(words) == 0 else " ".join(words)


def display_title(identifier: str) -> str:
    return _capitalize(display_name(identifier))


def display_proper_name(identifier: str) -> str:
    name = " ".join(word for word in _SEPARATORS.split(_last_segment(identifier)) if word != "")
    return identifier if name == "" else _capitalize(name)


def _last_segment(identifier: str) -> str:
    for segment in reversed(identifier.split("__")):
        if segment != "":
            return segment
    return identifier


def _capitalize(text: str) -> str:
    return text[:1].upper() + text[1:]
