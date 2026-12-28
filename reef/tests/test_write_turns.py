import random
import threading
import time
from collections import deque

import pytest

import reef.store as store_module
from reef.store import Store, WriteBusy, WriteQueue

WAIT = 30


class Clock:
    """The time of the queue, which only the test moves."""

    def __init__(self):
        self.now = 100.0

    def monotonic(self):
        return self.now


class Writers:
    """Threads that wait in a queue, let in one at a time by the test."""

    def __init__(self, queue):
        self.queue, self.order, self.threads = queue, [], []
        self.entered = threading.Semaphore(0)
        self.leave = threading.Semaphore(0)

    def waiting(self):
        with self.queue._lock:
            return len(self.queue._waiting)

    def arrive(self, name, label):
        """Start a writer and return when it has the turn or waits for it."""

        def write():
            with self.queue.turn(name):
                self.order.append((name, label))
                self.entered.release()
                assert self.leave.acquire(timeout=WAIT)

        before, idle = self.waiting(), self.queue.writer is None
        self.threads.append(threading.Thread(target=write))
        self.threads[-1].start()
        if idle:
            assert self.entered.acquire(timeout=WAIT)
            return
        while self.waiting() == before:
            time.sleep(0.0005)

    def finish(self):
        """End the present turn; return when the next one has begun, if anybody waits."""
        more = self.waiting()
        self.leave.release()
        if more:
            assert self.entered.acquire(timeout=WAIT)
            return
        while self.queue.writer is not None:
            time.sleep(0.0005)

    def drain(self):
        while self.queue.writer is not None:
            self.finish()
        for thread in self.threads:
            thread.join(WAIT)
        return self.order


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store_module.time, "monotonic", clock.monotonic)
    return clock


def test_another_namespace_waits_for_one_turn_of_a_loud_one(clock):
    writers = Writers(WriteQueue(WAIT))
    for number in range(16):
        writers.arrive("loud", number)
    writers.arrive("small", 0)
    clock.now += 2
    order = writers.drain()
    assert order[:3] == [("loud", 0), ("small", 0), ("loud", 1)]
    assert [number for name, number in order if name == "loud"] == list(range(16))


def test_namespaces_that_all_wait_take_turns(clock):
    writers = Writers(WriteQueue(WAIT))
    for name in "aaabbc":
        writers.arrive(name, len(writers.threads))
    assert [name for name, _ in writers.drain()] == ["a", "b", "c", "a", "b", "a"]


def test_a_stream_of_new_namespaces_does_not_keep_an_old_one_waiting(clock):
    writers = Writers(WriteQueue(WAIT))
    writers.arrive("old", 0)
    writers.arrive("old", 1)
    for number in range(10):
        writers.arrive(f"new{number}", 0)
        writers.finish()
    assert writers.order.index(("old", 1)) <= 2
    writers.drain()


@pytest.mark.parametrize("seed", range(5))
def test_random_arrivals_follow_the_rule(clock, seed):
    """Compare with the rule stated by times: the namespace that waits longest since its last turn."""
    rng = random.Random(seed)
    writers, since, queues, expected = Writers(WriteQueue(WAIT)), {}, {}, []
    present = None
    for step in range(120):
        clock.now += 1
        if rng.random() < 0.55:
            name = rng.choice(("a", "a", "a", "b", "c", ""))
            writers.arrive(name, step)
            if present is None:
                present = name
                expected.append((name, step))
                continue
            if name not in queues:
                since[name], queues[name] = clock.now, deque()
            queues[name].append(step)
        elif present is not None:
            if present in queues:
                since[present] = clock.now
            writers.finish()
            present = min(queues, key=since.get, default=None)
            if present is not None:
                expected.append((present, queues[present].popleft()))
                if not queues[present]:
                    del queues[present]
        assert writers.order == expected
    writers.drain()


def test_a_writer_that_gives_up_leaves_its_namespace_in_order():
    queue = WriteQueue(0.05)
    with queue.turn("a"):
        with pytest.raises(WriteBusy):
            with queue.turn("b"):
                pass
        assert queue._waiting == []
    with queue.turn("b"):
        pass
    assert queue.writer is None


def test_a_small_write_goes_before_the_waiting_batches_of_another_namespace(tmp_path):
    store, order = Store(tmp_path / "x.db"), []

    def send(name, first):
        store.submit(name, {"upsert_rows": [{"id": first + i} for i in range(20)]})
        order.append(name)

    threads = []
    with store.transaction(write=True, name="loud"):
        for number, name in enumerate([*["loud"] * 6, "small"]):
            threads.append(threading.Thread(target=send, args=(name, 100 * number)))
            threads[-1].start()
            while len(store.write_queue._waiting) <= number:
                time.sleep(0.001)
    for thread in threads:
        thread.join(WAIT)
    assert order.index("small") <= 1
