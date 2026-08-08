"""parse_store under concurrent access.

Content addressing means every JD of a task resolves the resume to the same
artifact path, so a parallel runner has N writers aimed at one file. Plan A
is serial and never trips this; the store is hardened anyway so the baseline
stays code-equivalent to the parallel plans it is benchmarked against.

The payloads here are deliberately large: a torn write only shows up when the
content is big enough to span more than one buffer flush.
"""

from __future__ import annotations

import json
import threading

import pytest

from pipeline.tools import parse_store
from pipeline.tools.cache import cache_key

KEY = cache_key("a resume worth caching")
KIND = "resume"
TASK = "t-concurrent"

THREADS = 8
ROUNDS = 12


def _payload(marker: str, size: int = 300) -> list[dict]:
    """Big enough that a partial write is observable."""
    return [
        {"id": f"B{i}", "section": "experience", "text": f"{marker} " + "x" * 400}
        for i in range(size)
    ]


def _run(workers: list[threading.Thread]) -> None:
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
    assert not [w for w in workers if w.is_alive()], "a worker hung"


# --------------------------------------------------------------------------
def test_concurrent_writers_never_publish_a_torn_artifact():
    """Every read after the first successful write returns complete JSON."""
    payload = _payload("same")
    errors: list[str] = []
    saw_none_after_write = threading.Event()
    written = threading.Event()
    barrier = threading.Barrier(THREADS)

    def writer():
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, KIND, KEY, payload)
            written.set()

    def reader():
        barrier.wait()
        for _ in range(ROUNDS * 4):
            got = parse_store.load_parsed(TASK, KIND, KEY)
            if got is None:
                if written.is_set():
                    saw_none_after_write.set()
                continue
            if got != payload:
                errors.append(f"partial artifact: {len(got)} entries")

    workers = [threading.Thread(target=writer) for _ in range(THREADS // 2)]
    workers += [threading.Thread(target=reader) for _ in range(THREADS // 2)]
    _run(workers)

    assert not errors, errors[:3]
    assert not saw_none_after_write.is_set(), (
        "a reader saw no artifact after one was already published — "
        "the published file was unreadable JSON"
    )


def test_concurrent_writers_of_different_payloads_leave_one_intact_artifact():
    """Last writer wins, and what lands is exactly one payload, not a blend."""
    payloads = {f"m{i}": _payload(f"m{i}") for i in range(THREADS)}
    barrier = threading.Barrier(THREADS)

    def writer(marker: str):
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, KIND, KEY, payloads[marker])

    _run([threading.Thread(target=writer, args=(m,)) for m in payloads])

    final = parse_store.load_parsed(TASK, KIND, KEY)
    assert final is not None, "the artifact was left unreadable"
    assert final in payloads.values(), "the artifact is a blend of two writers"


def test_no_temporary_files_are_left_behind():
    payload = _payload("cleanup")
    barrier = threading.Barrier(THREADS)

    def writer():
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, KIND, KEY, payload)

    _run([threading.Thread(target=writer) for _ in range(THREADS)])

    leftovers = list(parse_store.parsed_dir(TASK).glob("*.tmp"))
    assert not leftovers, f"scratch files left behind: {leftovers}"


def test_each_writer_uses_its_own_scratch_file():
    """Two threads must never aim at the same tmp path."""
    path = parse_store.parsed_path(TASK, KIND, KEY)
    names: set[str] = set()
    lock = threading.Lock()
    barrier = threading.Barrier(THREADS)

    def collect():
        barrier.wait()
        with lock:
            names.add(parse_store._tmp_path(path).name)  # noqa: SLF001

    _run([threading.Thread(target=collect) for _ in range(THREADS)])
    assert len(names) == THREADS, f"scratch names collided: {names}"


def test_concurrent_writes_to_different_keys_do_not_interfere():
    keys = {i: cache_key(f"resume-{i}") for i in range(THREADS)}
    payloads = {i: _payload(f"k{i}", size=80) for i in range(THREADS)}
    barrier = threading.Barrier(THREADS)

    def writer(index: int):
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, KIND, keys[index], payloads[index])

    _run([threading.Thread(target=writer, args=(i,)) for i in range(THREADS)])

    for index, key in keys.items():
        assert parse_store.load_parsed(TASK, KIND, key) == payloads[index]


def test_a_reader_during_writes_never_raises():
    """load_parsed is allowed to miss; it is not allowed to blow up."""
    payload = _payload("noraise")
    errors: list[BaseException] = []
    stop = threading.Event()

    def writer():
        for _ in range(ROUNDS * 2):
            parse_store.save_parsed(TASK, KIND, KEY, payload)
        stop.set()

    def reader():
        while not stop.is_set():
            try:
                parse_store.load_parsed(TASK, KIND, KEY)
            except BaseException as exc:  # noqa: BLE001 - that is the assertion
                errors.append(exc)
                return

    _run([threading.Thread(target=writer)] + [threading.Thread(target=reader) for _ in range(4)])
    assert not errors, errors[:2]


@pytest.mark.parametrize("kind", ["resume", "jd", "projects"])
def test_all_three_artifact_kinds_are_concurrency_safe(kind):
    payload = _payload(kind, size=120)
    barrier = threading.Barrier(4)

    def writer():
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, kind, KEY, payload)

    _run([threading.Thread(target=writer) for _ in range(4)])
    assert parse_store.load_parsed(TASK, kind, KEY) == payload


def test_stored_json_stays_valid_on_disk():
    """The published bytes parse as JSON, independent of load_parsed."""
    payload = _payload("ondisk")
    barrier = threading.Barrier(THREADS)

    def writer():
        barrier.wait()
        for _ in range(ROUNDS):
            parse_store.save_parsed(TASK, KIND, KEY, payload)

    _run([threading.Thread(target=writer) for _ in range(THREADS)])

    raw = parse_store.parsed_path(TASK, KIND, KEY).read_text(encoding="utf-8")
    assert json.loads(raw) == payload
