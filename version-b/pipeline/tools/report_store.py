"""Where finished reports land.

The pipeline writes here and the backend reads from here. The path is defined
once, in this module, and re-exported through pipeline.api so the backend can
reach it without importing pipeline internals (iron rule 5).
"""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = REPO_ROOT / "backend" / "output" / "reports"


def report_path(task_id: str, jd_id: str) -> Path:
    return REPORTS_DIR / f"{task_id}_{jd_id}.json"


def save_report(task_id: str, jd_id: str, payload: dict) -> Path:
    """Write atomically, so a reader never sees a half-written report."""
    path = report_path(task_id, jd_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


__all__ = ["REPORTS_DIR", "report_path", "save_report"]
