"""P5 @live: the whole pipeline against the real local models.

Two tiers:

`test_real_e2e_*` use the actual resume/JD in samples/ and are the acceptance
items — they skip, loudly, until those files are supplied.

`test_synthetic_e2e` runs the identical code path on openly fictional input.
It is a MECHANISM check, not the acceptance: it proves the graph, prompts,
embeddings, review loop and report assembly all survive contact with
qwen2.5:14b and bge-m3, so a missing sample never means "completely untested".
"""

from __future__ import annotations

import json

import pytest

from pipeline import api
from pipeline.models import Report
from pipeline.tools import pdf_reader, report_store

pytestmark = pytest.mark.live

SYNTHETIC_RESUME_LINES = [
    "JORDAN SYNTHETIC — Backend Engineer",
    "EXPERIENCE",
    "Senior Backend Engineer, Fictional Systems Inc (2020-2024)",
    "Built a Kafka-based ingestion pipeline handling 2M events per day.",
    "Cut p99 latency from 800ms to 120ms by introducing a Redis read-through cache.",
    "Led the migration of 40 services from EC2 to Kubernetes over two quarters.",
    "Backend Engineer, Imaginary Labs (2017-2020)",
    "Designed a PostgreSQL schema supporting 15 million rows with sub-second queries.",
    "Mentored three junior engineers through their first on-call rotation.",
    "Organised the office table tennis ladder for two years.",
    "EDUCATION",
    "B.Sc. Computer Science, Nowhere State University, 2016",
    "SKILLS",
    "Python, PostgreSQL, Kafka, Redis, Kubernetes, Terraform, AWS",
]

SYNTHETIC_JD = """Senior Backend Engineer

Requirements:
- 5+ years of professional Python experience is required
- Must have production experience operating Kubernetes
- Strong PostgreSQL and query optimisation skills are required
- Experience with Kafka or a similar streaming platform is required

Nice to have:
- Go experience is a plus
- Rust is preferred
- Terraform experience would be a bonus
"""

SYNTHETIC_PROJECTS = """# Ferris
A Rust service that deduplicates webhook deliveries at the edge. Handles
retries, idempotency keys and backpressure.

# Gopher Gateway
An API gateway written in Go with per-tenant rate limiting.
"""


def _assert_report_is_complete(report: Report) -> None:
    assert isinstance(report, Report)
    assert report.item_scores, "no requirement was scored"
    assert 0.0 <= report.total_score <= 100.0
    assert report.per_bullet, "no per-bullet advice was grouped"
    assert report.overall.summary.strip(), "the overall summary is empty"

    for row in report.per_bullet:
        assert row.bullet_text.strip()
        for related in row.related:
            assert related.verdict in ("good", "bad")
            if not related.evidence_invalid:
                assert related.suggestion.strip()

    for item in report.hard_checklist:
        assert isinstance(item.met, bool)
        assert item.evidence.strip()


def _assert_evidence_is_traceable(report: Report) -> None:
    """Iron rule 2: every evidence text must come from a real parsed item."""
    known = {row.bullet_text for row in report.per_bullet}
    for row in report.per_bullet:
        for related in row.related:
            for evidence in related.evidences:
                if evidence.ref.startswith("B"):
                    assert evidence.text in known, f"invented evidence: {evidence.text!r}"


# --------------------------------------------------------------------------
# mechanism check on synthetic input
# --------------------------------------------------------------------------
def test_synthetic_e2e(tmp_path, monkeypatch):
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(SYNTHETIC_RESUME_LINES))

    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.7 synthetic-e2e")
    projects = tmp_path / "projects.md"
    projects.write_text(SYNTHETIC_PROJECTS, encoding="utf-8")

    stages: list[str] = []

    report = api.run_analysis(
        task_id="live-e2e",
        jd_id="jd1",
        resume_path=str(resume),
        jd_raw=SYNTHETIC_JD,
        projects_path=str(projects),
        on_stage=lambda _jd, stage: stages.append(stage),
    )

    _assert_report_is_complete(report)
    _assert_evidence_is_traceable(report)

    assert stages[0] == "parsing"
    assert "scoring" in stages and "advising" in stages
    assert stages[-1] == "done"

    path = tmp_path / "reports" / "live-e2e_jd1.json"
    assert path.is_file()
    Report.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_synthetic_e2e_without_projects_produces_no_project_references(
    tmp_path, monkeypatch
):
    """Acceptance: no project write-up -> no P* reference can be invented."""
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(SYNTHETIC_RESUME_LINES))

    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.7 synthetic-e2e-noproj")

    report = api.run_analysis(
        task_id="live-e2e-noproj",
        jd_id="jd1",
        resume_path=str(resume),
        jd_raw=SYNTHETIC_JD,
        projects_path=None,
    )

    _assert_report_is_complete(report)
    assert report.coverage.mining == [], "mining must be skipped with no project doc"

    for row in report.per_bullet:
        for related in row.related:
            for evidence in related.evidences:
                assert not evidence.ref.startswith("P")
    for add in report.overall.add_suggestions:
        for evidence in add.evidences:
            assert not evidence.ref.startswith("P")


# --------------------------------------------------------------------------
# acceptance on the real samples
# --------------------------------------------------------------------------
def test_real_e2e_single_jd(tmp_path, monkeypatch, real_resume_pdf, real_jd_text):
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")

    report = api.run_analysis(
        task_id="live-real",
        jd_id="jd1",
        resume_path=str(real_resume_pdf),
        jd_raw=real_jd_text,
        projects_path=None,
    )

    _assert_report_is_complete(report)
    _assert_evidence_is_traceable(report)


def test_real_e2e_two_jds_reuse_one_resume_parse(
    tmp_path, monkeypatch, real_resume_pdf, real_jd_texts
):
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")

    reports = [
        api.run_analysis(
            task_id="live-real-2",
            jd_id=f"jd{index + 1}",
            resume_path=str(real_resume_pdf),
            jd_raw=jd_text,
            projects_path=None,
        )
        for index, jd_text in enumerate(real_jd_texts)
    ]

    for report in reports:
        _assert_report_is_complete(report)

    assert (tmp_path / "reports" / "live-real-2_jd1.json").is_file()
    assert (tmp_path / "reports" / "live-real-2_jd2.json").is_file()
