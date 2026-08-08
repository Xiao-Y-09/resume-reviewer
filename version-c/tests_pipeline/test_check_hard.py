"""P3: the hard-requirement checklist explains, it does not decide."""

from __future__ import annotations

from pipeline.models import ItemScore, JDRequirement, ResumeBullet
from pipeline.nodes.check_hard import NO_EVIDENCE, check_hard

BULLET = ResumeBullet(
    id="B1", section="experience", text="Built services in Python and Django"
)


def _req(id_, skill, weight, keywords):
    return JDRequirement(id=id_, skill=skill, weight=weight, keywords=keywords)


def test_keyword_path_lists_the_hits():
    requirement = _req("R1", "Python", "hard", ["python", "django"])
    item = ItemScore(
        req_id="R1", best_bullet_id="B1", keyword_score=1.0, embed_score=0.2, hard_met=True
    )

    (row,) = check_hard(
        {"bullets": [BULLET], "requirements": [requirement], "item_scores": [item]}
    )["hard_checklist"]

    assert row.req_id == "R1"
    assert row.skill == "Python"
    assert row.met is True
    assert "python" in row.evidence and "django" in row.evidence


def test_embed_path_names_the_nearest_bullet_and_similarity():
    requirement = _req("R3", "Docker", "hard", ["docker", "containerd"])
    item = ItemScore(
        req_id="R3", best_bullet_id="B1", keyword_score=0.0, embed_score=0.83, hard_met=True
    )

    (row,) = check_hard(
        {"bullets": [BULLET], "requirements": [requirement], "item_scores": [item]}
    )["hard_checklist"]

    assert row.met is True
    assert "B1" in row.evidence
    assert "0.83" in row.evidence


def test_unmet_hard_requirement_still_reports_its_nearest_bullet():
    requirement = _req("R4", "Rust", "hard", ["rust", "cargo"])
    item = ItemScore(
        req_id="R4", best_bullet_id="B1", keyword_score=0.0, embed_score=0.11, hard_met=False
    )

    (row,) = check_hard(
        {"bullets": [BULLET], "requirements": [requirement], "item_scores": [item]}
    )["hard_checklist"]

    assert row.met is False
    assert "B1" in row.evidence
    assert "0.11" in row.evidence


def test_nice_requirements_are_absent_from_the_checklist():
    hard = _req("R1", "Python", "hard", ["python", "django"])
    nice = _req("R2", "Kubernetes", "nice", ["kubernetes", "k8s"])
    scores = [
        ItemScore(req_id="R1", best_bullet_id="B1", keyword_score=1.0, hard_met=True),
        ItemScore(req_id="R2", best_bullet_id="B1", keyword_score=0.0, hard_met=None),
    ]

    checklist = check_hard(
        {"bullets": [BULLET], "requirements": [hard, nice], "item_scores": scores}
    )["hard_checklist"]

    assert [row.req_id for row in checklist] == ["R1"]


def test_met_is_copied_from_the_score_not_recomputed():
    """The checklist must never form its own opinion (iron rule 3)."""
    requirement = _req("R1", "Python", "hard", ["python", "django"])
    contradictory = ItemScore(
        req_id="R1", best_bullet_id="B1", keyword_score=1.0, embed_score=0.9, hard_met=False
    )

    (row,) = check_hard(
        {"bullets": [BULLET], "requirements": [requirement], "item_scores": [contradictory]}
    )["hard_checklist"]

    assert row.met is False, "hard_met from the score wins over any local reasoning"


def test_no_bullets_yields_a_placeholder_evidence():
    requirement = _req("R1", "Python", "hard", ["python", "django"])
    item = ItemScore(req_id="R1", best_bullet_id=None, hard_met=False)

    (row,) = check_hard(
        {"bullets": [], "requirements": [requirement], "item_scores": [item]}
    )["hard_checklist"]

    assert row.met is False
    assert row.evidence == NO_EVIDENCE


def test_missing_score_defaults_to_not_met():
    requirement = _req("R1", "Python", "hard", ["python", "django"])

    (row,) = check_hard(
        {"bullets": [BULLET], "requirements": [requirement], "item_scores": []}
    )["hard_checklist"]

    assert row.met is False
