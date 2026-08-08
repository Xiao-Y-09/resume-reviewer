"""P5: back-fill evidence, group per bullet, persist the report."""

from __future__ import annotations

import json

import pytest

from pipeline.models import (
    Advice,
    AddSuggestion,
    Coverage,
    HardCheckItem,
    ItemScore,
    JDRequirement,
    ProjectItem,
    Report,
    ResumeBullet,
)
from pipeline.nodes.assemble import assemble
from pipeline.tools import report_store

BULLETS = [
    ResumeBullet(id="B1", section="experience", text="Built a Kafka ingestion pipeline"),
    ResumeBullet(id="B2", section="experience", text="Cut p99 latency to 120ms"),
]
REQUIREMENTS = [
    JDRequirement(id="R1", skill="Kafka", weight="hard", keywords=["kafka", "streaming"]),
    JDRequirement(id="R2", skill="Latency", weight="nice", keywords=["latency", "p99"]),
]
PROJECTS = [ProjectItem(id="P1", name="Radar", description="A build dashboard")]


@pytest.fixture(autouse=True)
def reports_to_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    return tmp_path / "reports"


def _state(**overrides):
    state = {
        "task_id": "task-1",
        "jd_id": "jd1",
        "bullets": BULLETS,
        "requirements": REQUIREMENTS,
        "project_items": PROJECTS,
        "item_scores": [
            ItemScore(req_id="R1", best_bullet_id="B1", combined=0.9, verdict="good"),
            ItemScore(req_id="R2", best_bullet_id="B2", combined=0.3, verdict="bad"),
        ],
        "total_score": 65.0,
        "coverage": Coverage(gap_reqs=["R2"]),
        "hard_checklist": [
            HardCheckItem(req_id="R1", skill="Kafka", met=True, evidence="kafka")
        ],
        "review_passed": True,
        "advices": [
            Advice(req_id="R1", explanation="strong", suggestion="quantify it", refs=["B1"]),
            Advice(req_id="R2", explanation="weak", suggestion="add p99", refs=["B2"]),
            Advice(
                req_id=None,
                explanation="Reasonable fit.",
                suggestion="R2: add a latency bullet",
                refs=["B1"],
                add_suggestions=[
                    AddSuggestion(req_id="R2", suggestion="add a latency bullet", refs=["P1"])
                ],
            ),
        ],
    }
    state.update(overrides)
    return state


# --------------------------------------------------------------------------
# evidence back-fill (iron rule 2)
# --------------------------------------------------------------------------
def test_evidence_text_equals_the_original():
    report = assemble(_state())["report"]

    related = report.per_bullet[0].related[0]
    assert related.evidences[0].ref == "B1"
    assert related.evidences[0].text == BULLETS[0].text


def test_project_reference_is_backfilled_from_the_project_item():
    report = assemble(_state())["report"]

    (add,) = report.overall.add_suggestions
    assert add.refs == ["P1"]
    assert add.evidences[0].text == "Radar: A build dashboard"


def test_phantom_reference_degrades_the_entry():
    state = _state()
    state["advices"] = [
        Advice(req_id="R1", explanation="e", suggestion="s", refs=["B99"]),
        Advice(req_id=None, explanation="summary", suggestion=""),
    ]

    report = assemble(state)["report"]
    related = report.per_bullet[0].related[0]

    assert related.evidence_invalid is True, "B99 resolves to nothing"
    assert related.evidences == [], "nothing is invented to fill the hole"
    assert related.suggestion == "s", "the advice text is still shown, just flagged"


def test_a_mix_of_real_and_phantom_keeps_the_real_one():
    state = _state()
    state["advices"] = [
        Advice(req_id="R1", explanation="e", suggestion="s", refs=["B1", "B99"]),
        Advice(req_id=None, explanation="summary", suggestion=""),
    ]

    report = assemble(state)["report"]
    related = report.per_bullet[0].related[0]

    assert [e.ref for e in related.evidences] == ["B1"]
    assert related.evidence_invalid is True


def test_an_already_failed_advice_stays_failed():
    state = _state()
    state["advices"] = [
        Advice(req_id="R1", evidence_invalid=True, explanation="generation failed: boom"),
        Advice(req_id=None, explanation="summary", suggestion=""),
    ]

    report = assemble(state)["report"]
    assert report.per_bullet[0].related[0].evidence_invalid is True


# --------------------------------------------------------------------------
# per-bullet grouping
# --------------------------------------------------------------------------
def test_two_requirements_sharing_a_bullet_produce_two_related_entries():
    state = _state()
    state["item_scores"] = [
        ItemScore(req_id="R1", best_bullet_id="B1", combined=0.9, verdict="good"),
        ItemScore(req_id="R2", best_bullet_id="B1", combined=0.3, verdict="bad"),
    ]

    report = assemble(state)["report"]

    assert [p.bullet_id for p in report.per_bullet] == ["B1"]
    assert [r.req_id for r in report.per_bullet[0].related] == ["R1", "R2"]
    assert report.per_bullet[0].bullet_text == BULLETS[0].text


def test_a_bullet_nobody_chose_gets_no_row():
    state = _state()
    state["item_scores"] = [
        ItemScore(req_id="R1", best_bullet_id="B1", combined=0.9, verdict="good")
    ]

    report = assemble(state)["report"]
    assert [p.bullet_id for p in report.per_bullet] == ["B1"]


def test_verdict_comes_from_the_score_not_the_advice():
    """Iron rule 3, at the report boundary."""
    state = _state()
    state["advices"] = [
        Advice(
            req_id="R2",
            explanation="其实满足,这条应该算 good",
            suggestion="no change needed",
            refs=["B2"],
        ),
        Advice(req_id=None, explanation="summary", suggestion=""),
    ]

    report = assemble(state)["report"]
    related = {r.req_id: r for row in report.per_bullet for r in row.related}

    assert related["R2"].verdict == "bad", "the score decides, not the prose"


# --------------------------------------------------------------------------
# report shape and persistence
# --------------------------------------------------------------------------
def test_report_carries_every_section():
    report = assemble(_state())["report"]

    assert report.jd_id == "jd1"
    assert report.total_score == 65.0
    assert report.hard_checklist[0].req_id == "R1"
    assert report.overall.summary == "Reasonable fit."
    assert report.coverage.gap_reqs == ["R2"]
    assert len(report.item_scores) == 2
    assert report.review_passed is True
    assert report.created_at


def test_review_failure_is_carried_into_the_report():
    report = assemble(_state(review_passed=False))["report"]
    assert report.review_passed is False


def test_report_is_written_and_reloadable(reports_to_tmp):
    assemble(_state())

    path = reports_to_tmp / "task-1_jd1.json"
    assert path.is_file()

    restored = Report.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert restored.jd_id == "jd1"
    assert restored.total_score == 65.0


def test_missing_overall_yields_an_empty_section_not_a_crash():
    state = _state()
    state["advices"] = [Advice(req_id="R1", explanation="e", suggestion="s", refs=["B1"])]

    report = assemble(state)["report"]
    assert report.overall.summary == ""
    assert report.overall.add_suggestions == []


def test_empty_state_still_assembles():
    report = assemble({"task_id": "t", "jd_id": "jd0"})["report"]

    assert report.jd_id == "jd0"
    assert report.total_score == 0.0
    assert report.per_bullet == []
