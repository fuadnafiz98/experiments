"""Persistent local shard placement and authenticated document payloads."""

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import NamedTuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
KEY_CHECK_AAD = b"reef-key-check"
MAX_SHARDS = 256


class KeyUnavailable(Exception):
    """A namespace's encryption key is missing or wrong (HTTP 503)."""


def load_keys(path=None):
    """AES-GCM ciphers by key name from the file at `path` or in REEF_KEYS_FILE, or {} without a file."""
    path = path or os.getenv("REEF_KEYS_FILE")
    if not path:
        return {}
    values = json.loads(Path(path).read_text())
    if not isinstance(values, dict):
        raise ValueError("Expected a mapping of key names to base64 AES-256 keys")
    keys = {}
    for name, value in values.items():
        raw = base64.b64decode(value, validate=True)
        if len(raw) != KEY_BYTES:
            raise ValueError("Expected a 32-byte encryption key")
        keys[name] = AESGCM(raw)
    return keys


def any_lost(before, after):
    """Whether a key of one set of ciphers is missing in another or has another value there."""
    nonce = os.urandom(NONCE_BYTES)
    return any(
        name not in after
        or after[name].encrypt(nonce, b"", KEY_CHECK_AAD) != cipher.encrypt(nonce, b"", KEY_CHECK_AAD)
        for name, cipher in before.items()
    )


def shard(key, count):
    """The shard (0 to count-1) a document key belongs to."""
    if count == 1:
        return 0
    return int.from_bytes(hashlib.blake2b(str(key).encode(), digest_size=8).digest(), "little") % count


class Layout(NamedTuple):
    """A namespace's shard count and, when encrypted, its key name and key-check salt."""

    shards: int = 1
    key_name: str | None = None
    salt: bytes | None = None

    @property
    def encrypted(self):
        """Whether documents are sealed with a customer-managed key."""
        return self.key_name is not None

    @property
    def encryption(self):
        """The `encryption` object that a write sets this layout with."""
        if self.encrypted:
            return {"mode": "customer-managed", "key_name": self.key_name}
        return {"mode": "default"}


def read_layout(db, name, default=Layout()):
    """The namespace's stored Layout, or `default` when it uses the default layout."""
    row = db.execute("SELECT shards,key_name,salt FROM layouts WHERE name=?", (name,)).fetchone()
    return Layout(*row) if row else Layout(*default)


def create_layout(db, name, body, keys, defaults=Layout()):
    """Validate a write's sharding/encryption options, store a non-default layout, return it."""
    count, key, salt = defaults
    if "sharding" in body:
        options = body["sharding"]
        if not isinstance(options, dict) or set(options) != {"num_shards"}:
            raise ValueError("Expected sharding.num_shards")
        count = options["num_shards"]
        if type(count) is not int or not 1 <= count <= MAX_SHARDS:
            raise ValueError(f"num_shards must be between 1 and {MAX_SHARDS}")
    if "encryption" in body:
        config = body["encryption"]
        if config == {"mode": "default"}:
            key, salt = None, None
        elif (
            isinstance(config, dict)
            and set(config) == {"mode", "key_name"}
            and config["mode"] == "customer-managed"
        ):
            key = config["key_name"]
            if not isinstance(key, str) or not key or key not in keys:
                raise ValueError("Unconfigured local encryption key")
            nonce = os.urandom(NONCE_BYTES)
            salt = nonce + keys[key].encrypt(nonce, b"", KEY_CHECK_AAD)
        else:
            raise ValueError("Expected default or customer-managed encryption with a local key_name")
    if count != 1 or key is not None:
        db.execute("INSERT INTO layouts VALUES(?,?,?,?)", (name, count, key, salt))
    return Layout(count, key, salt)


class Codec:
    """Seals and opens document payloads with a namespace's key, or passes them through."""

    def __init__(self, layout, keys):
        self.count, key, self.salt = layout
        if key is not None and key not in keys:
            raise KeyUnavailable("Namespace key unavailable")
        self.cipher = keys.get(key)
        if self.cipher:
            try:
                self.cipher.decrypt(self.salt[:NONCE_BYTES], self.salt[NONCE_BYTES:], KEY_CHECK_AAD)
            except (InvalidTag, ValueError) as exc:
                raise KeyUnavailable("Incorrect namespace key") from exc

    def seal(self, key, data):
        """The stored form of a payload: nonce plus ciphertext bound to the key, or the payload itself."""
        if self.cipher is None:
            return data
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self.cipher.encrypt(nonce, data, self.salt + str(key).encode())

    def open(self, key, data):
        """The payload of a stored body; raises KeyUnavailable when authentication fails."""
        if self.cipher is None:
            return data
        try:
            return self.cipher.decrypt(
                data[:NONCE_BYTES], data[NONCE_BYTES:], self.salt + str(key).encode()
            )
        except (InvalidTag, ValueError) as exc:
            raise KeyUnavailable("Document authentication failed") from exc
