"""An acknowledged write survives the death of the server process.

REEF_DURABILITY_KILLS is the number of times the server is killed, REEF_DURABILITY_SEED the seed.
Killing a process does not lose what the operating system holds in memory. The flush to the disk is
SQLite's part, asked for with ``synchronous=FULL``; the first test checks that every write asks.
"""

import http.client
import os
import random
import socket
import threading
import time

import pytest

from benchmarks.read_perf.shapes import Server
from reef import index_cli
from reef.store import Store

KILLS = int(os.getenv("REEF_DURABILITY_KILLS", "3"))
SEED = int(os.getenv("REEF_DURABILITY_SEED", "7"))
WRITERS = 4
NAMESPACE = "main"
SCHEMA = {"text": {"type": "string", "full_text_search": True}}
WORDS = "reef coral fish wave tide sand shell kelp".split()
FULL = 2  # PRAGMA synchronous
# Small enough that some kills hit a truncating checkpoint, which moves the only copy of a write.
SETTINGS = {"REEF_WAL_CHECKPOINT_BYTES": str(256 * 1024)}
# The server gets no other REEF_ variable of the caller.
if "REEF_BODY_FORMAT" in os.environ:
    SETTINGS["REEF_BODY_FORMAT"] = os.environ["REEF_BODY_FORMAT"]


@pytest.mark.parametrize("build_default", ["OFF", "NORMAL", "FULL"])
def test_write_transactions_flush_whatever_the_sqlite_build_defaults_to(
    tmp_path, monkeypatch, build_default
):
    connect = Store._connect

    def connect_with_default(store, write):
        db = connect(store, write)
        db.execute(f"PRAGMA synchronous={build_default}")
        return db

    monkeypatch.setattr(Store, "_connect", connect_with_default)
    store = Store(tmp_path / "reef.sqlite")
    with store.transaction(write=True) as db:
        assert db.in_transaction
        assert db.execute("PRAGMA synchronous").fetchone()[0] == FULL
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


class Writer:
    """Changes one row per request in its own range of ids and records what the server acknowledged."""

    def __init__(self, number, seed):
        self.number = number
        self.rng = random.Random(f"{seed}-{number}")
        self.count = 0
        self.rows = {}  # id -> acknowledged row, None once deleted
        self.unanswered = None  # (id, row or None) of the request the kill interrupted
        self.acknowledged = 0
        self.refused = None

    def next_change(self):
        """(id, row) to send: mostly a new row, sometimes an earlier id again; row None deletes it."""
        kind = self.rng.random()
        if self.rows and kind < 0.3:
            row_id = self.rng.choice(list(self.rows))
            if kind < 0.1:
                return row_id, None
        else:
            row_id = self.count * WRITERS + self.number
            self.count += 1
        text = " ".join(self.rng.choices(WORDS, k=6))
        vector = [float(self.rng.randrange(-8, 9)) for _ in range(8)]
        return row_id, {"id": row_id, "n": self.acknowledged, "text": text, "vector": vector}

    def run(self, server):
        """Send changes over one connection until the server dies."""
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=60)
        try:
            while True:
                row_id, row = self.unanswered = self.next_change()
                change = {"deletes": [row_id]} if row is None else {"upsert_rows": [row]}
                body = {**change, "distance_metric": "euclidean_squared", "schema": SCHEMA}
                status, _, answer = server.request(
                    "POST", f"/v2/namespaces/{NAMESPACE}", body, connection=connection
                )
                if status != 200:
                    self.refused = (status, answer)
                    return
                self.rows[row_id] = row
                self.unanswered = None
                self.acknowledged += 1
        except (OSError, http.client.HTTPException):
            pass  # Killed: this request may or may not have been committed.
        finally:
            connection.close()

    def settle(self, stored):
        """Lost or altered ids; adopts the outcome of the unanswered request from `stored`."""
        if self.unanswered:
            row_id, row = self.unanswered
            if stored.get(row_id) == row:
                self.rows[row_id] = row
            self.unanswered = None
        return [row_id for row_id, row in self.rows.items() if stored.get(row_id) != row]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def kill_while_writing(server, writers, seconds):
    """Kill the server with signal 9 about `seconds` after its writers began."""
    threads = [threading.Thread(target=writer.run, args=(server,)) for writer in writers]
    for thread in threads:
        thread.start()
    time.sleep(seconds)
    server.process.kill()
    server.process.wait()
    for thread in threads:
        thread.join()


def test_acknowledged_writes_survive_sigkill(tmp_path, capsys):
    path = tmp_path / "reef.sqlite"
    rng = random.Random(SEED)
    writers = [Writer(number, SEED) for number in range(WRITERS)]
    server = None
    with open(tmp_path / "server.log", "w") as log:
        try:
            server = Server(path, free_port(), log, settings=SETTINGS)
            server.__enter__()  # Waits until it is ready; it is killed, never stopped.
            for round_number in range(KILLS):
                kill_while_writing(server, writers, rng.uniform(0.05, 1.5))
                assert [writer.refused for writer in writers] == [None] * WRITERS
                server = Server(path, free_port(), log, settings=SETTINGS)
                server.__enter__()
                rows = Store(path, read_only=True).snapshot(NAMESPACE)[1]
                stored = {row["id"]: row for row in rows}
                for writer in writers:
                    assert writer.settle(stored) == [], f"seed {SEED}, kill {round_number}"
                live = sum(row is not None for writer in writers for row in writer.rows.values())
                assert len(rows) == live
                assert index_cli.main(["check", "--db", str(path)]) == 0, capsys.readouterr().out
        finally:
            if server:
                server.process.kill()
                server.process.wait()
    acknowledged = sum(writer.acknowledged for writer in writers)
    assert acknowledged > 0
    print(f"{KILLS} kills, {acknowledged} acknowledged writes")
