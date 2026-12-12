import os
import uuid

import pytest

from eve_python.store.postgres import PostgresStore
from eve_python.store.sqlite import SQLiteStore

PG_DSN = os.environ.get("EVE_TEST_PG", "postgresql://postgres:pg@localhost:5432/postgres")


async def _pg_available() -> bool:
    import asyncpg

    try:
        conn = await asyncpg.connect(PG_DSN, timeout=2)
    except Exception:
        return False
    await conn.close()
    return True


@pytest.fixture(params=["sqlite", "postgres"])
async def store(request, tmp_path):
    if request.param == "sqlite":
        s = SQLiteStore(str(tmp_path / "eve.db"), lease_s=1.0)
    else:
        if not await _pg_available():
            pytest.skip("Postgres not available (set EVE_TEST_PG)")
        s = PostgresStore(PG_DSN, schema=f"t_{uuid.uuid4().hex[:12]}", lease_s=1.0, pool_size=10)
        await s.migrate()
    if request.param == "sqlite":
        await s.open()
        await s.migrate()
    else:
        await s.open()
    try:
        yield s
    finally:
        await s.close()
        if isinstance(s, PostgresStore):
            await s.drop_schema()
