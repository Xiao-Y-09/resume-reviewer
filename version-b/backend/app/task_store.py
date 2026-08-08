"""In-memory task state.

Deliberately not a database: task state is progress, and progress is only
meaningful while the process that is making it is alive. Reports are the
durable artifact and they live on disk.

Every read and write goes through one lock, because P7 drives this from a
background worker thread while the API serves requests on another.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from backend.app.constants import STAGES

QUEUED = "queued"
FAILED = "failed"
DONE = "done"

TERMINAL_STAGES = (DONE, FAILED)


@dataclass
class TaskInputs:
    """Everything the runner needs to execute a task."""

    resume_path: str
    projects_path: str | None
    jd_texts: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)


class UnknownTask(KeyError):
    pass


_lock = threading.RLock()
_stages: dict[str, dict[str, dict[str, str | None]]] = {}
_inputs: dict[str, TaskInputs] = {}


def create(task_id: str, jd_ids: list[str]) -> None:
    """Register a task with every JD queued."""
    with _lock:
        _stages[task_id] = {
            jd_id: {"jd_id": jd_id, "stage": QUEUED, "error": None} for jd_id in jd_ids
        }


def set_inputs(task_id: str, inputs: TaskInputs) -> None:
    with _lock:
        _inputs[task_id] = inputs


def get_inputs(task_id: str) -> TaskInputs:
    with _lock:
        if task_id not in _inputs:
            raise UnknownTask(task_id)
        return _inputs[task_id]


def set_stage(task_id: str, jd_id: str, stage: str, error: str | None = None) -> None:
    """The single place task progress is ever written."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")

    with _lock:
        task = _stages.get(task_id)
        if task is None:
            return  # the task was dropped; nothing to record
        row = task.get(jd_id)
        if row is None:
            return
        row["stage"] = stage
        row["error"] = error


def get(task_id: str) -> list[dict[str, str | None]]:
    """Progress rows in the order the JDs were submitted."""
    with _lock:
        task = _stages.get(task_id)
        if task is None:
            raise UnknownTask(task_id)
        return [dict(row) for row in task.values()]


def exists(task_id: str) -> bool:
    with _lock:
        return task_id in _stages


def jd_ids(task_id: str) -> list[str]:
    with _lock:
        task = _stages.get(task_id)
        if task is None:
            raise UnknownTask(task_id)
        return list(task)


def is_finished(task_id: str) -> bool:
    with _lock:
        task = _stages.get(task_id)
        if not task:
            return False
        return all(row["stage"] in TERMINAL_STAGES for row in task.values())


def reset() -> None:
    """Drop all task state. Test helper."""
    with _lock:
        _stages.clear()
        _inputs.clear()


__all__ = [
    "DONE",
    "FAILED",
    "QUEUED",
    "TERMINAL_STAGES",
    "TaskInputs",
    "UnknownTask",
    "create",
    "exists",
    "get",
    "get_inputs",
    "is_finished",
    "jd_ids",
    "reset",
    "set_inputs",
    "set_stage",
]
