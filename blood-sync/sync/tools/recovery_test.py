"""Exercise a WAL-inclusive snapshot with a real Blood writer, then fork history."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import shutil
import subprocess
from recovery import copy_store

root = Path(__file__).resolve().parents[1]
with TemporaryDirectory() as work:
    where = Path(work)
    for f in [*root.glob('*.blood'), root/'sqlite_bridge.c']:
        shutil.copy(f, where)
    shutil.copy(root/'tools/writer.blood.in', where/'main.blood')
    subprocess.run(['blood','build','sync.main','-o','writer'], cwd=where, check=True)

    def write(path, name):
        subprocess.run([where/'writer',path,name], check=True)

    original = where/'original.db'
    snap = where/'snap'
    restored = where/'restored'
    write(original, 'a')
    with closing(sqlite3.connect(original)) as db:
        # Keep a read snapshot open so the second writer leaves live WAL frames.
        db.execute('BEGIN')
        assert db.execute('select count(*) from sync_delta').fetchone() == (256,)
        write(original, 'b')
        assert Path(str(original)+'-wal').stat().st_size>0
        backup = copy_store(original, snap)
        assert backup['store']['edits']==512
        db.rollback()
    write(original, 'c')
    recovery = copy_store(snap, restored, True)
    assert backup['store']['generation']!=recovery['store']['generation']
    fresh = restored/'store.db'
    token = where/'generation'
    token.write_bytes(bytes.fromhex(backup['store']['generation']))
    stale = subprocess.run([where/'writer',fresh,'stale',token], capture_output=True)
    assert stale.returncode > 0 and b'blood failure' in stale.stderr, stale
    token.write_bytes(bytes.fromhex(recovery['store']['generation']))
    for name in ['b','d']:
        subprocess.run([where/'writer',fresh,name,token], check=True)
    with closing(sqlite3.connect(fresh)) as replica, closing(sqlite3.connect(original)) as live:
        query='select seq,delta from sync_delta order by seq'
        before=live.execute(query).fetchall()
        after=replica.execute(query).fetchall()
        assert len(after)==len(before)==768
        assert before[:512]==after[:512] and before[512]!=after[512]
        assert replica.execute('select count(*) from sync_request').fetchone()==(384,)
        replica.execute('delete from sync_request where first=1')
        replica.commit()
    for cause,operation in [
        ('receipt mismatch',lambda: copy_store(fresh,where/'bad')),
        ('overwrite',lambda: copy_store(snap,restored,True))]:
        try:
            operation()
        except (ValueError, FileExistsError) as err:
            assert cause in str(err) or (cause=='overwrite' and isinstance(err, FileExistsError))
        else:
            raise AssertionError(cause)
    assert not (where/'bad'/'READY.json').exists()
    with (snap/'store.db').open('ab') as stream:
        stream.write(b'corrupt')
    try:
        copy_store(snap,where/'bad-digest',True)
    except ValueError as err:
        assert 'digest' in str(err)
    else:
        raise AssertionError('digest')
    print('PASS: WAL snapshot, new generation, replay, divergent tails, receipt gap, overwrite and digest checks')
