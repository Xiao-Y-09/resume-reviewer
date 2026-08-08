"""P6: upload -> progress -> reports, with the pipeline stubbed out."""

from __future__ import annotations

import pytest

from backend import worker
from backend.app import storage, task_store
from pipeline.models import Coverage, HardCheckItem, ItemScore, Report
from pipeline.tools.report_store import save_report


def _report(jd_id: str, total: float, met: int, total_hard: int) -> Report:
    return Report(
        jd_id=jd_id,
        total_score=total,
        hard_checklist=[
            HardCheckItem(
                req_id=f"R{i + 1}", skill=f"Skill{i + 1}", met=i < met, evidence="x"
            )
            for i in range(total_hard)
        ],
        item_scores=[ItemScore(req_id="R1", combined=0.9, verdict="good")],
        coverage=Coverage(),
        review_passed=True,
    )


@pytest.fixture
def fake_pipeline(monkeypatch):
    """Replace run_analysis with a stub that writes a report and reports stages."""
    calls: list[tuple[str, str]] = []
    failures: set[str] = set()
    scores: dict[str, float] = {}

    def fake_run_analysis(
        task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None
    ):
        calls.append((task_id, jd_id))
        for stage in ("parsing", "scoring", "advising"):
            if on_stage:
                on_stage(jd_id, stage)

        if jd_id in failures:
            if on_stage:
                on_stage(jd_id, "failed")
            raise RuntimeError(f"{jd_id} blew up")

        report = _report(jd_id, scores.get(jd_id, 50.0), met=1, total_hard=2)
        save_report(task_id, jd_id, report.model_dump())
        if on_stage:
            on_stage(jd_id, "done")
        return report

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", fake_run_analysis)
    return {"calls": calls, "failures": failures, "scores": scores}


def _submit(client, pdf_bytes, jds, projects=None):
    """POST, then work the queue off in-process.

    Scheme C's POST only enqueues; the analysis belongs to a separate worker
    process. Here we call that process's consume loop directly rather than
    spawning one, so the assertions below still exercise API -> queue ->
    worker -> report end to end."""
    files = {"resume": ("resume.pdf", pdf_bytes, "application/pdf")}
    if projects is not None:
        files["projects"] = ("projects.md", projects, "text/markdown")
    response = client.post("/api/tasks", files=files, data={"jd_texts": jds})
    assert response.status_code == 202

    assert worker.drain(timeout=10.0), "the worker did not finish the queue in time"
    return response.json()["task_id"]


# --------------------------------------------------------------------------
def test_health_is_up(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_full_flow_reaches_done_and_serves_reports(client, pdf_bytes, fake_pipeline):
    fake_pipeline["scores"].update({"jd1": 40.0, "jd2": 80.0})

    task_id = _submit(client, pdf_bytes, ["Backend engineer role", "Data engineer role"])

    progress = client.get(f"/api/tasks/{task_id}").json()
    assert [row["stage"] for row in progress] == ["done", "done"]
    assert all(row["error"] is None for row in progress)

    overview = client.get(f"/api/reports/{task_id}").json()
    assert [row["jd_id"] for row in overview] == ["jd2", "jd1"], "sorted by score, best first"
    assert overview[0]["total_score"] == 80.0
    assert overview[0]["hard_met"] == 1
    assert overview[0]["hard_total"] == 2

    detail = client.get(f"/api/reports/{task_id}/jd/jd1").json()
    assert detail["jd_id"] == "jd1"
    assert detail["hard_checklist"]
    assert Report.model_validate({k: v for k, v in detail.items() if k != "label"})


def test_overview_carries_a_readable_label(client, pdf_bytes, fake_pipeline):
    task_id = _submit(client, pdf_bytes, ["Senior Backend Engineer\nAt Acme Corp"])

    overview = client.get(f"/api/reports/{task_id}").json()
    assert overview[0]["label"] == "Senior Backend Engineer"


def test_stage_progression_is_recorded_in_order(client, pdf_bytes, monkeypatch):
    seen: list[str] = []

    def fake_run_analysis(
        task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None
    ):
        for stage in ("parsing", "scoring", "advising", "done"):
            on_stage(jd_id, stage)
            seen.append(task_store.get(task_id)[0]["stage"])
        save_report(task_id, jd_id, _report(jd_id, 10.0, 1, 1).model_dump())
        return None

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", fake_run_analysis)

    _submit(client, pdf_bytes, ["Backend engineer role"])
    assert seen == ["parsing", "scoring", "advising", "done"]


def test_one_failing_jd_does_not_stop_the_others(client, pdf_bytes, fake_pipeline):
    fake_pipeline["failures"].add("jd2")

    task_id = _submit(client, pdf_bytes, ["first role", "second role", "third role"])

    progress = {row["jd_id"]: row for row in client.get(f"/api/tasks/{task_id}").json()}
    assert progress["jd1"]["stage"] == "done"
    assert progress["jd2"]["stage"] == "failed"
    assert "blew up" in progress["jd2"]["error"]
    assert progress["jd3"]["stage"] == "done"

    overview = client.get(f"/api/reports/{task_id}").json()
    assert {row["jd_id"] for row in overview} == {"jd1", "jd3"}, "the failed JD has no report"

    assert client.get(f"/api/reports/{task_id}/jd/jd2").status_code == 404


def test_projects_file_is_passed_through(client, pdf_bytes, fake_pipeline, monkeypatch):
    seen: dict = {}
    original = worker.pipeline_api.run_analysis

    def spy(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        seen["projects_path"] = projects_path
        return original(task_id, jd_id, resume_path, jd_raw, projects_path, on_stage)

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", spy)

    _submit(client, pdf_bytes, ["a role"], projects=b"# Radar\nA dashboard\n")

    assert seen["projects_path"] is not None
    assert seen["projects_path"].endswith("projects.md")


def test_no_projects_file_passes_none(client, pdf_bytes, fake_pipeline, monkeypatch):
    seen: dict = {}
    original = worker.pipeline_api.run_analysis

    def spy(task_id, jd_id, resume_path, jd_raw, projects_path=None, on_stage=None):
        seen["projects_path"] = projects_path
        return original(task_id, jd_id, resume_path, jd_raw, projects_path, on_stage)

    monkeypatch.setattr(worker.pipeline_api, "run_analysis", spy)

    _submit(client, pdf_bytes, ["a role"])
    assert seen["projects_path"] is None


# --------------------------------------------------------------------------
# not-found behaviour
# --------------------------------------------------------------------------
def test_unknown_task_progress_is_404(client):
    assert client.get("/api/tasks/does-not-exist").status_code == 404


def test_unknown_report_is_404(client):
    assert client.get("/api/reports/nope/jd/jd1").status_code == 404


def test_overview_of_an_unknown_task_is_empty(client):
    assert client.get("/api/reports/does-not-exist").json() == []


def test_reports_of_one_task_do_not_leak_into_another(client, pdf_bytes, fake_pipeline):
    first = _submit(client, pdf_bytes, ["role A"])
    second = _submit(client, pdf_bytes, ["role B"])

    assert len(client.get(f"/api/reports/{first}").json()) == 1
    assert len(client.get(f"/api/reports/{second}").json()) == 1
    assert storage.load_report(first, "jd1") is not None
    assert storage.load_report(second, "jd1") is not None
