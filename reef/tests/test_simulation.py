"""Reproducible SQLite state-machine checks with a dictionary oracle.

Every state is also searched by vector, with the vector cache switched on and off.
"""

import os
import random
from copy import deepcopy

import pytest

from reef.config import index_settings
from reef.index import verify
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

SEEDS = tuple(int(seed) for seed in os.getenv("REEF_TEST_SEEDS", "7,42,314159").split(","))
STEPS = int(os.getenv("REEF_TEST_STEPS", "120"))
if not 1 <= STEPS <= 100000:
    raise ValueError("Invalid REEF_TEST_STEPS")
NAMESPACES = ("north", "south", "east", "west")
ACTIONS = ("mixed", "mixed", "mutate", "copy", "branch", "drop", "rollback", "invalid", "reopen")


SCHEMA = {"vector": {"type": "[2]f32", "ann": True}}


class RollbackProbe(Exception):
    pass


def random_vector(rng):
    return [float(rng.randrange(-2, 3)), float(rng.randrange(-2, 3))]


def mixed_write(rng, rows):
    """Model the filter, conditional upsert, conditional patch, and delete stages."""
    upsert_id, patch_id, delete_id = rng.sample(range(8), 3)
    version = rng.randrange(8)
    next_row = {"id": upsert_id, "version": version, "category": rng.choice(["red", "blue"])}
    next_row["vector"] = random_vector(rng)
    requested_patch = {"id": patch_id, "version": version}
    body = {
        "delete_by_filter": ["version", "Eq", 0],
        "patch_by_filter": {"filters": ["category", "Eq", "red"], "patch": {"category": "blue"}},
        "upsert_rows": [next_row],
        "upsert_condition": ["version", "Lt", {"$ref_new": "version"}],
        "patch_rows": [requested_patch],
        "patch_condition": ["version", "Lt", {"$ref_new": "version"}],
        "deletes": [delete_id],
        "delete_condition": ["version", "Gte", version],
        "return_affected_ids": True,
    }

    removed = {key for key, row in rows.items() if row["version"] == 0}
    survivors = {key: row for key, row in rows.items() if key not in removed}
    colored = {key for key, row in survivors.items() if row["category"] == "red"}
    expected = {
        key: dict(row, category="blue") if key in colored else row.copy()
        for key, row in survivors.items()
    }
    upserted = set()
    if upsert_id not in expected or expected[upsert_id]["version"] < version:
        expected[upsert_id] = next_row
        upserted.add(upsert_id)
    patched = set(colored)
    if patch_id in expected and expected[patch_id]["version"] < version:
        expected[patch_id]["version"] = version
        patched.add(patch_id)
    if delete_id in expected and expected[delete_id]["version"] >= version:
        del expected[delete_id]
        removed.add(delete_id)
    return body, expected, {"upserted": upserted, "patched": patched, "deleted": removed}


def assert_reports(response, effects):
    assert response["rows_affected"] == sum(map(len, effects.values()))
    for action, expected in effects.items():
        assert response[f"rows_{action}"] == len(expected)
        reported = response.get(f"{action}_ids", [])
        assert len(reported) == len(expected)
        assert set(reported) == expected


def assert_state(store, model, ancestry):
    with store.transaction() as db:
        assert {row["name"] for row in db.execute("SELECT name FROM namespaces")} == model.keys()
        assert {tuple(row) for row in db.execute("SELECT name,parent,depth FROM branches")} == {
            (name, parent, depth) for name, (parent, depth) in ancestry.items()
        }
        for name, rows in model.items():
            assert {row["id"]: row for row in store.documents(db, name)} == rows, name
            assert verify(store, db, name) == []
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not db.execute(
            "SELECT pid FROM payloads WHERE pid NOT IN (SELECT pid FROM docs)"
        ).fetchall()


def assert_nearest(store, model, vector):
    """Check that exact searches agree with the model, whatever the state of the vector cache."""
    body = {"rank_by": ["vector", "kNN", vector], "top_k": 3, "include_attributes": True}
    with store.transaction() as db:
        for name, rows in model.items():
            info = store.info(db, name)
            in_key_order = ListSource([rows[key] for key in sorted(rows, key=str)])
            expected = search(in_key_order, body, info["schema"], info["metric"])[0]
            for disabled in (set(), {"vector-cache"}):
                index_settings.disabled, before = disabled, index_settings.disabled
                try:
                    source = IndexedSource(store, db, info)
                    found = search(source, body, info["schema"], info["metric"])[0]
                finally:
                    index_settings.disabled = before
                assert found["rows"] == expected["rows"], (name, disabled)


def storage_state(store):
    """Return the stored state, with metadata and physical payloads, for the rollback comparison."""
    with store.transaction() as db:
        return (
            [tuple(row) for row in db.execute("SELECT * FROM namespaces ORDER BY name")],
            [tuple(row) for row in db.execute("SELECT * FROM docs ORDER BY name,key")],
            [tuple(row) for row in db.execute("SELECT * FROM payloads ORDER BY pid")],
        )


def step(store, model, ancestry, rng, action, name):
    if action == "reopen":
        return Store(store.path)
    if action == "drop":
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name=?", (name,))
        model.pop(name, None)
        ancestry.pop(name, None)
    elif action in {"copy", "branch"}:
        sources = [source for source in sorted(model) if source != name]
        if sources:
            source = rng.choice(sources)
            body = {f"{action}_from_namespace": source}
            if model.get(name):
                with pytest.raises(ValueError, match="Destination namespace"):
                    with store.transaction(write=True) as db:
                        store.write(db, name, body)
            else:
                with store.transaction(write=True) as db:
                    store.write(db, name, body)
                    payloads = {
                        namespace: set(
                            map(tuple, db.execute("SELECT key,pid FROM docs WHERE name=?", (namespace,)))
                        )
                        for namespace in (name, source)
                    }
                    if action == "branch":
                        assert payloads[name] == payloads[source]
                    else:
                        assert {key for key, _ in payloads[name]} == {key for key, _ in payloads[source]}
                        assert not (
                            {pid for _, pid in payloads[name]} & {pid for _, pid in payloads[source]}
                        )
                model[name] = deepcopy(model[source])
                ancestry.pop(name, None)
                if action == "branch":
                    ancestry[name] = (source, 1 + ancestry.get(source, (None, 0))[1])
    elif action == "mixed" and name in model:
        body, expected, effects = mixed_write(rng, model[name])
        with store.transaction(write=True) as db:
            response = store.write(db, name, body)
        assert_reports(response, effects)
        model[name] = expected
    else:
        row = {
            "id": rng.randrange(8),
            "version": rng.randrange(8),
            "category": rng.choice(["red", "blue"]),
            "vector": random_vector(rng),
        }
        body = {"schema": SCHEMA, "distance_metric": "euclidean_squared", "upsert_rows": [row]}
        before = storage_state(store) if action in {"invalid", "rollback"} else None
        if action == "invalid":
            body["upsert_rows"].append({"id": "wrong-type", "version": 1})
            with pytest.raises(ValueError, match="Expected id type uint"):
                with store.transaction(write=True) as db:
                    store.write(db, name, body)
        elif action == "rollback":
            row["staged_only"] = "value"
            with pytest.raises(RollbackProbe):
                with store.transaction(write=True) as db:
                    store.write(db, name, body)
                    assert row in list(store.documents(db, name))
                    raise RollbackProbe
        else:
            with store.transaction(write=True) as db:
                store.write(db, name, body)
            model.setdefault(name, {})[row["id"]] = row
        if before is not None:
            assert storage_state(store) == before
    return store


@pytest.mark.parametrize("seed", SEEDS)
def test_sqlite_state_machine(tmp_path, seed):
    rng = random.Random(seed)
    store = Store(tmp_path / "reef.sqlite")
    model = {}
    ancestry = {}
    for index in range(STEPS):
        name = rng.choice(NAMESPACES)
        action = rng.choice(ACTIONS)
        try:
            store = step(store, model, ancestry, rng, action, name)
            assert_state(store, model, ancestry)
            assert_nearest(store, model, random_vector(rng))
        except (Exception, pytest.fail.Exception) as exc:
            exc.add_note(f"Simulation seed={seed}, step={index}, action={action}, namespace={name}")
            raise
