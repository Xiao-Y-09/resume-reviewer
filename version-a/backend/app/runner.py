"""Runner — 方案 A: a single background worker draining a FIFO queue.

`submit` hands the task to a queue and returns immediately, so POST /api/tasks
answers at once and the browser can start polling. One daemon thread then
works through the queue, running one JD at a time.

Serial on purpose. The local model server is the bottleneck and a single
consumer keeps it uncontended, makes progress advance in a predictable order,
and makes a failure trivially attributable to one JD.

The thread is a daemon: process exit does not wait for the queue. Progress is
lost on restart, reports are not — they are on disk the moment each JD
finishes. That is the accepted trade for having no database.

This file is the only difference between plan A, B and C; `submit(task_id)`
is the frozen boundary.
"""

from __future__ import annotations

import logging
import queue
import threading
from functools import partial

from backend.app import task_store
from pipeline import api as pipeline_api

logger = logging.getLogger(__name__)

WORKER_NAME = "resumeinsight-runner"

_queue: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()

# Idle tracking: a task counts as in flight from the moment it is submitted
# until the worker has finished writing its last stage. `_idle` is what lets a
# caller wait for "the runner has nothing left to do" without racing the
# worker mid-write.
_state_lock = threading.Lock()
_inflight = 0
_idle = threading.Event()
_idle.set()


def _enter() -> None:
    global _inflight
    with _state_lock:
        _inflight += 1
        _idle.clear()


def _leave() -> None:
    global _inflight
    with _state_lock:
        _inflight = max(0, _inflight - 1)
        if _inflight == 0:
            _idle.set()


def _on_stage(task_id: str, jd_id: str, stage: str) -> None:
    task_store.set_stage(task_id, jd_id, stage)


def _run_task(task_id: str) -> None:
    """Every JD of one task, strictly one after another."""
    try:
        inputs = task_store.get_inputs(task_id)
    except task_store.UnknownTask:
        logger.warning("runner: task %s has no inputs; skipping", task_id)
        return

    for jd_id, jd_text in inputs.jd_texts.items():
        try:
            pipeline_api.run_analysis(
                task_id=task_id,
                jd_id=jd_id,
                resume_path=inputs.resume_path,
                jd_raw=jd_text,
                projects_path=inputs.projects_path,
                on_stage=partial(_on_stage, task_id),
            )
        except Exception as exc:  # noqa: BLE001 - one JD must not sink the rest
            logger.exception("runner: %s/%s failed", task_id, jd_id)
            task_store.set_stage(task_id, jd_id, task_store.FAILED, error=str(exc))


def _worker_loop() -> None:
    while True:
        task_id = _queue.get()
        try:
            _run_task(task_id)
        except Exception:  # noqa: BLE001 - the worker must outlive any one task
            logger.exception("runner: task %s crashed", task_id)
        finally:
            _queue.task_done()
            _leave()


def _ensure_worker() -> None:
    """Start the worker on first use, and restart it if it ever died."""
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_worker_loop, name=WORKER_NAME, daemon=True)
            _worker.start()


def submit(task_id: str) -> None:
    """Queue a task and return. Never blocks on analysis."""
    _ensure_worker()
    _enter()  # before the put, so wait_idle can never see a false idle
    _queue.put(task_id)


def wait_idle(timeout: float | None = None) -> bool:
    """Block until nothing is queued or running. True if it went idle.

    Waits for the worker to finish writing, not merely for the last stage to
    look terminal — a failed JD is marked "failed" by the pipeline before the
    runner attaches the error message."""
    return _idle.wait(timeout)


def pending() -> int:
    """Tasks waiting in the queue (excludes the one being worked on)."""
    return _queue.qsize()


def reset() -> None:
    """Drain the queue. Test helper; the worker thread is left running."""
    while True:
        try:
            _queue.get_nowait()
        except queue.Empty:
            break
        else:
            _queue.task_done()
            _leave()


__all__ = ["WORKER_NAME", "pending", "reset", "submit", "wait_idle"]
