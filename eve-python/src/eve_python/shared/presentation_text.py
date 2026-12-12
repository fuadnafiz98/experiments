"""Port of ``normalizePresentationText`` from ``shared/presentation-text.ts``
(upstream-eve/packages/eve/src)."""

import re
import unicodedata

MAX_ACTIVITY_TEXT_LENGTH = 500

_WHITESPACE = re.compile(r"\s+")


def normalize_presentation_text(text: str) -> str:
    replaced = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text)
    return _WHITESPACE.sub(" ", replaced).strip()[:MAX_ACTIVITY_TEXT_LENGTH]
