"""The scheme C worker: a separate process that drains the job queue.

    python -m backend.worker        # from the repo root

It claims one job at a time, runs it through `pipeline.api.run_analysis`, and
writes progress straight into the queue database so the API process — which
shares no memory with this one — can serve it from `GET /api/tasks/{id}`.

On startup it requeues anything still marked `running`. Nothing legitimately
holds that status while no worker is alive, so such a row is the fingerprint
of a worker that was killed mid-analysis. The JD restarts from the beginning;
parse output and embeddings are content-addressed on disk, so the redo skips
almost all of the real cost.

One JD failing is that JD's problem: the exception is recorded against the
job and the loop moves on. The worker is meant to be boring and long-lived.

Running two of these is supported and needs no configuration — claiming is
atomic, so they will not take the same job.
"""

from __future__ import annotations

import logging
import threading
import time
from functools import partial

from backend.app import queue_db
from backend.app.constants import WORKER_POLL_S
from pipeline import api as pipeline_api

logger = logging.getLogger("backend.worker")


def recover_stale() -> list[tuple[str, str]]:
    """Put jobs abandoned by a dead worker back on the queue."""
    stale = queue_db.requeue_running()
    for task_id, jd_id in stale:
        logger.warning("worker: requeued %s/%s left running by a dead worker", task_id, jd_id)
    return stale


def run_job(task_id: str, jd_id: str) -> None:
    """Run one already-claimed job to a terminal state. Never raises."""
    inputs = queue_db.load_inputs(task_id)
    jd_raw = (inputs or {}).get("jd_texts", {}).get(jd_id)

    if inputs is None or jd_raw is None:
        # The queue outlives the process that filled it, so a job whose inputs
        # are gone is possible (a wiped data directory, a hand-written row).
        # Fail it loudly rather than let it be claimed forever.
        reason = f"no stored inputs for {task_id}/{jd_id}"
        logger.error("worker: %s", reason)
        queue_db.finish(task_id, jd_id, ok=False, error=reason)
        return

    try:
        pipeline_api.run_analysis(
            task_id=task_id,
            jd_id=jd_id,
            resume_path=inputs["resume_path"],
            jd_raw=jd_raw,
            projects_path=inputs.get("projects_path"),
            on_stage=partial(queue_db.set_stage, task_id),
        )
    except Exception as exc:  # noqa: BLE001 - one JD must not sink the worker
        logger.exception("worker: %s/%s failed", task_id, jd_id)
        queue_db.finish(task_id, jd_id, ok=False, error=str(exc))
    else:
        queue_db.finish(task_id, jd_id, ok=True)
        logger.info("worker: %s/%s done", task_id, jd_id)


def run_once() -> bool:
    """Claim and run a single job. False means the queue had nothing."""
    claimed = queue_db.claim_next()
    if claimed is None:
        return False

    task_id, jd_id = claimed
    logger.info("worker: claimed %s/%s", task_id, jd_id)
    run_job(task_id, jd_id)
    return True


def drain(timeout: float = 30.0, idle_sleep_s: float = 0.01) -> bool:
    """Work until no job is queued *or* running, then return True.

    False means the timeout hit first. Waiting on `running` too is what makes
    this usable while another consumer holds the last job."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if run_once():
            continue
        if queue_db.pending() == 0:
            return True
        time.sleep(idle_sleep_s)  # someone else is finishing the last one
    return False


def run_forever(poll_s: float | None = None, stop: threading.Event | None = None) -> None:
    """The worker loop. Returns when `stop` is set."""
    interval = WORKER_POLL_S if poll_s is None else poll_s
    stop = stop or threading.Event()

    recover_stale()
    logger.info("worker: ready (polling every %ss)", interval)

    while not stop.is_set():
        try:
            worked = run_once()
        except Exception:  # noqa: BLE001 - the worker must outlive any one job
            logger.exception("worker: unexpected error; continuing")
            worked = False
        if not worked:
            stop.wait(interval)  # interruptible sleep


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        run_forever()
    except KeyboardInterrupt:
        logger.info("worker: interrupted, shutting down")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
