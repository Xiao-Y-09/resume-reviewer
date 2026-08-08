"""The "parse once per task" guarantee, tested under real concurrency.

Plan A's runner was serial, so this property held by accident of timing:
the second JD could not start until the first had written the cache. Plan B
starts PARALLEL_N JDs at once, so the property now has to be enforced, and
these tests are what say so. Before the fix both of them failed — the resume
was parsed twice, and the two writers collided on a shared temp filename hard
enough to fail a JD outright on Windows.
"""

from __future__ import annotations

import threading
import time

from pipeline.tools import parse_store

WORKERS = 4
TIMEOUT_S = 10.0


def _run_together(fn, count: int = WORKERS) -> list:
    """Run `fn(i)` on `count` threads that start as simultaneously as possible."""
    start = threading.Barrier(count)
    results: list = [None] * count
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        start.wait(timeout=TIMEOUT_S)
        try:
            results[index] = fn(index)
        except BaseException as exc:  # noqa: BLE001 - re-raised after the join
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=TIMEOUT_S)

    assert not any(t.is_alive() for t in threads), "a worker deadlocked"
    if errors:
        raise errors[0]
    return results


def test_compute_runs_once_when_every_caller_misses_together():
    """The whole point: N JDs of one task, one parse."""
    calls: list[int] = []
    calls_lock = threading.Lock()

    def compute():
        with calls_lock:
            calls.append(1)
        time.sleep(0.05)  # a real parse is a model call; widen the race window
        return [{"id": "B1", "text": "only computed once"}]

    results = _run_together(
        lambda _i: parse_store.get_or_create("task-race", "resume", "key-abc", compute)
    )

    assert len(calls) == 1, f"computed {len(calls)} times; the cache is not atomic"
    assert all(r == [{"id": "B1", "text": "only computed once"}] for r in results)
    assert parse_store.load_parsed("task-race", "resume", "key-abc") is not None


def test_concurrent_writers_do_not_collide_on_a_temp_file():
    """Direct save_parsed race: no writer may fail, and the result must be valid.

    This is the failure that lost a JD — two writers sharing one temp path,
    the second os.replace hitting the first's open handle.
    """
    payload = [{"id": "B1", "text": "x" * 4000}]  # big enough to span the write

    _run_together(
        lambda i: parse_store.save_parsed("task-write", "resume", "key-same", payload),
        count=8,
    )

    assert parse_store.load_parsed("task-write", "resume", "key-same") == payload
    leftovers = list(parse_store.parsed_dir("task-write").glob("*.tmp"))
    assert not leftovers, f"temp files left behind: {leftovers}"


def test_different_artifacts_do_not_block_each_other():
    """The lock is per artifact, not global: unrelated work stays parallel."""
    live = 0
    peak = 0
    lock = threading.Lock()

    def compute():
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        time.sleep(0.05)
        with lock:
            live -= 1
        return [{"id": "B1"}]

    _run_together(
        lambda i: parse_store.get_or_create(f"task-{i}", "resume", f"key-{i}", compute)
    )

    assert peak == WORKERS, (
        f"peak was {peak}; separate artifacts must not serialise on one lock"
    )


def test_a_failing_compute_stores_nothing_and_lets_the_next_caller_retry():
    attempts: list[int] = []

    def failing():
        attempts.append(1)
        raise RuntimeError("model said no")

    for _ in range(2):
        try:
            parse_store.get_or_create("task-fail", "resume", "key-f", failing)
        except RuntimeError:
            pass

    assert len(attempts) == 2, "a failure must not be cached as a result"
    assert parse_store.load_parsed("task-fail", "resume", "key-f") is None


def test_a_hit_never_calls_compute():
    parse_store.save_parsed("task-hit", "resume", "key-h", [{"id": "B1"}])

    def forbidden():
        raise AssertionError("compute must not run on a cache hit")

    assert parse_store.get_or_create(
        "task-hit", "resume", "key-h", forbidden
    ) == [{"id": "B1"}]
