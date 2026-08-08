"""Upload landing and report retrieval.

Uploaded filenames are attacker-controlled, so they are reduced to a safe
character set and stripped of any directory component before touching the
filesystem, and the resolved path is checked to be inside the task directory
before anything is written.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pipeline.api import report_path, reports_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
UPLOADS_DIR = REPO_ROOT / "backend" / "data" / "uploads"

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


class UnsafePath(ValueError):
    """A sanitised name still resolved outside its task directory."""


def sanitize_filename(name: str, *, default: str = "upload") -> str:
    """Reduce an uploaded name to [A-Za-z0-9._-], with no path component."""
    raw = str(name or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    cleaned = _UNSAFE.sub("_", base).lstrip(".")
    return cleaned or default


def task_dir(task_id: str) -> Path:
    return UPLOADS_DIR / sanitize_filename(task_id, default="task")


def save_upload(task_id: str, filename: str, content: bytes, *, default: str) -> Path:
    """Write one uploaded file into the task directory."""
    directory = task_dir(task_id)
    directory.mkdir(parents=True, exist_ok=True)

    target = (directory / sanitize_filename(filename, default=default)).resolve()
    # defence in depth: the sanitiser should already make this impossible
    if directory.resolve() not in target.parents:
        raise UnsafePath(f"refusing to write outside the task directory: {filename!r}")

    target.write_bytes(content)
    return target


def save_text(task_id: str, filename: str, text: str, *, default: str) -> Path:
    directory = task_dir(task_id)
    directory.mkdir(parents=True, exist_ok=True)

    target = (directory / sanitize_filename(filename, default=default)).resolve()
    if directory.resolve() not in target.parents:
        raise UnsafePath(f"refusing to write outside the task directory: {filename!r}")

    target.write_text(text, encoding="utf-8")
    return target


def load_report(task_id: str, jd_id: str) -> dict | None:
    """One report as plain JSON, or None when it does not exist yet."""
    path = report_path(task_id, jd_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def list_reports(task_id: str) -> list[dict]:
    """Every finished report for a task, in filename order."""
    directory = reports_dir()
    if not directory.is_dir():
        return []

    reports: list[dict] = []
    for path in sorted(directory.glob(f"{task_id}_*.json")):
        try:
            reports.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return reports


__all__ = [
    "UPLOADS_DIR",
    "UnsafePath",
    "list_reports",
    "load_report",
    "sanitize_filename",
    "save_text",
    "save_upload",
    "task_dir",
]
