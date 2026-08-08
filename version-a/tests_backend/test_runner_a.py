"""方案 A behaviour: immediate return, strictly serial, FIFO, isolated.

Timing is asserted from timestamps the fake analysis records itself, so
"nothing overlapped" is measured rather than assumed.
"""

from __future__ import annotations

import threading
import time

import pytest

from backend.app import runner, task_store

POLL_S = 0.01
TIMEOUT_S = 10.0
WORK_S = 0.05


@pytest.fixture(autouse=True)
def clean_runner():
    runner.reset()
    yield
    runner.reset()


class Recorder:
    """Fake run_analysis that records when each JD ran."""

    def __init__(self, work_s: float = WORK_S):
        self.work_s = work_s
        self.spans: list[tuple[str, str, float, float]] = []
        self.failures: set[str] = set()
        self.stages: list[tuple[str, str]] = []
        self._lock = threading.Lock()

    def __call__(
        self, task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None
    ):
        started = time.monotonic()
        for stage in ("parsing", "scoring", "advising"):
            if on_stage:
                on_stage(jd_id, stage)
            with self._lock:
                self.stages.append((jd_id, stage))
            time.sleep(self.work_s / 3)

        if jd_id in self.failures:
            if on_stage:
                on_stage(jd_id, "failed")
            with self._lock:
                self.spans.append((task_id, jd_id, started, time.monotonic()))
            raise RuntimeError(f"{jd_id} exploded")

        if on_stage:
            on_stage(jd_id, "done")
        with self._lock:
            self.stages.append((jd_id, "done"))
            self.spans.append((task_id, jd_id, started, time.monotonic()))
        return None

    def spans_for(self, task_id: str):
        return [s for s in self.spans if s[0] == task_id]


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(runner.pipeline_api, "run_analysis", rec)
    return rec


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
    raise AssertionError(f"task {task_id} did not finish within {timeout}s: "
                         f"{task_store.get(task_id)}")


# --------------------------------------------------------------------------
def test_immediate_return(recorder):
    """submit must not wait for any analysis."""
    _make_task("t-fast", ["jd1", "jd2", "jd3"])

    started = time.monotonic()
    runner.submit("t-fast")
    elapsed = time.monotonic() - started

    assert elapsed < 0.1, f"submit blocked for {elapsed:.3f}s"

    _wait_finished("t-fast")
    assert len(recorder.spans_for("t-fast")) == 3


def test_sequential(recorder):
    """3 JDs run one at a time: start times increase and spans never overlap."""
    _make_task("t-serial", ["jd1", "jd2", "jd3"])
    runner.submit("t-serial")
    _wait_finished("t-serial")

    spans = recorder.spans_for("t-serial")
    assert [jd for _t, jd, _s, _e in spans] == ["jd1", "jd2", "jd3"]

    starts = [start for _t, _jd, start, _e in spans]
    assert starts == sorted(starts), "start times must strictly increase"

    for (_t1, jd1, _s1, end1), (_t2, jd2, start2, _e2) in zip(spans, spans[1:]):
        assert start2 >= end1, f"{jd2} started before {jd1} finished"


def test_stage_progression(recorder):
    """A single JD walks parsing -> scoring -> advising -> done."""
    _make_task("t-stages", ["jd1"])
    runner.submit("t-stages")
    _wait_finished("t-stages")

    assert [stage for jd, stage in recorder.stages if jd == "jd1"] == [
        "parsing",
        "scoring",
        "advising",
        "done",
    ]
    assert task_store.get("t-stages")[0]["stage"] == "done"


def test_failure_isolation(recorder):
    """JD2 blows up; JD1 and JD3 still complete."""
    recorder.failures.add("jd2")
    _make_task("t-fail", ["jd1", "jd2", "jd3"])
    runner.submit("t-fail")
    _wait_finished("t-fail")

    rows = {row["jd_id"]: row for row in task_store.get("t-fail")}

    assert rows["jd1"]["stage"] == "done"
    assert rows["jd3"]["stage"] == "done"
    assert rows["jd2"]["stage"] == "failed"
    assert "exploded" in rows["jd2"]["error"]
    assert rows["jd1"]["error"] is None and rows["jd3"]["error"] is None


def test_two_tasks_fifo(recorder):
    """First come, first served: task B waits for the whole of task A."""
    _make_task("t-first", ["jd1", "jd2"])
    _make_task("t-second", ["jd1", "jd2"])

    runner.submit("t-first")
    runner.submit("t-second")

    _wait_finished("t-first")
    _wait_finished("t-second")

    first = recorder.spans_for("t-first")
    second = recorder.spans_for("t-second")

    last_of_first = max(end for _t, _jd, _s, end in first)
    first_of_second = min(start for _t, _jd, start, _e in second)

    assert first_of_second >= last_of_first, (
        "the second task started before the first finished"
    )


def test_never_more_than_one_jd_in_flight(monkeypatch):
    """The core plan A guarantee, measured directly rather than inferred.

    Span comparison can be fooled by clock granularity; this counts how many
    analyses are inside the function at once."""
    live = 0
    peak = 0
    lock = threading.Lock()

    def counting_run(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        try:
            time.sleep(WORK_S)
            if on_stage:
                on_stage(jd_id, "done")
        finally:
            with lock:
                live -= 1

    monkeypatch.setattr(runner.pipeline_api, "run_analysis", counting_run)

    _make_task("t-c1", ["jd1", "jd2", "jd3"])
    _make_task("t-c2", ["jd1", "jd2", "jd3"])
    runner.submit("t-c1")
    runner.submit("t-c2")

    assert runner.wait_idle(timeout=TIMEOUT_S)
    assert peak == 1, f"{peak} analyses overlapped; plan A must run exactly one"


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


# --------------------------------------------------------------------------
# supporting behaviour
# --------------------------------------------------------------------------
def test_worker_is_a_daemon_thread():
    """Process exit must not wait for the queue."""
    runner.submit("t-daemon-probe")  # starts the worker
    worker = next(t for t in threading.enumerate() if t.name == runner.WORKER_NAME)
    assert worker.daemon is True


def test_unknown_task_is_skipped_without_killing_the_worker(recorder):
    runner.submit("t-does-not-exist")

    _make_task("t-after", ["jd1"])
    runner.submit("t-after")
    _wait_finished("t-after")

    assert task_store.get("t-after")[0]["stage"] == "done"


def test_a_crashing_task_does_not_kill_the_worker(recorder, monkeypatch):
    """Even an error outside run_analysis leaves the worker able to serve."""
    original = runner._run_task

    def explode(task_id):
        if task_id == "t-boom":
            raise RuntimeError("worker-level explosion")
        return original(task_id)

    monkeypatch.setattr(runner, "_run_task", explode)

    runner.submit("t-boom")
    _make_task("t-survivor", ["jd1"])
    runner.submit("t-survivor")
    _wait_finished("t-survivor")

    assert task_store.get("t-survivor")[0]["stage"] == "done"


def test_submit_is_idempotent_about_starting_the_worker(recorder):
    _make_task("t-one", ["jd1"])
    _make_task("t-two", ["jd1"])

    runner.submit("t-one")
    runner.submit("t-two")

    _wait_finished("t-one")
    _wait_finished("t-two")

    workers = [t for t in threading.enumerate() if t.name == runner.WORKER_NAME]
    assert len(workers) == 1, "only ever one worker thread"
