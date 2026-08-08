"""P1: every model round-trips, illegal enums are rejected, state fans in."""

from __future__ import annotations

import operator
from typing import Annotated, get_args, get_origin, get_type_hints

import pytest
from pydantic import ValidationError

from pipeline.models import (
    Advice,
    AddSuggestion,
    Coverage,
    Evidence,
    HardCheckItem,
    ItemScore,
    JDRequirement,
    MiningHint,
    OverallSection,
    PerBulletAdvice,
    PipeState,
    ProjectItem,
    RelatedAdvice,
    Report,
    ResumeBullet,
)


def _roundtrip(model):
    """Dump to JSON and rebuild — the shape the API and disk both rely on."""
    restored = type(model).model_validate_json(model.model_dump_json())
    assert restored == model
    return restored


def test_jd_requirement_roundtrip():
    _roundtrip(JDRequirement(id="R1", skill="Python", weight="hard", keywords=["python", "py"]))


def test_resume_bullet_roundtrip():
    _roundtrip(ResumeBullet(id="B1", section="experience", text="Built a thing."))


def test_project_item_roundtrip():
    _roundtrip(ProjectItem(id="P1", name="Radar", description="A dashboard."))


def test_item_score_roundtrip():
    _roundtrip(
        ItemScore(
            req_id="R1",
            best_bullet_id="B2",
            keyword_score=0.5,
            embed_score=0.8,
            combined=0.65,
            verdict="good",
            hard_met=True,
        )
    )


def test_coverage_roundtrip():
    _roundtrip(
        Coverage(
            gap_reqs=["R3"],
            overloaded=["B1"],
            redundant=["B7"],
            mining=[MiningHint(req_id="R3", project_item_id="P1", matched_keywords=["kafka"])],
        )
    )


def test_advice_roundtrip_and_defaults():
    advice = Advice(req_id="R1", explanation="why", suggestion="do this", refs=["B1", "P2"])
    assert advice.evidence_invalid is False
    assert advice.add_suggestions == []
    _roundtrip(advice)


def test_overall_advice_has_null_req_id():
    overall = Advice(req_id=None, explanation="summary", suggestion="add X")
    assert overall.req_id is None
    _roundtrip(overall)


def test_report_roundtrip_full():
    report = Report(
        jd_id="jd1",
        total_score=72.5,
        hard_checklist=[HardCheckItem(req_id="R1", skill="Python", met=True, evidence="python")],
        overall=OverallSection(
            summary="solid",
            add_suggestions=[AddSuggestion(req_id="R3", suggestion="add kafka", refs=["P1"])],
            evidences=[Evidence(ref="B1", text="Built a thing.")],
        ),
        per_bullet=[
            PerBulletAdvice(
                bullet_id="B1",
                bullet_text="Built a thing.",
                related=[
                    RelatedAdvice(
                        req_id="R1",
                        verdict="good",
                        suggestion="quantify it",
                        evidences=[Evidence(ref="B1", text="Built a thing.")],
                    )
                ],
            )
        ],
        item_scores=[ItemScore(req_id="R1", combined=0.7, verdict="good")],
        coverage=Coverage(gap_reqs=["R3"]),
        review_passed=True,
    )
    restored = _roundtrip(report)
    assert restored.created_at == report.created_at
    assert restored.per_bullet[0].related[0].evidences[0].text == "Built a thing."


def test_weight_must_is_rejected():
    with pytest.raises(ValidationError):
        JDRequirement(id="R1", skill="Python", weight="must", keywords=["python"])


def test_section_out_of_range_is_rejected():
    with pytest.raises(ValidationError):
        ResumeBullet(id="B1", section="hobbies", text="chess")


def test_verdict_out_of_range_is_rejected():
    with pytest.raises(ValidationError):
        ItemScore(req_id="R1", verdict="great")


def test_pipestate_advices_uses_operator_add_reducer():
    """The advise branches fan in by concatenation (iron rule 7)."""
    hints = get_type_hints(PipeState, include_extras=True)
    advices = hints["advices"]

    assert get_origin(advices) is Annotated
    inner, *metadata = get_args(advices)
    assert inner == list[Advice]
    assert operator.add in metadata


def test_pipestate_is_total_false():
    """Nodes return partial dicts, so no key may be required."""
    assert PipeState.__total__ is False
    assert not getattr(PipeState, "__required_keys__", frozenset())
