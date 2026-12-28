"""Namespace files: a load of a dump gives the same dump, from one snapshot, and fails loudly."""

import base64
import io
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import verified, write

from reef import export
from reef.layout import KeyUnavailable
from reef.models import HASH
from reef.store import Missing, Store

SCHEMA = {
    "id": "string",
    "title": {"type": "string", "full_text_search": {"stemming": True, "k1": 1.5}},
    "long": {"type": "string", "filterable": False},
    "tags": {"type": "[]string", "glob": True},
    "at": "datetime",
    "owner": "uuid",
    "price": "float",
    "big": "uint",
    "blob": "bytes",
    "vector": "[3]f32",
    "half": "[2]f16",
    "small": "[2]i8",
    "late": {"type": "[][2]f32", "ann": {"late_interaction": True}},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}


def rich_row(row_id, number):
    """Return a document with a value of every kind, some of which are stored in another form."""
    return {
        "id": row_id,
        "title": f'Line one\nline "two" \u2028 naïve 🙂 {number}',
        "long": "x" * 5000 if number % 50 == 0 else "",
        "tags": [f"t{number % 7}", ""] if number % 3 else None,
        "at": "2024-02-29T23:59:59.123456+05:30",
        "owner": "0190A0B0-0000-7000-8000-00000000ABCD",
        "price": (0.1 + 0.2, -0.0, 1.7976931348623157e308, 5e-324, 3)[number % 5],
        "big": 2**64 - 1 - number,
        "blob": base64.b64encode(bytes([number % 256])).decode(),
        "vector": [0.1, number + 1, 1e-40],
        "half": [0.1, 0.2],
        "small": [-128, 127],
        "late": [[1, 0.5]] * (number % 3 + 1),
        "sparse": {"a b": 0.3, "é": 2},
    }


def dumped(store, name):
    output = io.BytesIO()
    export.dump(store, name, output)
    return output.getvalue()


def load(store, name, data):
    return export.load(store, name, io.BytesIO(data))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "reef.sqlite")


def test_a_loaded_dump_is_dumped_byte_for_byte_and_indexed(store, tmp_path):
    ids = [str(n) for n in range(1100)] + ["é", 'quote"', "a\nb", "10 ", "\U0001f642"]
    rows = [rich_row(row_id, number) for number, row_id in enumerate(ids)]
    write(store, "one", {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": rows})
    write(store, "one", {"patch_rows": [{"id": "3", "price": 9, "extra": True}], "deletes": ["4"]})
    write(store, "one", {"schema": {"price": {"drop": True}}})
    data = dumped(store, "one")
    header, *documents = data.splitlines()
    assert json.loads(header)["documents"] == len(documents) == len(rows) - 1
    other = Store(tmp_path / "other.sqlite")
    assert load(other, "two", data) == len(documents)
    assert dumped(other, "two") == data
    assert verified(other, "two") == []
    assert other.snapshot("two")[1] == store.snapshot("one")[1]


def test_the_first_line_names_the_schema_metric_and_format(store):
    write(store, "n", {"upsert_rows": [{"id": 2, "a": 1}, {"id": 10, "a": None}]})
    header, *documents = dumped(store, "n").splitlines()
    assert json.loads(header) == {
        "schema": store.snapshot("n")[0]["schema"],
        "distance_metric": None,
        "format": 1,
        "documents": 2,
    }
    assert documents == [b'{"id":10,"a":null}', b'{"id":2,"a":1}']


def test_embedded_documents_are_loaded_with_their_vectors(store, monkeypatch):
    schema = {"text": {"type": "string", "embed": HASH}}
    write(
        store, "one", {"schema": schema, "upsert_rows": [{"id": n, "text": f"w{n}"} for n in range(200)]}
    )
    data = dumped(store, "one")
    monkeypatch.setattr("reef.models.embed", lambda *args, **kwargs: pytest.fail("embedded again"))
    load(store, "two", data)
    assert dumped(store, "two") == data


@pytest.fixture
def keyring(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"k": base64.b64encode(b"k" * 32).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))


def test_encryption_and_shards_survive_and_are_never_lost_in_silence(tmp_path, keyring, monkeypatch):
    store = Store(tmp_path / "reef.sqlite")
    layout = {"sharding": {"num_shards": 4}, "encryption": {"mode": "customer-managed", "key_name": "k"}}
    write(store, "one", {**layout, "upsert_rows": [{"id": n, "a": "secret"} for n in range(9)]})
    data = dumped(store, "one")
    load(store, "two", data)
    assert dumped(store, "two") == data
    with store.transaction() as db:
        bodies = db.execute("SELECT body FROM docs JOIN payloads USING(pid) WHERE name='two'").fetchall()
    assert len(bodies) == 9 and not any(b"secret" in row[0] for row in bodies)
    monkeypatch.delenv("REEF_KEYS_FILE")
    plain = Store(tmp_path / "plain.sqlite")
    with pytest.raises(ValueError, match="Unconfigured local encryption key"):
        load(plain, "two", data)
    with pytest.raises(KeyUnavailable):
        dumped(Store(tmp_path / "reef.sqlite"), "one")


def test_a_dump_is_one_snapshot(store):
    write(store, "n", {"upsert_rows": [{"id": n, "a": 0} for n in range(2000)]})
    before = dumped(store, "n")

    class Output(io.BytesIO):
        def write(self, data):
            if self.tell() == 0:
                write(store, "n", {"upsert_rows": [{"id": n, "a": 1} for n in range(1500, 2500)]})
            return super().write(data)

    output = Output()
    export.dump(store, "n", output)
    assert output.getvalue() == before != dumped(store, "n")


def test_an_empty_namespace_can_be_dumped_and_filled(store):
    write(store, "one", {"create_namespace": True, "schema": {"id": "uint", "a": "string"}})
    empty = dumped(store, "one")
    assert load(store, "two", empty) == 0
    assert dumped(store, "two") == empty
    write(store, "one", {"upsert_rows": [{"id": 1, "a": "x"}]})
    full = dumped(store, "one")
    assert load(store, "two", full) == 1
    assert dumped(store, "two") == full


def test_load_refuses_a_namespace_that_is_not_empty_or_differs(store):
    write(store, "one", {"upsert_rows": [{"id": 1, "a": "x"}]})
    data = dumped(store, "one")
    with pytest.raises(ValueError, match="has documents"):
        load(store, "one", data)
    write(store, "other", {"create_namespace": True, "schema": {"id": "string"}})
    with pytest.raises(ValueError, match="exists with other settings"):
        load(store, "other", data)
    assert store.snapshot("other")[1] == []
    with pytest.raises(Missing):
        dumped(store, "absent")


def test_load_reports_a_file_that_is_not_complete(store):
    write(store, "one", {"upsert_rows": [{"id": n, "a": "x"} for n in range(700)]})
    lines = dumped(store, "one").splitlines(keepends=True)
    with pytest.raises(ValueError, match="not complete.*600 of 700 documents loaded"):
        load(store, "short", b"".join(lines[:601]))
    with pytest.raises(ValueError, match="500 of 700 documents loaded"):
        load(store, "cut", b"".join(lines[:601])[:-5])
    for data in (b"", b"[]\n", b"SQLite format 3\0", b'{"schema":{}}\n', b'{"format":1}\n'):
        with pytest.raises(ValueError, match="not a namespace file"):
            load(store, "bad", data)
    with pytest.raises(Missing):
        store.snapshot("bad")


@pytest.mark.parametrize("apart", [1, 600])
def test_load_refuses_a_file_with_a_repeated_line_in_the_place_of_a_lost_one(store, apart):
    write(store, "one", {"upsert_rows": [{"id": n, "a": "x"} for n in range(700)]})
    lines = dumped(store, "one").splitlines(keepends=True)
    lines[1 + apart] = lines[1]
    with pytest.raises(ValueError, match="twice|[Dd]uplicate"):
        load(store, "two", b"".join(lines))


def test_load_checks_the_first_line_before_it_creates_the_namespace(store):
    write(store, "one", {"upsert_rows": [{"id": 1, "a": "x"}]})
    header, document = dumped(store, "one").splitlines()
    for change in ({"documents": "1"}, {"documents": True}, {"documents": None}, {"extra": 1}):
        data = json.dumps({**json.loads(header), **change}).encode() + b"\n" + document
        with pytest.raises(ValueError, match="not a namespace file"):
            load(store, "bad", data)
    with pytest.raises(Missing):
        store.snapshot("bad")


def test_load_advises_to_delete_an_existing_namespace_only_if_it_wrote_documents(store, monkeypatch):
    write(store, "one", {"upsert_rows": [{"id": n, "a": "x"} for n in range(700)]})
    lines = dumped(store, "one").splitlines(keepends=True)
    schema = json.loads(lines[0])["schema"]
    for name in ("two", "three"):
        write(store, name, {"create_namespace": True, "schema": schema})
    monkeypatch.setattr(export, "_undo", lambda *args: False)
    with pytest.raises(ValueError, match="delete the namespace"):
        load(store, "two", b"".join(lines[:601]))
    with pytest.raises(ValueError, match=r"\(0 of 700 documents loaded\)"):
        load(store, "three", lines[0] + b"[1]\n")


def test_a_write_request_ends_at_a_number_of_bytes(monkeypatch):
    monkeypatch.setattr(export, "LOAD_BYTES", 20)
    lines = [b'{"id":1}\n', b'{"id":2}\n', b'{"id":3}\n', b'{"id":4}\n']
    assert [len(batch) for batch in export._batches(lines)] == [3, 1]


def test_load_is_not_slowed_by_the_byte_limit_of_clients(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_WRITE_BYTES_PER_SECOND", "100")
    store = Store(tmp_path / "reef.sqlite")
    write(store, "one", {"upsert_rows": [{"id": n, "a": "x" * 50} for n in range(1200)]})
    assert load(store, "two", dumped(store, "one")) == 1200


def run(path, *args, **kwargs):
    env = {**os.environ, "REEF_DB": str(path)}
    command = [sys.executable, "-m", "reef.export", *args]
    cwd = Path(export.__file__).parent.parent
    return subprocess.run(command, env=env, cwd=cwd, capture_output=True, timeout=60, **kwargs)


def test_command_line(tmp_path, store):
    write(store, "one", {"upsert_rows": [{"id": n, "a": "x"} for n in range(5)]})
    piped = run(store.path, "dump", "one")
    assert piped.returncode == 0, piped.stderr
    assert piped.stdout == dumped(store, "one") and b"one: 5 documents" in piped.stderr
    target = tmp_path / "one.ndjson"
    assert run(store.path, "dump", "one", "--output", str(target)).returncode == 0
    assert target.read_bytes() == piped.stdout and target.stat().st_mode & 0o777 == 0o600
    assert run(store.path, "load", "two", input=piped.stdout).returncode == 0
    assert run(store.path, "load", "three", "--input", str(target)).returncode == 0
    assert dumped(store, "two") == dumped(store, "three") == piped.stdout
    failed = run(store.path, "dump", "absent", "--output", str(tmp_path / "absent"))
    assert failed.returncode == 1 and failed.stderr == b"dump failed: namespace 'absent' was not found\n"
    assert not list(tmp_path.glob("absent*"))
    missing = tmp_path / "missing.sqlite"
    assert run(missing, "load", "x", input=piped.stdout).returncode == 2 and not missing.exists()


def test_a_running_server_answers_from_a_loaded_namespace(client):
    rows = [{"id": n, "text": f"word{n % 40} common", "vector": [n, 1.0]} for n in range(600)]
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {"distance_metric": "euclidean_squared", "schema": schema, "upsert_rows": rows}
    assert client.post("/v2/namespaces/one", json=body).status_code == 200
    queries = [
        {"rank_by": ["vector", "ANN", [77.2, 0]], "limit": 5},
        {"rank_by": ["text", "BM25", "word7"], "limit": 5},
        {"rank_by": ["id", "desc"], "filters": ["id", "Lt", 300], "limit": 5},
    ]

    def answers(name):
        found = [client.post(f"/v2/namespaces/{name}/query", json=query) for query in queries]
        return [response.json().get("rows") for response in found]

    assert answers("two") == [None] * 3
    path = client.app.state.startup.store.path
    assert run(path, "load", "two", input=run(path, "dump", "one").stdout).returncode == 0
    assert answers("two") == answers("one") and all(answers("two"))


def test_a_terminated_dump_leaves_no_file(tmp_path, store):
    write(store, "one", {"upsert_rows": [{"id": 1}]})
    script = (
        "import sys, time\n"
        "from reef import export\n"
        "def slow(store, name, output):\n"
        "    print('ready', flush=True)\n"
        "    time.sleep(60)\n"
        "export.dump = slow\n"
        "sys.exit(export.main(sys.argv[1:]))\n"
    )
    target = tmp_path / "out" / "one.ndjson"
    target.parent.mkdir()
    process = subprocess.Popen(
        [sys.executable, "-c", script, "dump", "one", "--db", str(store.path), "--output", str(target)],
        stdout=subprocess.PIPE,
        cwd=Path(export.__file__).parent.parent,
    )
    assert process.stdout.readline() == b"ready\n"
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=20) == 143
    process.stdout.close()
    assert list(target.parent.iterdir()) == []
