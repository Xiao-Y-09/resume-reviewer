"""Runner — 方案 C: hand the job to a durable queue and walk away.

`submit(task_id)` is the frozen boundary between the web layer and whatever
strategy actually runs the analysis. Under scheme C that strategy is a
*separate process*: this module writes rows into the SQLite queue and returns.
Nothing here parses, scores or advises — start `python -m backend.worker` and
that process does the work.

The cost is a second process to run. What it buys: a submitted task outlives
the API process, and a worker that dies mid-analysis loses one JD's progress
rather than the queue.

Ordering matters in `submit` and is not incidental. The worker polls every
second and may claim a job the instant it appears, so the inputs it needs are
persisted *before* the job becomes visible. The reverse order leaves a window
where a claimable job has nothing to run.

This file is the only difference between plans A, B and C.
"""

from __future__ import annotations

import logging

from backend.app import queue_db, task_store

logger = logging.getLogger(__name__)


def submit(task_id: str) -> None:
    """Queue every JD of a task. Returns as soon as the rows are committed."""
    try:
        inputs = task_store.get_inputs(task_id)
    except task_store.UnknownTask:
        logger.warning("runner: task %s has no inputs; nothing queued", task_id)
        return

    jd_ids = list(inputs.jd_texts)
    if not jd_ids:
        logger.warning("runner: task %s has no job descriptions; nothing queued", task_id)
        return

    # inputs first — see the module docstring
    queue_db.save_inputs(
        task_id,
        {
            "resume_path": inputs.resume_path,
            "projects_path": inputs.projects_path,
            "jd_texts": dict(inputs.jd_texts),
            "labels": dict(inputs.labels),
        },
    )
    queue_db.enqueue(task_id, jd_ids)
    logger.info("runner: queued %d job(s) for task %s", len(jd_ids), task_id)


def pending(task_id: str | None = None) -> int:
    """Jobs still queued or running, across every worker."""
    return queue_db.pending(task_id)


def reset() -> None:
    """Empty the queue. Test helper."""
    queue_db.reset()


__all__ = ["pending", "reset", "submit"]
