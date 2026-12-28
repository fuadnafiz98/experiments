"""Fixtures and helpers shared by several test files.

Helpers are plain functions; test files import them with `from conftest import ...`.
"""

import copy
import os
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from reef import attributes, bodies, index
from reef.api import create_app
from reef.store import Store

API_KEY = "k"


@pytest.fixture
def client(tmp_path):
    """An in-process API client on a fresh database, authenticated with the admin key."""
    app = create_app(tmp_path / "test.db", API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as test_client:
        yield test_client


@pytest.fixture
def small(monkeypatch):
    """Index settings small enough to train and migrate IVF on a few dozen rows."""
    monkeypatch.setattr(index.settings, "train_min", 32)
    monkeypatch.setattr(index.settings, "migrate", 16)
    return index.settings


def open_store(path, body_format):
    """Open a database that writes documents in a body format, also if the setting is removed later."""
    with mock.patch.dict(os.environ, {bodies.FORMAT_VARIABLE: str(body_format)}):
        return Store(path)


def write(store, name, body):
    """Apply one write request to a Store in its own write transaction; return the response."""
    with store.transaction(write=True) as db:
        return store.write(db, name, copy.deepcopy(body))


def verified(store, name):
    """Return the index inconsistencies of a namespace, an empty list when the index is consistent."""
    with store.transaction() as db:
        return index.verify(store, db, name)


def add_doubled_postings(store, db, name):
    """Add the postings that releases before index format 9 kept of attributes in the ordered index."""
    schema = store.info(db, name)["schema"]
    own = attributes.posted(schema)
    doubled = {field: kind for field, kind in attributes.fields(schema).items() if field not in own}
    attributes.insert(db, name, doubled, list(store.documents(db, name)))


def settle(client, timeout=30):
    """Wait until the server of a started test client has no background job left."""
    assert client.app.state.startup.worker.wait_idle(timeout)
