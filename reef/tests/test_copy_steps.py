"""Copies and branches of large namespaces in short steps: what others see, and what a crash leaves."""

import json
import os
import signal
import sqlite3
import threading
from contextlib import contextmanager

import pytest
from conftest import verified
from test_namespace_drop import left

from reef import bodies, builder, copying, index, maintenance, operations, rewrite, sparse_index
from reef.store import BeingCopied, Missing, StillDropped, Store

KEYS = json.dumps({"one": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="})
SPARSE = {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "tag": {"type": "string", "glob": True},
    "sparse": SPARSE,
}
SIZE = 60
SOURCE = {"branch": {"branch_from_namespace": "source"}, "copy": {"copy_from_namespace": "source"}}


def rows(numbers, mark="old"):
    return [
        {
            "id": number,
            "vector": [float(number % 7), 1.0, 0.5],
            "sparse": {f"d{number % 5}": 1.0, "all": 0.5},
            "text": f"{mark} words number {number}",
            "tag": f"{mark}{number % 3}",
        }
        for number in numbers
    ]


def fill(store, name, numbers, mark="old", **options):
    body = {"upsert_rows": rows(numbers, mark), "schema": SCHEMA, "distance_metric": "cosine_distance"}
    return store.submit(name, body | options)


def documents(store, name):
    """The stored documents by ID; None if there is no namespace."""
    try:
        return {row["id"]: row for row in store.snapshot(name)[1]}
    except Missing:
        return None


@pytest.fixture(autouse=True)
def short(monkeypatch):
    """Let a copy of more than 5 documents take steps, each of one small group of rows."""
    monkeypatch.setenv("REEF_KEYS_FILE", "")
    monkeypatch.setattr(copying, "COPIED_AT_ONCE", 5)
    monkeypatch.setattr(copying, "INDEX_ROWS", 40)
    monkeypatch.setattr(copying, "DOCUMENTS", 9)
    monkeypatch.setattr(copying, "WINDOW_ROWS", 50)
    for name in ("FIRST_WORK_MS", "MIN_WORK_MS", "MAX_WORK_MS"):
        monkeypatch.setattr(copying, name, 0.0001)
    monkeypatch.setattr(index.settings, "drain_pause", 0)


@pytest.fixture(params=bodies.FORMATS)
def store(tmp_path, request, monkeypatch):
    monkeypatch.setenv("REEF_BODY_FORMAT", str(request.param))
    store = Store(tmp_path / "test.db")
    fill(store, "source", range(SIZE))
    return store


def between_steps(monkeypatch, act):
    """Call act(number) after every step of a copy; return the list of the numbers."""
    called = []
    pause = copying._Copy._flush

    def spy(self):
        pause(self)
        called.append(len(called))
        act(called[-1])

    monkeypatch.setattr(copying._Copy, "_flush", spy)
    return called


def in_one_transaction(store, name, body):
    with store.transaction(write=True) as db:
        return store.write(db, name, body)


def everything(store, name):
    """All rows of a namespace, without the number, times and identity that differ in each copy."""
    found = {}
    with store.transaction() as db:
        for table, columns in {**index.TABLES, "field_sets": "kind,stored,field,config,state"}.items():
            columns = columns.removesuffix(",identity")
            found[table] = sorted(
                map(tuple, db.execute(f"SELECT {columns} FROM {table} WHERE name=?", (name,)))
            )
        for one in sparse_index.sets(db, name).values():
            assert one.current
            for table, columns in sparse_index._COPIED.items():
                sql = f"SELECT {columns} FROM {table} WHERE set_id=?"
                found[one.field, one.state, table] = sorted(map(tuple, db.execute(sql, (one.id,))))
        for table, columns in {
            "namespaces": "schema_json,metric,read_only,last_write_at IS NULL",
            "namespace_sizes": "docs,bytes,logical",
            "branches": "parent,depth",
            "layouts": "shards,key_name",
            "untyped_arrays": "field",
            "docs": "key,shard,logical",
        }.items():
            found[table] = [
                tuple(row)
                for row in db.execute(f"SELECT {columns} FROM {table} WHERE name=? ORDER BY 1", (name,))
            ]
        assert not builder.is_dropped(db, name)
    return found, documents(store, name)


@pytest.mark.parametrize("kind", SOURCE)
@pytest.mark.parametrize("options", [{}, {"sharding": {"num_shards": 3}}], ids=["plain", "shards"])
def test_steps_store_what_one_transaction_stores(store, monkeypatch, kind, options):
    if kind == "branch" and options:
        fill(store, "sharded", range(SIZE), **options)
        body = {"branch_from_namespace": "sharded"}
    else:
        body = SOURCE[kind] | options
    steps = between_steps(monkeypatch, lambda number: None)
    response = store.submit("steps", body)
    assert len(steps) > 20
    expected = in_one_transaction(store, "whole", body)
    assert {name: response[name] for name in expected} == expected
    assert everything(store, "steps") == everything(store, "whole")
    assert not verified(store, "steps")
    store.submit("deeper", {"branch_from_namespace": "steps"})
    in_one_transaction(store, "deep", {"branch_from_namespace": "steps"})
    assert everything(store, "deeper") == everything(store, "deep")
    for name in ("source", "steps", "whole", "deeper"):
        store.drop(name)
    assert len(documents(store, "deep")) == SIZE
    assert not verified(store, "deep")


@pytest.mark.parametrize("kind", SOURCE)
def test_nobody_sees_the_destination_before_the_end(store, monkeypatch, kind):
    seen = []

    def look(number):
        with store.transaction() as db:
            seen.append([name for (name,) in db.execute("SELECT name FROM namespaces ORDER BY name")])
        assert documents(store, "new") is None and not store.drop("new")

    between_steps(monkeypatch, look)
    store.submit("new", SOURCE[kind])
    assert len(seen) > 20 and all(names == ["source"] for names in seen)
    assert len(documents(store, "new")) == SIZE


@pytest.mark.parametrize("kind", SOURCE)
@pytest.mark.parametrize("at", [0, 12, -3])
def test_a_copy_is_the_source_at_its_start(store, monkeypatch, kind, at):
    before = documents(store, "source")
    counted = between_steps(monkeypatch, lambda number: None)
    store.submit("counted", SOURCE[kind])
    store.drop("counted")
    chosen = at if at >= 0 else len(counted) + at

    def change(number):
        if number == chosen:
            store.submit("source", {"deletes": [*range(0, SIZE, 2)]})
            fill(store, "source", range(SIZE - 20, SIZE + 9), "new")

    between_steps(monkeypatch, change)
    store.submit("new", SOURCE[kind])
    assert documents(store, "new") == before != documents(store, "source")
    assert not verified(store, "new")
    assert not verified(store, "source")
    store.drop("source")
    assert documents(store, "new") == before


def test_the_source_may_go_during_a_branch(store, monkeypatch):
    before = documents(store, "source")

    def drop(number):
        if number == 30:
            store.drop("source")
            fill(store, "source", range(SIZE), "other")

    between_steps(monkeypatch, drop)
    store.submit("new", SOURCE["branch"])
    assert documents(store, "new") == before
    assert not verified(store, "new")
    store.drop("source")
    store.drop("new")
    with store.transaction() as db:
        assert not db.execute("SELECT count(*) FROM payloads").fetchone()[0]


@pytest.mark.parametrize("kind", SOURCE)
def test_an_index_that_is_not_complete_is_built_after_the_copy(store, monkeypatch, kind):
    with store.transaction(write=True) as db:
        db.execute("UPDATE index_meta SET version=3 WHERE name='source'")
    store.submit("new", SOURCE[kind])
    assert not verified(store, "new")
    with store.transaction() as db:
        assert index.valid(db, store.info(db, "new"))


def test_encrypted_copies(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(KEYS)
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))
    store = Store(tmp_path / "test.db")
    sealed = {"encryption": {"mode": "customer-managed", "key_name": "one"}}
    fill(store, "source", range(SIZE), **sealed)
    fill(store, "plain", range(SIZE))
    before = documents(store, "source")
    store.submit("branch", SOURCE["branch"])
    store.submit("copy", SOURCE["copy"])
    store.submit("sealed", {"copy_from_namespace": "plain"} | sealed)
    nested = {"source_namespace": "plain", "dest_encryption": sealed["encryption"]}
    store.submit("nested", {"copy_from_namespace": nested})
    store.submit("open", SOURCE["copy"] | {"encryption": {"mode": "default"}})
    for name in ("branch", "copy", "sealed", "nested", "open"):
        assert documents(store, name) == before
        assert not verified(store, name)
    with store.transaction() as db:
        assert index.valid(db, store.info(db, "open")) and not index.valid(db, store.info(db, "copy"))
    with store.transaction() as db:
        stored = db.execute("SELECT name FROM layouts WHERE key_name='one' ORDER BY name").fetchall()
        assert [name for (name,) in stored] == ["branch", "copy", "nested", "sealed", "source"]


def test_an_empty_namespace_and_a_small_source_take_one_transaction(store, monkeypatch):
    steps = between_steps(monkeypatch, lambda number: None)
    fill(store, "empty", [1])
    store.submit("small", {"branch_from_namespace": "empty"})
    store.submit("empty", {"deletes": [1]})
    store.submit("empty", SOURCE["copy"])
    assert not steps and len(documents(store, "empty")) == SIZE


def test_requests_that_are_not_valid_fail_as_before(store):
    fill(store, "taken", range(3))
    for name, body, error in (
        ("taken", SOURCE["copy"], "must be empty"),
        ("source", SOURCE["branch"], "must be empty"),
        ("new", {"copy_from_namespace": "nowhere"}, "not found"),
        ("new", SOURCE["copy"] | {"upsert_rows": []}, "standalone"),
        ("new", SOURCE["copy"] | {"encryption": {"mode": "customer-managed", "key_name": "x"}}, "key"),
        ("new", SOURCE["copy"] | {"sharding": {"num_shards": 0}}, "num_shards"),
    ):
        with pytest.raises(ValueError, match=error):
            store.submit(name, body)
        assert not left(store, "new") and not store.copies


def test_a_write_to_the_destination_waits_for_the_copy(store, monkeypatch):
    waiting = threading.Event()
    waited = store.finish_drop
    monkeypatch.setattr(store, "finish_drop", lambda *args: waiting.set() or waited(*args))
    writer = threading.Thread(target=fill, args=(store, "new", [1000], "later"))

    def begin(number):
        if number == 3:
            writer.start()
            assert waiting.wait(10)

    between_steps(monkeypatch, begin)
    store.submit("new", SOURCE["branch"])
    writer.join(10)
    assert documents(store, "new").keys() == {*range(SIZE), 1000}
    assert not verified(store, "new")


def test_a_write_that_waited_too_long_is_told_to_try_again(store, monkeypatch):
    raised = []

    def begin(number):
        if number == 3:
            monkeypatch.setattr(store.write_queue, "wait", 0.01)
            for body in ({"upsert_rows": [{"id": 1}]}, SOURCE["copy"]):
                with pytest.raises(StillDropped) as error:
                    store.submit("new", body)
                raised.append(type(error.value))
            monkeypatch.setattr(store.write_queue, "wait", 15)

    between_steps(monkeypatch, begin)
    store.submit("new", SOURCE["branch"])
    assert raised == [BeingCopied] * 2 and len(documents(store, "new")) == SIZE


@pytest.mark.parametrize("kind", SOURCE)
def test_a_failed_copy_leaves_nothing(store, monkeypatch, kind):
    for chosen in (0, 5, 20):

        def fail(number, chosen=chosen):
            if number == chosen:
                raise sqlite3.OperationalError("disk I/O error")

        with monkeypatch.context() as patch:
            between_steps(patch, fail)
            with pytest.raises(sqlite3.OperationalError, match="disk I/O"):
                store.submit("new", SOURCE[kind])
        assert not left(store, "new") and not store.copies and not store.copying_log
        assert not verified(store, "source")
    store.submit("new", SOURCE[kind])
    assert not verified(store, "new")


def test_the_worker_leaves_the_rows_of_a_running_copy(store, monkeypatch):
    def remove(number):
        assert builder.finish_drop(store, "new") is True

    between_steps(monkeypatch, remove)
    store.submit("new", SOURCE["branch"])
    assert not verified(store, "new")


@pytest.mark.parametrize("kind", SOURCE)
def test_a_copy_deleted_before_its_name_is_free_leaves_nothing(store, monkeypatch, kind):
    claimed = Store.claimed

    @contextmanager
    def late(self, name):
        with claimed(self, name):
            yield
            with self.transaction(write=True) as db:
                db.execute("DELETE FROM namespaces WHERE name=?", (name,))
                builder.drop(db, name, 0)
            assert builder.finish_drop(self, name) is True

    monkeypatch.setattr(Store, "claimed", late)
    copying.run(store, "new", SOURCE[kind])
    assert not left(store, "new")
    assert not verified(store, "source")


@pytest.mark.parametrize("whole", [True, False])
def test_a_removal_by_another_process_ends_the_copy(store, monkeypatch, whole):
    other = Store(store.path)

    def remove(number):
        if number == 20:
            with monkeypatch.context() as patch:
                if not whole:
                    patch.setattr(builder, "CLEAR_ROWS", 3)
                    patch.setattr(builder, "FIRST_WORK_MS", 0.0001)
                assert (builder.finish_drop(other, "new", make_way=lambda: True) is True) == whole

    between_steps(monkeypatch, remove)
    with pytest.raises(copying.Interrupted):
        store.submit("new", SOURCE["branch"])
    assert not left(store, "new")


@pytest.mark.parametrize("wanted", bodies.FORMATS)
@pytest.mark.parametrize("kind", SOURCE)
def test_documents_may_be_converted_during_a_copy(store, monkeypatch, kind, wanted):
    before = documents(store, "source")
    counted = between_steps(monkeypatch, lambda number: None)
    store.submit("counted", SOURCE[kind])
    store.drop("counted")
    for chosen in (4, len(counted) - 4):

        def convert(number, chosen=chosen):
            if number == chosen:
                monkeypatch.setattr(builder, "dropped", lambda store: [])
                rewrite.rewrite(Store(store.path), wanted)

        with monkeypatch.context() as patch:
            between_steps(patch, convert)
            store.submit("new", SOURCE[kind])
        assert documents(store, "new") == before
        assert not verified(store, "new")
        assert not verified(store, "source")
        store.drop("new")


@contextmanager
def dying(chosen, after):
    """Kill the process with signal 9 at a write transaction, before its commit or after it."""
    counter = iter(range(10**9))
    real = Store.transaction

    @contextmanager
    def transaction(self, write=False, *args, **options):
        number = next(counter) if write else -1
        with real(self, write, *args, **options) as db:
            yield db
            if number == chosen and not after:
                os.kill(os.getpid(), signal.SIGKILL)
        if number == chosen and after:
            os.kill(os.getpid(), signal.SIGKILL)

    Store.transaction = transaction
    try:
        yield
    finally:
        Store.transaction = real


def killed(path, chosen, after, act):
    """Whether a child process that does act(store) was killed there."""
    child = os.fork()
    if child == 0:
        try:
            with dying(chosen, after):
                act(Store(path))
        except BaseException:
            os._exit(1)
        os._exit(0)
    status = os.waitpid(child, 0)[1]
    assert os.WIFSIGNALED(status) or os.WEXITSTATUS(status) == 0
    return os.WIFSIGNALED(status)


@pytest.mark.parametrize("kind", SOURCE)
def test_a_crash_at_any_step_leaves_all_or_nothing(store, monkeypatch, kind):
    monkeypatch.setattr(copying, "INDEX_ROWS", 400)
    before = documents(store, "source")
    complete = steps = 0
    while killed(store.path, steps // 2, steps % 2, lambda own: own.submit("new", SOURCE[kind])):
        steps += 1
        restarted = Store(store.path)
        found = documents(restarted, "new")
        assert found in (None, before)
        startup = maintenance.Startup(restarted)
        startup.start()
        assert startup.wait(20) and startup.worker.wait_idle(20)
        startup.stop(10)
        if found is None:
            assert not complete and not left(restarted, "new")
        else:
            complete += 1
            assert not verified(restarted, "new")
            restarted.drop("new")
        assert not verified(restarted, "source")
        assert documents(restarted, "source") == before
        with restarted.transaction() as db:
            assert db.execute("SELECT count(*) FROM payloads").fetchone()[0] == SIZE
    assert steps > 10 and complete
    store.drop("new")


def test_an_asynchronous_copy_goes_on_after_a_crash_at_any_step(store, monkeypatch):
    monkeypatch.setattr(copying, "INDEX_ROWS", 400)
    before = documents(store, "source")
    steps = 0
    while True:
        name = f"new{steps}"
        token = operations.enqueue(store, name, SOURCE["copy"])
        if not killed(
            store.path, steps // 2, steps % 2, lambda own, token=token: operations.run(own, token)
        ):
            break
        steps += 1
        restarted = Store(store.path)
        startup = maintenance.Startup(restarted)
        startup.start()
        assert startup.wait(20) and startup.worker.wait_idle(20)
        startup.stop(10)
        with restarted.transaction() as db:
            raw = db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
            assert not db.execute("SELECT 1 FROM pending").fetchone()
        assert json.loads(raw)["result"]["success"]["rows_affected"] == SIZE
        assert documents(restarted, name) == before
        assert not verified(restarted, name)
        restarted.drop(name)
    assert steps > 10


def test_an_asynchronous_copy_reports_progress_and_checks_lifetimes(store, monkeypatch):
    token = operations.enqueue(store, "new", SOURCE["copy"])
    seen = []
    between_steps(monkeypatch, lambda number: seen.append(operations._percent_done[token]))
    operations.run(store, token)
    assert seen == sorted(seen) and seen[0] < 20 and seen[-1] > 80
    with store.transaction() as db:
        done = db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
    success = json.loads(done)["result"]["success"]
    assert success["performance"]["server_total_ms"] >= 0
    late = operations.enqueue(store, "late", SOURCE["copy"])
    store.drop("source")
    fill(store, "source", range(SIZE))
    operations.run(store, late)
    with store.transaction() as db:
        raw = db.execute("SELECT result FROM operations WHERE token=?", (late,)).fetchone()[0]
    assert json.loads(raw)["result"]["error"]["status_code"] == 409
    assert documents(store, "late") is None and not left(store, "late")


def test_an_asynchronous_copy_with_an_unknown_key_ends_with_the_error(store):
    sealed = {"encryption": {"mode": "customer-managed", "key_name": "nowhere"}}
    token = operations.enqueue(store, "new", SOURCE["copy"] | sealed)
    operations.run(store, token)
    with store.transaction() as db:
        raw = db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
    assert json.loads(raw)["result"]["error"]["status_code"] == 400
    assert documents(store, "new") is None and not left(store, "new")


def test_other_writes_go_on_between_the_steps(store, monkeypatch):
    between_steps(monkeypatch, lambda number: fill(store, "other", [number]))
    store.submit("new", SOURCE["branch"])
    assert len(documents(store, "other")) > 20
    assert not verified(store, "new")


def test_the_log_is_flushed_before_the_last_step_and_copied_after_it(store, monkeypatch):
    order = []
    flush, copy = copying._Copy._flush, builder._copy_log
    monkeypatch.setattr(copying._Copy, "_flush", lambda self: order.append("flush") or flush(self))
    monkeypatch.setattr(builder, "_copy_log", lambda *args: order.append("copy") or copy(*args))
    store.submit("new", SOURCE["branch"])
    assert order[-2:] == ["flush", "copy"] and order.count("copy") == 1
