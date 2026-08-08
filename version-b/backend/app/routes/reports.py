"""Report retrieval.

The overview counts hard requirements met from the report's own checklist —
counting, not judging. Every number the UI shows originates here or in the
stored report, so the frontend never computes a verdict (iron rule 6).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app import storage, task_store

router = APIRouter(prefix="/api", tags=["reports"])


def _label_for(task_id: str, jd_id: str) -> str:
    try:
        return task_store.get_inputs(task_id).labels.get(jd_id, jd_id)
    except task_store.UnknownTask:
        return jd_id


@router.get("/reports/{task_id}")
def get_overview(task_id: str) -> list[dict]:
    """Every finished JD for this task, best fit first."""
    rows = []
    for report in storage.list_reports(task_id):
        checklist = report.get("hard_checklist") or []
        jd_id = report.get("jd_id", "")
        rows.append(
            {
                "jd_id": jd_id,
                "label": _label_for(task_id, jd_id),
                "total_score": report.get("total_score", 0.0),
                "hard_met": sum(1 for item in checklist if item.get("met")),
                "hard_total": len(checklist),
                "review_passed": report.get("review_passed", True),
            }
        )

    rows.sort(key=lambda row: row["total_score"], reverse=True)
    return rows


@router.get("/reports/{task_id}/jd/{jd_id}")
def get_report(task_id: str, jd_id: str) -> dict:
    report = storage.load_report(task_id, jd_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")

    report["label"] = _label_for(task_id, jd_id)
    return report
