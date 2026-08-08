"""P2: JD requirements — weight is constrained, keywords must be plural."""

from __future__ import annotations

import json

import pytest

from pipeline.nodes.parse_jd import parse_jd

VALID = [
    {"skill": "Python", "weight": "hard", "keywords": ["python", "py"]},
    {"skill": "Kubernetes", "weight": "nice", "keywords": ["kubernetes", "k8s"]},
]


def _state(jd="We need a backend engineer with strong Python."):
    return {"jd_id": "jd1", "jd_raw": jd}


def test_valid_requirements_are_numbered(chat_spy):
    chat_spy.returns(json.dumps(VALID))

    requirements = parse_jd(_state())["requirements"]

    assert [r.id for r in requirements] == ["R1", "R2"]
    assert requirements[0].weight == "hard"
    assert requirements[1].keywords == ["kubernetes", "k8s"]


def test_weight_out_of_range_is_rejected(chat_spy):
    chat_spy.returns(
        json.dumps([{"skill": "Python", "weight": "must", "keywords": ["python", "py"]}])
    )

    with pytest.raises(ValueError, match="weight"):
        parse_jd(_state())


def test_too_few_keywords_is_rejected(chat_spy):
    chat_spy.returns(
        json.dumps([{"skill": "Python", "weight": "hard", "keywords": ["python"]}])
    )

    with pytest.raises(ValueError, match="keyword"):
        parse_jd(_state())


def test_duplicate_keywords_do_not_count_twice(chat_spy):
    chat_spy.returns(
        json.dumps(
            [{"skill": "Python", "weight": "hard", "keywords": ["python", "Python", "PYTHON"]}]
        )
    )

    with pytest.raises(ValueError, match="keyword"):
        parse_jd(_state())


def test_keywords_are_lowercased_and_deduped(chat_spy):
    chat_spy.returns(
        json.dumps(
            [{"skill": "Go", "weight": "hard", "keywords": ["Go", "golang", "GOLANG"]}]
        )
    )

    requirements = parse_jd(_state())["requirements"]
    assert requirements[0].keywords == ["go", "golang"]


def test_empty_jd_raises(chat_spy):
    with pytest.raises(ValueError, match="empty"):
        parse_jd({"jd_id": "jd1", "jd_raw": "   "})
    assert chat_spy.count == 0


def test_object_wrapper_is_unwrapped(chat_spy):
    """Models often answer {"requirements": [...]} instead of a bare array."""
    chat_spy.returns(json.dumps({"requirements": VALID}))

    requirements = parse_jd(_state())["requirements"]
    assert len(requirements) == 2


# --------------------------------------------------------------------------
# live
# --------------------------------------------------------------------------
@pytest.mark.live
def test_three_consecutive_runs_are_all_legal(real_jd_text):
    """Three runs in a row must every time produce a schema-legal result."""
    for run in range(3):
        requirements = parse_jd({"jd_id": f"live-{run}", "jd_raw": real_jd_text})[
            "requirements"
        ]

        assert requirements, f"run {run} produced no requirements"
        for req in requirements:
            assert req.weight in ("hard", "nice"), f"run {run}: {req.weight}"
            assert len(req.keywords) >= 2, f"run {run}: {req.id} has {req.keywords}"
            assert req.skill.strip()
            assert req.id.startswith("R")
