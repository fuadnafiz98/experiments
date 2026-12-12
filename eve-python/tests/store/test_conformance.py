"""Store conformance: every backend keeps the same fence rules."""

import asyncio
import json

from eve_python.store.port import Commit, Delivery, NewSession, OutboxSend

NEW = NewSession(agent="a", state={"n": 0}, schema_version=1)


def msg(i: str) -> Delivery:
    return Delivery(i, "message", {"text": i}, turn_policy="queue")


async def start(store, sid="s1", owner="w1"):
    await store.register_worker(owner, build="test", capacity=10)
    return await store.accept(sid, msg("d1"), owner=owner, create=NEW)


async def test_accept_creates_and_claims(store):
    r = await start(store)
    assert r.created and r.acquired and r.fence == 1 and not r.duplicate
    cp = await store.load("s1", 1)
    assert cp is not None and cp.state == {"n": 0} and cp.history == []
    _, rows = await store.pending_inbox("s1")
    assert [i.delivery_id for i in rows] == ["d1"]


async def test_duplicate_delivery_writes_nothing(store):
    await start(store)
    r = await store.accept("s1", msg("d1"), owner="w1", create=NEW)
    assert r.duplicate and not r.acquired
    assert len((await store.pending_inbox("s1"))[1]) == 1


async def test_second_owner_does_not_claim_live_lease(store):
    await start(store)
    await store.register_worker("w2", build="test", capacity=10)
    r = await store.accept("s1", msg("d2"), owner="w2", create=None)
    assert not r.acquired and r.fence == 1
    assert await store.claim("s1", "w2") is None


async def test_commit_writes_lines_history_outbox_and_consumes(store):
    await start(store)
    res = await store.commit(
        Commit(
            "s1",
            1,
            "w1",
            0,
            {"n": 1},
            {},
            lines=["a", "b"],
            history_append=[{"role": "user"}],
            history_len=1,
            consumed=["d1"],
            sends=[OutboxSend("fake", "addr", "k1", "post", {"text": "hi"})],
        )
    )
    assert res is not None and res.first_line == 0 and res.version == 1
    assert await store.read_lines("s1", 0, 10) == [(0, "a"), (1, "b")]
    assert (await store.pending_inbox("s1"))[1] == []
    res2 = await store.commit(
        Commit(
            "s1",
            1,
            "w1",
            1,
            {"n": 2},
            {},
            lines=["c"],
            history_append=[{"role": "assistant"}],
            history_len=2,
        )
    )
    assert res2 is not None and res2.first_line == 2
    cp = await store.load("s1", 1)
    assert cp.state == {"n": 2} and cp.history == [{"role": "user"}, {"role": "assistant"}]
    assert cp.next_line == 3
    rows = await store.claim_outbox("w1", 10)
    assert [r.dedupe_key for r in rows] == ["k1"]


async def test_stale_fence_and_version_write_nothing(store):
    await start(store)
    assert await store.commit(Commit("s1", 1, "w1", 5, {}, {}, lines=["x"])) is None
    assert await store.commit(Commit("s1", 2, "w1", 0, {}, {}, lines=["x"])) is None
    assert (
        await store.commit(
            Commit(
                "s1", 1, "w9", 0, {}, {}, lines=["x"], sends=[OutboxSend("f", "a", "z", "post", {})]
            )
        )
        is None
    )
    assert await store.read_lines("s1", 0, 10) == []
    assert await store.claim_outbox("w1", 10) == []


async def test_expired_lease_is_taken_over_and_old_owner_is_fenced(store):
    await start(store)
    await store.register_worker("w2", build="test", capacity=10)
    await asyncio.sleep(1.2)  # lease_s = 1.0 in tests
    assert "s1" in await store.sweep("w2", 10)
    c = await store.claim("s1", "w2")
    assert c is not None and c.fence == 2
    assert await store.commit(Commit("s1", 1, "w1", 0, {"zombie": True}, {}, lines=["z"])) is None
    assert await store.commit(Commit("s1", 2, "w2", 0, {"ok": True}, {}, lines=["y"])) is not None
    assert await store.read_lines("s1", 0, 10) == [(0, "y")]


async def test_release_and_wake_at(store):
    await start(store)
    import time

    due = int(time.time() * 1000) + 300
    await store.commit(
        Commit(
            "s1",
            1,
            "w1",
            0,
            {},
            {},
            keep_lease=False,
            runnable=False,
            wake_at_ms=due,
            consumed=["d1"],
        )
    )
    assert await store.sweep("w1", 10) == []
    await asyncio.sleep(0.4)
    assert await store.sweep("w1", 10) == ["s1"]
    assert (await store.claim("s1", "w1")).fence == 2


async def test_heartbeat_reports_input_and_cancel(store):
    await start(store)
    [hb] = await store.heartbeat("w1", ["s1"])
    seq = hb.inbox_seq
    await store.accept("s1", Delivery("c1", "cancel", {}), owner="w1", create=None)
    [hb2] = await store.heartbeat("w1", ["s1"])
    assert hb2.inbox_seq == seq + 1 and hb2.cancel_requested
    assert await store.heartbeat("w2", ["s1"]) == []


async def test_new_history_epoch(store):
    await start(store)
    await store.commit(
        Commit("s1", 1, "w1", 0, {}, {}, history_append=[{"m": 1}, {"m": 2}], history_len=2)
    )
    await store.commit(Commit("s1", 1, "w1", 1, {}, {}, history_new_epoch=[{"summary": True}]))
    cp = await store.load("s1", 1)
    assert cp.history == [{"summary": True}] and cp.history_epoch == 1
    await store.commit(Commit("s1", 1, "w1", 2, {}, {}, history_append=[{"m": 3}], history_len=2))
    assert (await store.load("s1", 1)).history == [{"summary": True}, {"m": 3}]


async def test_ended_session_refuses_input(store):
    await start(store)
    await store.commit(
        Commit("s1", 1, "w1", 0, {}, {}, ended=True, keep_lease=False, consumed=["d1"])
    )
    r = await store.accept("s1", msg("d9"), owner="w1", create=None)
    assert not r.accepted


async def test_notifications(store):
    sub = store.hub.subscribe("lines")
    await start(store)
    await store.commit(Commit("s1", 1, "w1", 0, {}, {}, lines=["a"]))
    assert await sub.get(timeout=2) == "s1"
    sub.close()


async def test_outbox_retry_and_settle(store):
    await start(store)
    await store.commit(
        Commit(
            "s1",
            1,
            "w1",
            0,
            {},
            {},
            sends=[
                OutboxSend("f", "a", "k1", "post", {"t": 1}),
                OutboxSend("f", "a", "k2", "post", {"t": 2}),
            ],
        )
    )
    rows = await store.claim_outbox("w1", 10)
    assert len(rows) == 2 and await store.claim_outbox("w1", 10) == []
    await store.settle_outbox(rows[0].id, ok=True, provider_id="p1")
    await store.settle_outbox(rows[1].id, ok=False, error="boom")
    assert await store.claim_outbox("w1", 10) == []  # backoff


async def test_concurrent_commits_one_wins(store):
    await start(store)
    c = lambda n: Commit("s1", 1, "w1", 0, {"n": n}, {}, lines=[json.dumps(n)])  # noqa: E731
    results = await asyncio.gather(store.commit(c(1)), store.commit(c(2)))
    assert sum(r is not None for r in results) == 1
    assert len(await store.read_lines("s1", 0, 10)) == 1


async def test_dead_worker_is_taken_over_before_lease_expiry(store):
    """A worker whose liveness lock is gone loses its sessions at once (no lease wait)."""
    await start(store)
    await store.register_worker("w2", build="test", capacity=10)
    # Simulate kill -9 of w1: its liveness lock disappears, its lease is still valid.
    if hasattr(store, "_liveness"):
        await store._liveness.pop("w1").close()
    else:
        store._workers.discard("w1")
    assert "s1" in await store.sweep("w2", 10)
    c = await store.claim("s1", "w2")
    assert c is not None and c.fence == 2


async def test_release_keeps_runnable_when_input_arrived(store):
    await start(store)
    seq, _ = await store.pending_inbox("s1")
    await store.commit(Commit("s1", 1, "w1", 0, {}, {}, consumed=["d1"]))
    assert await store.release("s1", 1, "w1", seen_inbox_seq=seq) is False
    r = await store.accept("s1", msg("d2"), owner="w1", create=None)
    assert r.acquired and r.fence == 2
    seq2, rows = await store.pending_inbox("s1")
    await store.accept("s1", msg("d3"), owner="w2", create=None)  # arrives while w1 drives
    assert await store.release("s1", 2, "w1", seen_inbox_seq=seq2) is True
    assert "s1" in await store.sweep("w1", 10)
    assert await store.release("s1", 2, "w1", seen_inbox_seq=seq2) is None


async def test_taken_and_consumed_in_one_commit_is_done(store):
    """Admitted and consumed in the same step: consumed wins (both CTEs touch one row)."""
    await start(store)
    await store.commit(Commit("s1", 1, "w1", 0, {}, {}, taken=["d1"], consumed=["d1"]))
    assert (await store.pending_inbox("s1"))[1] == []


async def test_claim_and_sweep_filter_by_agent(store):
    await start(store)
    await store.commit(
        Commit("s1", 1, "w1", 0, {}, {}, keep_lease=False, runnable=True, consumed=["d1"])
    )
    assert await store.sweep("w1", 10, ["other"]) == []
    assert await store.claim("s1", "w1", ["other"]) is None
    assert await store.sweep("w1", 10, ["a"]) == ["s1"]
    assert await store.claim("s1", "w1", ["a"]) is not None


async def test_cancelled_writes_leave_the_store_usable(store):
    """A write cancelled at any await either lands whole or not at all, and
    later writes still work (review F1)."""
    r = await start(store)
    for spins in range(6):
        cp = await store.load("s1", r.fence)
        t = asyncio.create_task(
            store.commit(
                Commit(
                    "s1", r.fence, "w1", cp.version, {"n": spins}, {}, lines=["{}"], runnable=True
                )
            )
        )
        for _ in range(spins):
            await asyncio.sleep(0)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        t = asyncio.create_task(store.append_progress("s1", r.fence, "w1", ["{}"]))
        for _ in range(spins):
            await asyncio.sleep(0)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    acc = await store.accept("s1", msg("d9"), owner=None, create=None)
    assert acc.accepted
    cp = await store.load("s1", r.fence)
    assert (
        await store.commit(
            Commit("s1", r.fence, "w1", cp.version, {}, {}, lines=["{}"], runnable=True)
        )
        is not None
    )
    info = await store.info("s1")
    assert [s for s, _ in await store.read_lines("s1", 0, 1000)] == list(range(info.next_line))


async def test_append_progress_is_fenced_and_positioned(store):
    r = await start(store)
    cp = await store.load("s1", r.fence)
    await store.commit(Commit("s1", r.fence, "w1", cp.version, {}, {}, lines=["a"], runnable=True))
    assert await store.append_progress("s1", r.fence, "w1", ["p1", "p2"]) == 1
    assert await store.append_progress("s1", r.fence + 1, "w1", ["x"]) is None
    assert await store.append_progress("s1", r.fence, "w2", ["x"]) is None
    cp = await store.load("s1", r.fence)
    res = await store.commit(
        Commit("s1", r.fence, "w1", cp.version, {}, {}, lines=["b"], runnable=True)
    )
    assert res is not None and res.first_line == 3
    assert [line for _, line in await store.read_lines("s1", 0, 10)] == ["a", "p1", "p2", "b"]
