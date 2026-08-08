"""The pipeline's only public surface (iron rule 5).

The backend imports this module and nothing else from `pipeline`. Everything
behind it — the graph, the nodes, the model client — is free to change as long
as this signature holds.

    run_analysis(task_id, jd_id, resume_path, jd_raw, projects_path, on_stage) -> Report

`on_stage(jd_id, stage)` is called as the run moves through
parsing -> scoring -> advising -> done. On failure it is called once with
"failed" and the original exception is re-raised with its traceback intact,
so the runner can record the error without the pipeline deciding policy.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from pipeline.graph import RECURSION_LIMIT, STAGE_FAILED, build_graph
from pipeline.models import Report
from pipeline.tools import report_store
from pipeline.tools.report_store import report_path

StageCallback = Callable[[str, str], None]


def reports_dir() -> Path:
    """Where finished reports live.

    A function rather than a constant so the value is read when it is used —
    an import-time copy would ignore any later redirection."""
    return report_store.REPORTS_DIR


class PipelineError(RuntimeError):
    """The graph finished without producing a report."""


def run_analysis(
    task_id: str,
    jd_id: str,
    resume_path: str,
    jd_raw: str,
    projects_path: str | None = None,
    on_stage: StageCallback | None = None,
) -> Report:
    """Analyse one resume against one job description."""
    initial = {
        "task_id": task_id,
        "jd_id": jd_id,
        "resume_path": resume_path,
        "jd_raw": jd_raw,
        "projects_path": projects_path,
        "advices": [],
        "violations": [],
        "review_round": 0,
    }

    try:
        final = build_graph(on_stage=on_stage, jd_id=jd_id).invoke(
            initial, {"recursion_limit": RECURSION_LIMIT}
        )
        report = final.get("report")
        if report is None:
            raise PipelineError(f"pipeline produced no report for jd_id={jd_id!r}")
    except Exception:
        if on_stage is not None:
            on_stage(jd_id, STAGE_FAILED)
        raise  # the runner decides what a failure means; we do not swallow it

    return report


__all__ = ["PipelineError", "report_path", "reports_dir", "run_analysis"]
