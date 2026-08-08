"""The job queue, in SQLite (方案 C).

Scheme C splits accepting work from doing it: the API process writes jobs
here and returns, a separate `python -m backend.worker` process claims them.
Two processes cannot share a Python dict, so the queue has to live somewhere
both can see — and once it is on disk, "the backend restarted" stops meaning
"the queue is gone".

Three properties this module exists to guarantee:

*Durability* — a submitted job survives the process that submitted it.
*Atomic claiming* — `claim_next` hands one job to exactly one consumer, even
with several workers running (`BEGIN IMMEDIATE` takes the write lock before
the SELECT, and the UPDATE re-checks the status it read).
*Cross-process progress* — `stage` is written by the worker and read by the
API, so `GET /api/tasks/{id}` shows what is actually happening.

Two vocabularies live side by side on a row, and they are not the same thing:
`status` (queued/running/done/failed) is the queue's own bookkeeping and
decides what may be claimed; `stage` is the user-facing progress the pipeline
reports. A job is `running` for the whole of parsing → scoring → advising.

Connections are opened per call rather than pooled. At one poll per second
that costs nothing, and it keeps every operation safe to invoke from any
thread or process without owning a handle.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

from backend.app.constants import STAGES

REPO_ROOT = Path(__file__).resolve().parents[2]

# Module-level so tests can redirect it; read through _db_path() at call time,
# because an import-time copy would ignore the redirection.
DB_PATH = REPO_ROOT / "backend" / "data" / "queue.sqlite"

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
STATUSES = (QUEUED, RUNNING, DONE, FAILED)
OPEN_STATUSES = (QUEUED, RUNNING)

# How long a writer waits for another writer's lock before giving up.
BUSY_TIMEOUT_MS = 10_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    task_id    TEXT NOT NULL,
    jd_id      TEXT NOT NULL,
    status     TEXT NOT NULL,
    stage      TEXT NOT NULL,
    error      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (task_id, jd_id)
);

CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs (status, created_at);

CREATE TABLE IF NOT EXISTS task_inputs (
    task_id    TEXT PRIMARY KEY,
    payload    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _db_path() -> Path:
    return Path(DB_PATH)


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """A short-lived autocommit connection with the schema in place."""
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        # WAL lets the API read progress while the worker is mid-write; it is a
        # property of the file, so setting it again on an existing db is a no-op.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(_SCHEMA)
        yield conn
    finally:
        conn.close()


@contextmanager
def _write(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """An exclusive write transaction: no other writer can slip in between
    the read and the write it is based on."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


# --------------------------------------------------------------------------
# inputs — everything the worker needs to run a job, saved before the job is
# claimable so a worker can never draw a job it has no way to execute
# --------------------------------------------------------------------------
def save_inputs(task_id: str, payload: dict) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO task_inputs (task_id, payload, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(task_id) DO UPDATE SET payload = excluded.payload",
            (task_id, json.dumps(payload), _now()),
        )


def load_inputs(task_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT payload FROM task_inputs WHERE task_id = ?", (task_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------
# the queue
# --------------------------------------------------------------------------
def enqueue(task_id: str, jd_ids: Iterable[str]) -> int:
    """Add one job per JD. Returns how many rows were new.

    INSERT OR IGNORE, so a repeated submit cannot resurrect a finished job or
    duplicate one that is already in flight."""
    now = _now()
    added = 0
    with _connect() as conn, _write(conn):
        for jd_id in jd_ids:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO jobs "
                "(task_id, jd_id, status, stage, error, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, NULL, ?, ?)",
                (task_id, jd_id, QUEUED, QUEUED, now, now),
            )
            added += cursor.rowcount
    return added


def claim_next() -> tuple[str, str] | None:
    """Take ownership of the oldest queued job, or None if there is none.

    The whole point of this function is that two workers calling it at the
    same instant never get the same job."""
    with _connect() as conn, _write(conn):
        row = conn.execute(
            "SELECT task_id, jd_id FROM jobs WHERE status = ? "
            "ORDER BY created_at, rowid LIMIT 1",
            (QUEUED,),
        ).fetchone()
        if row is None:
            return None

        claimed = conn.execute(
            "UPDATE jobs SET status = ?, updated_at = ? "
            "WHERE task_id = ? AND jd_id = ? AND status = ?",
            (RUNNING, _now(), row["task_id"], row["jd_id"], QUEUED),
        )
        if claimed.rowcount != 1:
            return None  # unreachable under IMMEDIATE, cheap to be sure

    return row["task_id"], row["jd_id"]


def set_stage(task_id: str, jd_id: str, stage: str, error: str | None = None) -> None:
    """Record user-facing progress. Does not touch `status`.

    `error` is only written when given: the pipeline reports the "failed"
    stage before the runner knows the message, and that later write must not
    be undone by an earlier stage call passing None."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")

    with _connect() as conn:
        if error is None:
            conn.execute(
                "UPDATE jobs SET stage = ?, updated_at = ? WHERE task_id = ? AND jd_id = ?",
                (stage, _now(), task_id, jd_id),
            )
        else:
            conn.execute(
                "UPDATE jobs SET stage = ?, error = ?, updated_at = ? "
                "WHERE task_id = ? AND jd_id = ?",
                (stage, error, _now(), task_id, jd_id),
            )


def finish(task_id: str, jd_id: str, ok: bool, error: str | None = None) -> None:
    """Close a job out. The terminal stage and status are the same word."""
    terminal = DONE if ok else FAILED
    with _connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, stage = ?, error = ?, updated_at = ? "
            "WHERE task_id = ? AND jd_id = ?",
            (terminal, terminal, error, _now(), task_id, jd_id),
        )


def requeue_running() -> list[tuple[str, str]]:
    """Crash recovery: anything left `running` had its worker die under it.

    The JD is re-run from the top rather than resumed. Parse and embedding
    results are content-addressed on disk, so the repeat is cheap."""
    with _connect() as conn, _write(conn):
        rows = conn.execute(
            "SELECT task_id, jd_id FROM jobs WHERE status = ? ORDER BY created_at, rowid",
            (RUNNING,),
        ).fetchall()
        if rows:
            conn.execute(
                "UPDATE jobs SET status = ?, stage = ?, error = NULL, updated_at = ? "
                "WHERE status = ?",
                (QUEUED, QUEUED, _now(), RUNNING),
            )
    return [(row["task_id"], row["jd_id"]) for row in rows]


# --------------------------------------------------------------------------
# reads
# --------------------------------------------------------------------------
def list_task(task_id: str) -> list[dict[str, str | None]]:
    """Progress rows for one task, in submission order — the shape
    GET /api/tasks/{id} returns."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT jd_id, stage, error FROM jobs WHERE task_id = ? "
            "ORDER BY created_at, rowid",
            (task_id,),
        ).fetchall()
    return [
        {"jd_id": row["jd_id"], "stage": row["stage"], "error": row["error"]}
        for row in rows
    ]


def get_job(task_id: str, jd_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE task_id = ? AND jd_id = ?", (task_id, jd_id)
        ).fetchone()
    return dict(row) if row is not None else None


def has_task(task_id: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM jobs WHERE task_id = ? LIMIT 1", (task_id,)
        ).fetchone()
    return row is not None


def pending(task_id: str | None = None) -> int:
    """Jobs neither done nor failed — queued plus running."""
    sql = "SELECT COUNT(*) AS n FROM jobs WHERE status IN (?, ?)"
    params: tuple = OPEN_STATUSES
    if task_id is not None:
        sql += " AND task_id = ?"
        params = (*OPEN_STATUSES, task_id)

    with _connect() as conn:
        return int(conn.execute(sql, params).fetchone()["n"])


def reset() -> None:
    """Empty the queue. Test helper — never called by the application."""
    with _connect() as conn, _write(conn):
        conn.execute("DELETE FROM jobs")
        conn.execute("DELETE FROM task_inputs")


__all__ = [
    "DB_PATH",
    "DONE",
    "FAILED",
    "OPEN_STATUSES",
    "QUEUED",
    "RUNNING",
    "STATUSES",
    "claim_next",
    "enqueue",
    "finish",
    "get_job",
    "has_task",
    "list_task",
    "load_inputs",
    "pending",
    "requeue_running",
    "reset",
    "save_inputs",
    "set_stage",
]
