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
# content-addressed caching (iron rule 9)
# --------------------------------------------------------------------------
def test_same_jd_text_parses_once(chat_spy):
    chat_spy.returns(json.dumps(VALID))
    state = {"task_id": "t1", "jd_id": "jd1", "jd_raw": "Backend engineer, Python required"}

    first = parse_jd(state)["requirements"]
    second = parse_jd(state)["requirements"]

    assert chat_spy.count == 1, "the second parse must reuse the stored artifact"
    assert [r.model_dump() for r in first] == [r.model_dump() for r in second]


def test_cache_survives_a_different_jd_id_in_the_same_task(chat_spy):
    """Addressing is by JD *content*, not by the slot it was submitted in."""
    chat_spy.returns(json.dumps(VALID))
    text = "Backend engineer, Python required"

    parse_jd({"task_id": "t1", "jd_id": "jd1", "jd_raw": text})
    parse_jd({"task_id": "t1", "jd_id": "jd7", "jd_raw": text})

    assert chat_spy.count == 1


def test_surrounding_whitespace_does_not_defeat_the_cache(chat_spy):
    chat_spy.returns(json.dumps(VALID))
    text = "Backend engineer, Python required"

    parse_jd({"task_id": "t1", "jd_id": "jd1", "jd_raw": text})
    parse_jd({"task_id": "t1", "jd_id": "jd2", "jd_raw": f"\n  {text}  \n"})

    assert chat_spy.count == 1


def test_different_jd_text_parses_again(chat_spy):
    chat_spy.returns(json.dumps(VALID))

    parse_jd({"task_id": "t1", "jd_id": "jd1", "jd_raw": "Backend engineer"})
    parse_jd({"task_id": "t1", "jd_id": "jd2", "jd_raw": "Data engineer"})

    assert chat_spy.count == 2


def test_another_task_does_not_share_the_artifact(chat_spy):
    """Tasks stay the isolation unit, as for the resume and project parses."""
    chat_spy.returns(json.dumps(VALID))
    text = "Backend engineer, Python required"

    parse_jd({"task_id": "t1", "jd_id": "jd1", "jd_raw": text})
    parse_jd({"task_id": "t2", "jd_id": "jd1", "jd_raw": text})

    assert chat_spy.count == 2


def test_cached_requirements_are_schema_valid(chat_spy):
    """What comes back from disk is rebuilt through the model, not trusted raw."""
    chat_spy.returns(json.dumps(VALID))
    state = {"task_id": "t1", "jd_id": "jd1", "jd_raw": "Backend engineer"}

    parse_jd(state)
    (r1, r2) = parse_jd(state)["requirements"]

    assert r1.id == "R1" and r1.weight == "hard"
    assert r2.id == "R2" and r2.keywords == ["kubernetes", "k8s"]


# --------------------------------------------------------------------------
# live
# --------------------------------------------------------------------------
@pytest.mark.live
def test_three_consecutive_runs_are_all_legal(real_jd_text):
    """Three runs in a row must every time produce a schema-legal result.

    Each run gets its own task_id on purpose. The parse is cached per task by
    JD content, so reusing one task would serve runs 2 and 3 from disk and
    quietly reduce this to a single model call — the opposite of what it is
    here to check."""
    for run in range(3):
        requirements = parse_jd(
            {"task_id": f"live-jd-run{run}", "jd_id": "jd1", "jd_raw": real_jd_text}
        )["requirements"]

        assert requirements, f"run {run} produced no requirements"
        for req in requirements:
            assert req.weight in ("hard", "nice"), f"run {run}: {req.weight}"
            assert len(req.keywords) >= 2, f"run {run}: {req.id} has {req.keywords}"
            assert req.skill.strip()
            assert req.id.startswith("R")
