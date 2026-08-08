"""方案 B behaviour: immediate return, capped parallelism, no lost progress.

The parallelism assertions are measured, not inferred. `ConcurrencyProbe`
counts how many analyses are inside `run_analysis` at the same instant, and a
barrier forces the count up to the cap instead of hoping the scheduler
interleaves two sleeps — so `peak == PARALLEL_N` fails loudly if the pool were
ever serialised, and cannot pass by luck if it were unbounded.
"""

from __future__ import annotations

import itertools
import threading
import time

import pytest

from backend.app import runner, storage, task_store
from backend.app.constants import PARALLEL_N
from backend.app.routes.reports import get_overview
from pipeline.models import Coverage, HardCheckItem, ItemScore, Report
from pipeline.tools.report_store import save_report

POLL_S = 0.005
TIMEOUT_S = 10.0
WORK_S = 0.05


@pytest.fixture(autouse=True)
def settle_runner():
    """Never let one test's workers run into the next test's stubs."""
    yield
    assert runner.wait_idle(timeout=TIMEOUT_S), "workers still running at teardown"


def _make_task(task_id: str, jd_ids: list[str]) -> None:
    task_store.create(task_id, jd_ids)
    task_store.set_inputs(
        task_id,
        task_store.TaskInputs(
            resume_path="/tmp/resume.pdf",
            projects_path=None,
            jd_texts={jd_id: f"text for {jd_id}" for jd_id in jd_ids},
        ),
    )


def _wait_finished(task_id: str, timeout: float = TIMEOUT_S) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if task_store.is_finished(task_id):
            return
        time.sleep(POLL_S)
    raise AssertionError(
        f"task {task_id} did not finish within {timeout}s: {task_store.get(task_id)}"
    )


def _report(jd_id: str, total: float) -> Report:
    return Report(
        jd_id=jd_id,
        total_score=total,
        hard_checklist=[HardCheckItem(req_id="R1", skill="Python", met=True, evidence="x")],
        item_scores=[ItemScore(req_id="R1", combined=0.9, verdict="good")],
        coverage=Coverage(),
        review_passed=True,
    )


class Recorder:
    """Fake run_analysis recording when each JD ran, with per-JD durations."""

    def __init__(self, work_s: float = WORK_S):
        self.work_s = work_s
        self.durations: dict[str, float] = {}
        self.failures: set[str] = set()
        self.write_reports = False
        self.scores: dict[str, float] = {}
        self.spans: list[tuple[str, str, float, float]] = []
        self.completed: list[str] = []
        self._lock = threading.Lock()

    def __call__(
        self, task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None
    ):
        started = time.monotonic()
        for stage in ("parsing", "scoring", "advising"):
            if on_stage:
                on_stage(jd_id, stage)
        time.sleep(self.durations.get(jd_id, self.work_s))

        if jd_id in self.failures:
            if on_stage:
                on_stage(jd_id, "failed")
            with self._lock:
                self.spans.append((task_id, jd_id, started, time.monotonic()))
            raise RuntimeError(f"{jd_id} exploded")

        if self.write_reports:
            save_report(task_id, jd_id, _report(jd_id, self.scores.get(jd_id, 50.0)).model_dump())
        if on_stage:
            on_stage(jd_id, "done")
        with self._lock:
            self.spans.append((task_id, jd_id, started, time.monotonic()))
            self.completed.append(jd_id)
        return None

    def spans_for(self, task_id: str):
        return [span for span in self.spans if span[0] == task_id]


class ConcurrencyProbe:
    """Fake run_analysis that measures true simultaneity.

    The barrier makes the measurement deterministic: the first `parties`
    arrivals all block until the last of them shows up, so the observed peak is
    forced to the cap rather than depending on how two sleeps interleaved. If
    the pool were serial the barrier simply times out and `peak` stays at 1,
    which is the assertion failure we want rather than a hang.
    """

    def __init__(self, parties: int, hold_s: float = 0.02, wait_s: float = 5.0):
        self.hold_s = hold_s
        self.wait_s = wait_s
        self.peak = 0
        self.live = 0
        self.broken = False
        self._barrier = threading.Barrier(parties)
        self._lock = threading.Lock()

    def __call__(
        self, task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None
    ):
        with self._lock:
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            try:
                self._barrier.wait(timeout=self.wait_s)
            except threading.BrokenBarrierError:
                with self._lock:
                    self.broken = True
            time.sleep(self.hold_s)  # hold the slot so an over-wide pool shows up
            if on_stage:
                on_stage(jd_id, "done")
        finally:
            with self._lock:
                self.live -= 1


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(runner.pipeline_api, "run_analysis", rec)
    return rec


# --------------------------------------------------------------------------
# the four plan B acceptance behaviours
# --------------------------------------------------------------------------
def test_immediate_return(recorder):
    """submit hands work to the pool; it must not wait for any analysis."""
    _make_task("t-fast", ["jd1", "jd2", "jd3"])

    started = time.monotonic()
    runner.submit("t-fast")
    elapsed = time.monotonic() - started

    assert elapsed < 0.1, f"submit blocked for {elapsed:.3f}s"
    # and it really did accept the work rather than returning fast by dropping it
    _wait_finished("t-fast")
    assert len(recorder.spans_for("t-fast")) == 3


def test_parallel_cap(monkeypatch):
    """4 JDs on a pool of PARALLEL_N: genuinely parallel, and genuinely capped."""
    probe = ConcurrencyProbe(parties=PARALLEL_N)
    monkeypatch.setattr(runner.pipeline_api, "run_analysis", probe)

    _make_task("t-cap", ["jd1", "jd2", "jd3", "jd4"])
    runner.submit("t-cap")
    _wait_finished("t-cap")

    assert not probe.broken, (
        f"fewer than {PARALLEL_N} analyses ever overlapped; the pool is serialised"
    )
    assert probe.peak > 1, "nothing ran in parallel"
    assert probe.peak == PARALLEL_N == runner.MAX_PARALLEL, (
        f"peak concurrency was {probe.peak}, expected exactly {PARALLEL_N}"
    )


def test_no_race_on_store(monkeypatch):
    """4 JDs writing progress concurrently: every write lands, none is lost."""
    writes = ["parsing", "scoring", "advising"] * 3 + ["done"]
    seen: list[tuple[str, str]] = []
    seen_lock = threading.Lock()
    real_set_stage = task_store.set_stage

    def recording_set_stage(task_id, jd_id, stage, error=None):
        with seen_lock:
            seen.append((jd_id, stage))
        return real_set_stage(task_id, jd_id, stage, error)

    monkeypatch.setattr(task_store, "set_stage", recording_set_stage)

    def chatty(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        for stage in writes:
            on_stage(jd_id, stage)
            time.sleep(0.002)  # give the other worker room to interleave

    monkeypatch.setattr(runner.pipeline_api, "run_analysis", chatty)

    jd_ids = ["jd1", "jd2", "jd3", "jd4"]
    _make_task("t-race", jd_ids)
    runner.submit("t-race")
    _wait_finished("t-race")

    # every write the pipeline asked for reached the store, in per-JD order
    assert len(seen) == len(jd_ids) * len(writes), "a set_stage call went missing"
    for jd_id in jd_ids:
        assert [stage for jd, stage in seen if jd == jd_id] == writes

    # the writes really were interleaved, so the lock was under contention
    blocks = [jd for jd, _ in itertools.groupby(jd for jd, _stage in seen)]
    assert len(blocks) > len(jd_ids), (
        "no interleaving observed; this did not exercise concurrent writes"
    )

    rows = {row["jd_id"]: row for row in task_store.get("t-race")}
    assert sorted(rows) == jd_ids
    assert all(row["stage"] == "done" for row in rows.values())
    assert all(row["error"] is None for row in rows.values())


def test_failure_isolation(recorder):
    """jd2 blows up; its siblings still reach done with no error attached."""
    recorder.failures.add("jd2")
    _make_task("t-fail", ["jd1", "jd2", "jd3", "jd4"])

    runner.submit("t-fail")
    _wait_finished("t-fail")

    rows = {row["jd_id"]: row for row in task_store.get("t-fail")}
    assert rows["jd2"]["stage"] == "failed"
    assert "exploded" in rows["jd2"]["error"]
    for jd_id in ("jd1", "jd3", "jd4"):
        assert rows[jd_id]["stage"] == "done"
        assert rows[jd_id]["error"] is None


def test_completion_unordered(recorder):
    """Reports must be complete and correctly ranked when JDs finish out of order.

    jd1 is made much slower than the rest, so it is submitted first and
    finishes last — and it also has the top score, so the overview ordering
    proves the ranking comes from the scores, not from arrival order.
    """
    recorder.write_reports = True
    recorder.durations.update({"jd1": 0.30, "jd2": 0.01, "jd3": 0.01, "jd4": 0.01})
    recorder.scores.update({"jd1": 95.0, "jd2": 60.0, "jd3": 70.0, "jd4": 80.0})

    submitted = ["jd1", "jd2", "jd3", "jd4"]
    _make_task("t-order", submitted)
    runner.submit("t-order")
    _wait_finished("t-order")

    assert recorder.completed != submitted, "completion order matched submission order"
    assert recorder.completed[-1] == "jd1", "the slowest JD should finish last"
    assert sorted(recorder.completed) == submitted, "a JD went missing"

    # every report is on disk despite the out-of-order finish
    assert len(storage.list_reports("t-order")) == 4
    for jd_id in submitted:
        assert storage.load_report("t-order", jd_id) is not None

    # and the overview ranks by score, not by who finished first
    assert [row["jd_id"] for row in get_overview("t-order")] == ["jd1", "jd4", "jd3", "jd2"]


# --------------------------------------------------------------------------
# supporting behaviour
# --------------------------------------------------------------------------
def test_the_pool_is_shared_across_tasks(monkeypatch):
    """The cap is global, not per task: two tasks cannot get PARALLEL_N each."""
    probe = ConcurrencyProbe(parties=PARALLEL_N)
    monkeypatch.setattr(runner.pipeline_api, "run_analysis", probe)

    _make_task("t-sh1", ["jd1", "jd2"])
    _make_task("t-sh2", ["jd1", "jd2"])
    runner.submit("t-sh1")
    runner.submit("t-sh2")
    _wait_finished("t-sh1")
    _wait_finished("t-sh2")

    assert probe.peak == PARALLEL_N, (
        f"{probe.peak} analyses overlapped across two tasks; the cap must be global"
    )


def test_workers_run_off_the_calling_thread(recorder):
    """Analysis must not execute on the request thread."""
    caller = threading.current_thread().name
    threads: list[str] = []

    def note_thread(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        threads.append(threading.current_thread().name)
        on_stage(jd_id, "done")

    runner.pipeline_api.run_analysis = note_thread  # restored by the recorder fixture
    _make_task("t-thread", ["jd1", "jd2"])
    runner.submit("t-thread")
    _wait_finished("t-thread")

    assert threads and all(name != caller for name in threads)
    assert all(name.startswith(runner.WORKER_PREFIX) for name in threads), threads


def test_unknown_task_is_skipped_without_queueing_anything(recorder):
    """A task with no inputs is dropped, and the pool stays usable."""
    runner.submit("t-does-not-exist")
    assert runner.wait_idle(timeout=TIMEOUT_S)
    assert runner.inflight() == 0

    _make_task("t-after", ["jd1"])
    runner.submit("t-after")
    _wait_finished("t-after")
    assert task_store.get("t-after")[0]["stage"] == "done"


def test_wait_idle_returns_only_after_the_error_is_recorded(recorder):
    """A failed JD is marked failed by the pipeline before the runner attaches
    the message; wait_idle must not return inside that window."""
    recorder.failures.add("jd1")
    _make_task("t-idle", ["jd1"])

    runner.submit("t-idle")
    assert runner.wait_idle(timeout=TIMEOUT_S)

    (row,) = task_store.get("t-idle")
    assert row["stage"] == "failed"
    assert row["error"] and "exploded" in row["error"]


def test_inflight_is_claimed_before_submit_returns(monkeypatch):
    """The whole batch is accounted for up front, so a fast first JD cannot
    make the runner look idle while its siblings are still being handed out."""
    release = threading.Event()

    def blocked(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        release.wait(timeout=TIMEOUT_S)
        on_stage(jd_id, "done")

    monkeypatch.setattr(runner.pipeline_api, "run_analysis", blocked)

    _make_task("t-count", ["jd1", "jd2", "jd3"])
    runner.submit("t-count")

    assert runner.inflight() == 3
    assert not runner.wait_idle(timeout=0.05), "reported idle with work outstanding"

    release.set()
    assert runner.wait_idle(timeout=TIMEOUT_S)
    assert runner.inflight() == 0


def test_reset_drops_the_backlog_and_keeps_the_pool_usable(monkeypatch):
    """reset cancels what has not started; the pool still serves afterwards."""
    release = threading.Event()
    ran: list[str] = []
    ran_lock = threading.Lock()

    def blocked(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        with ran_lock:
            ran.append(jd_id)
        release.wait(timeout=TIMEOUT_S)
        on_stage(jd_id, "done")

    monkeypatch.setattr(runner.pipeline_api, "run_analysis", blocked)

    # more JDs than slots, so the tail is still queued when reset lands
    _make_task("t-reset", [f"jd{i}" for i in range(1, PARALLEL_N + 4)])
    runner.submit("t-reset")
    runner.reset()
    release.set()

    assert runner.wait_idle(timeout=TIMEOUT_S)
    assert runner.inflight() == 0, "cancelled JDs were never accounted for"
    with ran_lock:
        assert len(ran) <= PARALLEL_N, "reset did not drop the queued backlog"

    monkeypatch.setattr(runner.pipeline_api, "run_analysis", Recorder())
    _make_task("t-reset-after", ["jd1"])
    runner.submit("t-reset-after")
    _wait_finished("t-reset-after")
    assert task_store.get("t-reset-after")[0]["stage"] == "done"


def test_parallel_n_is_the_documented_value():
    """Appendix 2 pins PARALLEL_N at 2; the runner must read it, not hardcode."""
    assert PARALLEL_N == 2
    assert runner.MAX_PARALLEL == PARALLEL_N
    assert runner._executor._max_workers == PARALLEL_N
