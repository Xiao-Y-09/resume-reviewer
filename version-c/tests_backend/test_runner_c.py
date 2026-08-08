"""方案 C behaviour: a durable queue, atomic claiming, crash recovery.

The worker is exercised by calling its consume functions on threads rather
than by spawning processes — the interesting properties (does the row survive
a new connection, can two consumers take the same job, what happens to a job
whose worker vanished) are all observable that way, and the real two-process
drill is recorded in the halt report.

"Cross-process" is simulated honestly where it matters: the reads go through
the same `task_store.get` the API uses, with the in-memory mirror emptied, so
nothing can pass by reading state the worker left in this process's memory.
"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from backend import worker
from backend.app import queue_db, runner, task_store

TIMEOUT_S = 10.0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _make_task(task_id: str, jd_ids: list[str]) -> None:
    """Everything POST /api/tasks does before it calls the runner."""
    task_store.create(task_id, jd_ids)
    task_store.set_inputs(
        task_id,
        task_store.TaskInputs(
            resume_path="/tmp/resume.pdf",
            projects_path=None,
            jd_texts={jd_id: f"text for {jd_id}" for jd_id in jd_ids},
            labels={jd_id: jd_id.upper() for jd_id in jd_ids},
        ),
    )


def _forget_in_process_state() -> None:
    """Drop the API process's mirror without touching the queue.

    What is left is what a *different* process would see."""
    task_store._stages.clear()  # noqa: SLF001 - simulating a separate process
    task_store._inputs.clear()  # noqa: SLF001


def _raw_rows(task_id: str) -> list[sqlite3.Row]:
    """Read the queue through a connection this module opens itself."""
    conn = sqlite3.connect(queue_db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT * FROM jobs WHERE task_id = ? ORDER BY rowid", (task_id,)
        ).fetchall()
    finally:
        conn.close()


class Recorder:
    """A fake run_analysis that reports stages and can be told to fail."""

    def __init__(self, work_s: float = 0.0):
        self.work_s = work_s
        self.calls: list[tuple[str, str]] = []
        self.failures: set[str] = set()
        self.lock = threading.Lock()

    def __call__(self, task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        with self.lock:
            self.calls.append((task_id, jd_id))

        for stage in ("parsing", "scoring", "advising"):
            if on_stage:
                on_stage(jd_id, stage)
            if self.work_s:
                time.sleep(self.work_s / 3)

        if jd_id in self.failures:
            if on_stage:
                on_stage(jd_id, "failed")
            raise RuntimeError(f"{jd_id} exploded")

        if on_stage:
            on_stage(jd_id, "done")
        return None


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(worker.pipeline_api, "run_analysis", rec)
    return rec


# --------------------------------------------------------------------------
# 1. the queue is durable
# --------------------------------------------------------------------------
def test_submit_persists(recorder):
    """A submitted job is on disk, readable by a connection that was not
    open when it was written — "the backend restarted" does not lose it."""
    _make_task("t-persist", ["jd1", "jd2"])
    runner.submit("t-persist")

    rows = _raw_rows("t-persist")
    assert [row["jd_id"] for row in rows] == ["jd1", "jd2"]
    assert [row["status"] for row in rows] == ["queued", "queued"]
    assert [row["stage"] for row in rows] == ["queued", "queued"]
    assert recorder.calls == [], "submit must not run anything"


def test_submit_returns_without_running_anything(recorder):
    """Scheme C's defining property: submit only writes rows."""
    _make_task("t-fast", ["jd1", "jd2", "jd3"])

    started = time.monotonic()
    runner.submit("t-fast")
    elapsed = time.monotonic() - started

    assert elapsed < 0.5, f"submit blocked for {elapsed:.3f}s"
    assert recorder.calls == []
    assert queue_db.pending("t-fast") == 3


def test_inputs_are_stored_before_the_job_is_claimable():
    """A worker polling mid-submit must never draw a job it cannot run."""
    _make_task("t-order", ["jd1"])

    seen: dict[str, object] = {}
    real_enqueue = queue_db.enqueue

    def spy(task_id, jd_ids):
        seen["inputs_at_enqueue"] = queue_db.load_inputs(task_id)
        return real_enqueue(task_id, jd_ids)

    queue_db.enqueue = spy
    try:
        runner.submit("t-order")
    finally:
        queue_db.enqueue = real_enqueue

    assert seen["inputs_at_enqueue"] is not None, "inputs must be saved first"


def test_the_queue_survives_a_new_module_state(recorder):
    """Wipe every in-process dict; the worker still has the whole task."""
    _make_task("t-restart", ["jd1", "jd2"])
    runner.submit("t-restart")

    _forget_in_process_state()

    assert worker.drain(timeout=TIMEOUT_S)
    assert sorted(recorder.calls) == [("t-restart", "jd1"), ("t-restart", "jd2")]
    assert [row["stage"] for row in task_store.get("t-restart")] == ["done", "done"]


# --------------------------------------------------------------------------
# 2. claiming is atomic
# --------------------------------------------------------------------------
def test_claim_atomic():
    """Several consumers claiming at once: every job goes to exactly one."""
    jd_ids = [f"jd{i}" for i in range(1, 13)]
    _make_task("t-atomic", jd_ids)
    runner.submit("t-atomic")

    claimed: list[tuple[str, str]] = []
    lock = threading.Lock()
    start = threading.Barrier(4)

    def consume():
        start.wait(timeout=TIMEOUT_S)
        while True:
            job = queue_db.claim_next()
            if job is None:
                return
            with lock:
                claimed.append(job)

    threads = [threading.Thread(target=consume) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=TIMEOUT_S)
        assert not thread.is_alive()

    assert len(claimed) == len(jd_ids), "a job was claimed twice or lost"
    assert sorted(jd for _t, jd in claimed) == sorted(jd_ids)
    assert queue_db.claim_next() is None


def test_two_workers_never_run_the_same_job(recorder):
    """The same guarantee, one level up: through the worker loop itself."""
    recorder.work_s = 0.03
    jd_ids = [f"jd{i}" for i in range(1, 9)]
    _make_task("t-two-workers", jd_ids)
    runner.submit("t-two-workers")

    threads = [
        threading.Thread(target=worker.drain, kwargs={"timeout": TIMEOUT_S})
        for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=TIMEOUT_S)
        assert not thread.is_alive()

    assert sorted(jd for _t, jd in recorder.calls) == sorted(jd_ids), "a JD ran twice"
    assert queue_db.pending("t-two-workers") == 0


# --------------------------------------------------------------------------
# 3. a killed worker's job comes back
# --------------------------------------------------------------------------
def test_crash_recovery(recorder):
    """A row stranded in `running` is requeued at worker startup and finishes."""
    _make_task("t-crash", ["jd1", "jd2"])
    runner.submit("t-crash")

    # jd1 was claimed and the worker died mid-analysis
    claimed = queue_db.claim_next()
    assert claimed == ("t-crash", "jd1")
    queue_db.set_stage("t-crash", "jd1", "advising")
    assert queue_db.get_job("t-crash", "jd1")["status"] == "running"

    _forget_in_process_state()  # the new worker is a new process

    assert worker.recover_stale() == [("t-crash", "jd1")]

    requeued = queue_db.get_job("t-crash", "jd1")
    assert requeued["status"] == "queued"
    assert requeued["stage"] == "queued", "progress restarts, it is not resumed"

    assert worker.drain(timeout=TIMEOUT_S)
    assert [row["stage"] for row in task_store.get("t-crash")] == ["done", "done"]
    assert ("t-crash", "jd1") in recorder.calls


def test_recovery_leaves_finished_jobs_alone(recorder):
    """Only `running` is suspect; done and failed rows must not be re-run."""
    _make_task("t-keep", ["jd1", "jd2"])
    runner.submit("t-keep")
    recorder.failures.add("jd2")
    assert worker.drain(timeout=TIMEOUT_S)

    before = {row["jd_id"]: dict(row) for row in _raw_rows("t-keep")}
    assert worker.recover_stale() == []
    after = {row["jd_id"]: dict(row) for row in _raw_rows("t-keep")}

    assert [after[jd]["status"] for jd in ("jd1", "jd2")] == ["done", "failed"]
    assert before["jd2"]["error"] == after["jd2"]["error"]


# --------------------------------------------------------------------------
# 4. progress crosses the process boundary
# --------------------------------------------------------------------------
def test_stage_via_db(monkeypatch):
    """What the worker writes is what the API reads — with no shared memory.

    The mirror is emptied before each read and even seeded with a wrong value,
    so a stage that matches can only have come from the database."""
    _make_task("t-stages", ["jd1"])
    runner.submit("t-stages")

    seen: list[str] = []

    def fake_run(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        for stage in ("parsing", "scoring", "advising", "done"):
            on_stage(jd_id, stage)
            # what a *separate* API process would answer right now
            _forget_in_process_state()
            task_store._stages[task_id] = {  # noqa: SLF001 - a deliberately stale mirror
                jd_id: {"jd_id": jd_id, "stage": "queued", "error": None}
            }
            seen.append(task_store.get(task_id)[0]["stage"])
        return None

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", fake_run)

    assert worker.drain(timeout=TIMEOUT_S)
    assert seen == ["parsing", "scoring", "advising", "done"]


def test_progress_is_visible_while_the_job_is_still_running(recorder, monkeypatch):
    """Not just eventually consistent: the API sees a stage mid-analysis."""
    _make_task("t-live", ["jd1"])
    runner.submit("t-live")

    observed: list[str] = []
    reached = threading.Event()
    release = threading.Event()

    def slow_run(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        on_stage(jd_id, "scoring")
        reached.set()
        release.wait(timeout=TIMEOUT_S)
        on_stage(jd_id, "done")

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", slow_run)

    thread = threading.Thread(target=worker.drain, kwargs={"timeout": TIMEOUT_S})
    thread.start()
    try:
        assert reached.wait(timeout=TIMEOUT_S)
        _forget_in_process_state()
        observed.append(task_store.get("t-live")[0]["stage"])
        assert not task_store.is_finished("t-live")
    finally:
        release.set()
        thread.join(timeout=TIMEOUT_S)

    assert observed == ["scoring"]
    assert task_store.is_finished("t-live")


def test_is_finished_waits_for_the_error_to_land(recorder):
    """`done`/`failed` as a *stage* arrives before the job is closed out;
    is_finished follows the queue status so it cannot read a half-written row."""
    recorder.failures.add("jd1")
    _make_task("t-window", ["jd1"])
    runner.submit("t-window")

    assert worker.drain(timeout=TIMEOUT_S)
    assert task_store.is_finished("t-window")

    (row,) = task_store.get("t-window")
    assert row["stage"] == "failed"
    assert "exploded" in row["error"]


# --------------------------------------------------------------------------
# 5. one JD's failure is one JD's problem
# --------------------------------------------------------------------------
def test_failure_isolation(recorder):
    recorder.failures.add("jd2")
    _make_task("t-fail", ["jd1", "jd2", "jd3"])
    runner.submit("t-fail")

    assert worker.drain(timeout=TIMEOUT_S)

    rows = {row["jd_id"]: row for row in task_store.get("t-fail")}
    assert rows["jd1"]["stage"] == "done"
    assert rows["jd3"]["stage"] == "done"
    assert rows["jd2"]["stage"] == "failed"
    assert "exploded" in rows["jd2"]["error"]
    assert rows["jd1"]["error"] is None and rows["jd3"]["error"] is None

    assert queue_db.get_job("t-fail", "jd2")["status"] == "failed"


def test_a_job_with_no_inputs_fails_instead_of_looping(recorder):
    """A queue row can outlive its data directory; it must not be immortal."""
    queue_db.enqueue("t-orphan", ["jd1"])

    assert worker.drain(timeout=TIMEOUT_S)

    row = queue_db.get_job("t-orphan", "jd1")
    assert row["status"] == "failed"
    assert "no stored inputs" in row["error"]
    assert recorder.calls == []


def test_worker_loop_survives_a_broken_job(monkeypatch, recorder):
    """An error outside run_analysis must not end the loop."""
    _make_task("t-boom", ["jd1"])
    _make_task("t-after", ["jd1"])
    runner.submit("t-boom")

    real_run_job = worker.run_job

    def explode(task_id, jd_id):
        if task_id == "t-boom":
            raise RuntimeError("worker-level explosion")
        return real_run_job(task_id, jd_id)

    monkeypatch.setattr(worker, "run_job", explode)

    stop = threading.Event()
    thread = threading.Thread(
        target=worker.run_forever, kwargs={"poll_s": 0.01, "stop": stop}
    )
    thread.start()
    try:
        time.sleep(0.05)
        runner.submit("t-after")
        deadline = time.monotonic() + TIMEOUT_S
        while time.monotonic() < deadline and not task_store.is_finished("t-after"):
            time.sleep(0.01)
    finally:
        stop.set()
        thread.join(timeout=TIMEOUT_S)
        assert not thread.is_alive()

    assert task_store.get("t-after")[0]["stage"] == "done"


# --------------------------------------------------------------------------
# supporting behaviour
# --------------------------------------------------------------------------
def test_queue_is_in_wal_mode():
    """WAL is what lets the API read progress while the worker is writing."""
    queue_db.enqueue("t-wal", ["jd1"])

    conn = sqlite3.connect(queue_db.DB_PATH)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        conn.close()


def test_resubmitting_does_not_duplicate_or_resurrect(recorder):
    _make_task("t-twice", ["jd1"])
    runner.submit("t-twice")
    assert worker.drain(timeout=TIMEOUT_S)

    runner.submit("t-twice")

    assert len(_raw_rows("t-twice")) == 1
    assert queue_db.get_job("t-twice", "jd1")["status"] == "done"
    assert len(recorder.calls) == 1


def test_submitting_an_unknown_task_queues_nothing(recorder):
    runner.submit("t-never-created")

    assert _raw_rows("t-never-created") == []
    assert queue_db.pending() == 0


def test_fifo_across_tasks(recorder):
    """Oldest job first, so an early task is not starved by a later one."""
    _make_task("t-first", ["jd1", "jd2"])
    runner.submit("t-first")
    _make_task("t-second", ["jd1"])
    runner.submit("t-second")

    order = []
    while (job := queue_db.claim_next()) is not None:
        order.append(job)

    assert order == [("t-first", "jd1"), ("t-first", "jd2"), ("t-second", "jd1")]
