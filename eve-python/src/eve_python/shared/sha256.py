"""SHA-256 digests of text.

Port of ``shared/sha256.ts`` (upstream-eve/packages/eve/src). eve carries a pure-JS fallback
for runtimes without ``node:crypto``; Python always has ``hashlib``.
"""

import base64
import hashlib


def sha256_hex(input: str) -> str:
    return hashlib.sha256(input.encode()).hexdigest()


async def sha256_hex_async(input: str) -> str:
    return sha256_hex(input)


def sha256_base64_url(input: str) -> str:
    digest = hashlib.sha256(input.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")
