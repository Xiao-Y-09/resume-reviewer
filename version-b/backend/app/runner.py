"""Runner — 方案 B: a shared thread pool, one job per JD.

`submit` fans every JD of a task out to a module-level pool and returns
immediately, so POST /api/tasks answers at once and the browser sees several
JDs light up side by side instead of one crawling down the list.

The pool is capped at PARALLEL_N and shared across tasks. JDs are genuinely
independent — nothing one produces is read by another — so the only reason to
bound them at all is what sits behind pipeline.api: one local GPU serving
qwen2.5:14b queues requests anyway, and past a couple of concurrent runs that
queueing shows up as latency on every JD rather than throughput on any. So the
parallelism here is a declaration of intent that the work is independent, with
a deliberately low ceiling.

Workers share no mutable state. Everything a JD needs arrives as an argument,
one set per job, and the only thing a worker writes is progress — which goes
through task_store, whose lock makes this its first real concurrent consumer.

Reports are the durable artifact and each is on disk the moment its JD
finishes, so a JD that completes is never lost even if the process dies with
others still running. Progress is in memory and is lost on restart. That is
the accepted trade for having no database.

Shutdown: the stdlib joins pool threads at interpreter exit, so a process
teardown waits for JDs already running (it does not wait for the backlog —
see `reset`). Unlike plan A's daemon worker, Ctrl+C is therefore as slow as
the slowest in-flight analysis.

This file is the only difference between plan A, B and C; `submit(task_id)`
is the frozen boundary.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

from backend.app import task_store
from backend.app.constants import PARALLEL_N
from pipeline import api as pipeline_api

logger = logging.getLogger(__name__)

WORKER_PREFIX = "resumeinsight-runner"
MAX_PARALLEL = PARALLEL_N

_executor = ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix=WORKER_PREFIX)

# Idle tracking. This is bookkeeping, not analysis state: it lets a caller wait
# for "the runner has nothing left to do" without racing a worker mid-write.
# `_inflight` counts JDs accepted but not yet finished; `_pending` holds their
# futures so a backlog can be dropped.
_state_lock = threading.Lock()
_inflight = 0
_idle = threading.Event()
_idle.set()
_pending: set[Future] = set()


def _enter(count: int) -> None:
    global _inflight
    if count <= 0:
        return
    with _state_lock:
        _inflight += count
        _idle.clear()


def _leave(count: int = 1) -> None:
    global _inflight
    with _state_lock:
        _inflight = max(0, _inflight - count)
        went_idle = _inflight == 0
    if went_idle:
        _idle.set()


def _settle(future: Future) -> None:
    """Called exactly once per accepted JD, after its work is fully over.

    Attached as a done callback rather than done in the job itself so that a
    cancelled JD is accounted for too."""
    with _state_lock:
        _pending.discard(future)
    _leave()


def _on_stage(task_id: str, jd_id: str, stage: str) -> None:
    """The pipeline's stage callback, bound to one task.

    `task_store.set_stage` is resolved at call time, so progress writing stays
    the single observable indirection it is meant to be."""
    task_store.set_stage(task_id, jd_id, stage)


def _run_jd(
    task_id: str,
    jd_id: str,
    jd_text: str,
    resume_path: str,
    projects_path: str | None,
) -> None:
    """One JD, start to finish. Arguments only — nothing here is shared."""
    try:
        pipeline_api.run_analysis(
            task_id=task_id,
            jd_id=jd_id,
            resume_path=resume_path,
            jd_raw=jd_text,
            projects_path=projects_path,
            on_stage=partial(_on_stage, task_id),
        )
    except Exception as exc:  # noqa: BLE001 - one JD must not sink its siblings
        logger.exception("runner: %s/%s failed", task_id, jd_id)
        task_store.set_stage(task_id, jd_id, task_store.FAILED, error=str(exc))


def submit(task_id: str) -> None:
    """Hand every JD of a task to the pool and return. Never blocks on analysis."""
    try:
        inputs = task_store.get_inputs(task_id)
    except task_store.UnknownTask:
        logger.warning("runner: task %s has no inputs; skipping", task_id)
        return

    jobs = list(inputs.jd_texts.items())
    if not jobs:
        logger.warning("runner: task %s has no job descriptions; skipping", task_id)
        return

    # Claim the whole batch before queueing any of it: a JD that finishes while
    # its siblings are still being handed out must not make the runner look idle.
    _enter(len(jobs))

    for jd_id, jd_text in jobs:
        try:
            future = _executor.submit(
                _run_jd,
                task_id,
                jd_id,
                jd_text,
                inputs.resume_path,
                inputs.projects_path,
            )
        except RuntimeError as exc:  # pool already shut down (interpreter exit)
            logger.error("runner: cannot queue %s/%s: %s", task_id, jd_id, exc)
            task_store.set_stage(task_id, jd_id, task_store.FAILED, error=str(exc))
            _leave()
            continue

        with _state_lock:
            _pending.add(future)
        future.add_done_callback(_settle)


def wait_idle(timeout: float | None = None) -> bool:
    """Block until no JD is queued or running. True if it went idle.

    Waits for the workers to finish writing, not merely for the last stage to
    look terminal — a failed JD is marked "failed" by the pipeline before the
    runner attaches the error message."""
    return _idle.wait(timeout)


def inflight() -> int:
    """JDs accepted but not finished — queued and running together."""
    with _state_lock:
        return _inflight


def reset() -> None:
    """Drop the backlog. Test helper; the pool itself stays up.

    A JD already running cannot be interrupted — run_analysis is a synchronous
    call — so this cancels only what has not started. Use `wait_idle` first if
    you need the running ones finished."""
    with _state_lock:
        waiting = list(_pending)
    for future in waiting:
        future.cancel()  # a cancelled future still fires _settle


__all__ = [
    "MAX_PARALLEL",
    "WORKER_PREFIX",
    "inflight",
    "reset",
    "submit",
    "wait_idle",
]
