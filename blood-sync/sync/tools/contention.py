"""Build disposable native writers, interrupt one, retry and verify every commit."""
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
import time

root = pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as work:
    path = pathlib.Path(work)
    for source in [*root.glob("*.blood"), root / "sqlite_bridge.c"]:
        shutil.copy(source, path)
    shutil.copy(root / "tools/writer.blood.in", path / "writer.blood")
    subprocess.run(["blood", "build", "sync.main", "-o", "write-log"],
                   cwd=path, check=True)
    db = path / "sync.db"

    def start(name):
        return subprocess.Popen([path / "write-log", db, name])

    interrupted = start("a")
    try:
        deadline = time.monotonic() + 10
        while not db.exists():
            assert time.monotonic() < deadline and interrupted.poll() is None
            time.sleep(.001)
        conn = sqlite3.connect(db, isolation_level=None)
        while True:
            assert time.monotonic() < deadline and interrupted.poll() is None
            try:
                committed = conn.execute("select count(*) from sync_request").fetchone()[0]
            except sqlite3.OperationalError:
                continue
            if committed:
                break
        interrupted.kill()
        assert interrupted.wait() < 0
    finally:
        if interrupted.poll() is None:
            interrupted.kill()
            interrupted.wait()
    conn.close()
    writers = [start(name) for name in "aabc"]
    assert [proc.wait(timeout=30) for proc in writers] == [0] * 4
    conn = sqlite3.connect(db)
    assert conn.execute("pragma integrity_check").fetchone() == ("ok",)
    rows = conn.execute("select seq, delta from sync_delta order by seq").fetchall()
    assert [seq for seq, _ in rows] == list(range(1, 769))
    expected = {f"{name}-{i}".encode() for name in "abc" for i in range(128)}
    assert {val for _, val in rows[::2]} == expected
    assert all(val == b"end" for _, val in rows[1::2])
    receipts = conn.execute("select request, first, last from sync_request").fetchall()
    assert len(receipts) == len(expected)
    assert all(rows[a-1][1] == key and b == a+1 for key, a, b in receipts)
    conn.close()
    print("PASS: killed writer after observing", committed, "commits, recovered 384 batches")
