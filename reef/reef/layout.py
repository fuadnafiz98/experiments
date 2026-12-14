"""Persistent local shard placement and authenticated document payloads."""

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class KeyUnavailable(Exception):
    pass


def load_keys():
    path = os.getenv("REEF_KEYS_FILE")
    if not path:
        return {}
    values = json.loads(Path(path).read_text())
    if not isinstance(values, dict):
        raise ValueError("Expected a mapping of key names to base64 AES-256 keys")
    keys = {}
    for name, value in values.items():
        raw = base64.b64decode(value, validate=True)
        if len(raw) != 32:
            raise ValueError("Expected a 32-byte encryption key")
        keys[name] = AESGCM(raw)
    return keys


def shard(key, count):
    if count == 1:
        return 0
    return int.from_bytes(hashlib.blake2b(str(key).encode(), digest_size=8).digest(), "little") % count


def read_layout(db, name, default=(1, None, None)):
    row = db.execute("SELECT shards,key_name,salt FROM layouts WHERE name=?", (name,)).fetchone()
    return tuple(row) if row else default


def create_layout(db, name, body, keys, defaults=(1, None, None)):
    count, key, salt = defaults
    if "sharding" in body:
        options = body["sharding"]
        if not isinstance(options, dict) or set(options) != {"num_shards"}:
            raise ValueError("Expected sharding.num_shards")
        count = options["num_shards"]
        if type(count) is not int or not 1 <= count <= 256:
            raise ValueError("num_shards must be between 1 and 256")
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
            nonce = os.urandom(12)
            salt = nonce + keys[key].encrypt(nonce, b"", b"reef-key-check")
        else:
            raise ValueError("Expected default or customer-managed encryption with a local key_name")
    if count != 1 or key is not None:
        db.execute("INSERT INTO layouts VALUES(?,?,?,?)", (name, count, key, salt))
    return count, key, salt


class Codec:
    def __init__(self, layout, keys):
        self.count, key, self.salt = layout
        if key is not None and key not in keys:
            raise KeyUnavailable("Namespace key unavailable")
        self.cipher = keys.get(key)
        if self.cipher:
            try:
                self.cipher.decrypt(self.salt[:12], self.salt[12:], b"reef-key-check")
            except (InvalidTag, ValueError) as exc:
                raise KeyUnavailable("Incorrect namespace key") from exc

    def seal(self, key, data):
        if self.cipher is None:
            return data
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, data, self.salt + str(key).encode())

    def open(self, key, data):
        if self.cipher is None:
            return data
        try:
            return self.cipher.decrypt(data[:12], data[12:], self.salt + str(key).encode())
        except (InvalidTag, ValueError) as exc:
            raise KeyUnavailable("Document authentication failed") from exc
