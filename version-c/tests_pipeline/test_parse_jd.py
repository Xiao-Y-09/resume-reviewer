"""P2: JD requirements — weight is constrained, keywords must be plural."""

from __future__ import annotations

import json

import pytest

from pipeline.nodes.parse_jd import parse_jd
from pipeline.tools import parse_store
from pipeline.tools.cache import cache_key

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
# caching — the requirement set is a model opinion, so it has to be pinned
# for a score to be reproducible
# --------------------------------------------------------------------------
OTHER = [{"skill": "Rust", "weight": "nice", "keywords": ["rust", "cargo"]}]


def _task_state(jd, task_id="task-1", jd_id="jd1"):
    return {"task_id": task_id, "jd_id": jd_id, "jd_raw": jd}


def test_the_same_jd_text_is_parsed_once_per_task(chat_spy):
    jd = "We require strong Python and Kubernetes experience."
    chat_spy.returns(json.dumps(VALID), json.dumps(OTHER))

    first = parse_jd(_task_state(jd))["requirements"]
    assert chat_spy.count == 1

    second = parse_jd(_task_state(jd, jd_id="jd2"))["requirements"]

    assert chat_spy.count == 1, "the same JD text must not be re-parsed"
    assert [r.model_dump() for r in second] == [r.model_dump() for r in first]


def test_a_rerun_reproduces_the_requirement_set_verbatim(chat_spy):
    """The reproducibility this cache exists for.

    The scripted model answers differently the second time — as a real one
    would. A re-run of the same JD (a retry, or a JD requeued after its worker
    was killed) must still see the first answer, or `total_score` moves under
    it: the requirement set is the weighted denominator."""
    jd = "Must have Python. Kubernetes a plus."
    chat_spy.returns(json.dumps(VALID), json.dumps(OTHER))

    before = parse_jd(_task_state(jd))["requirements"]
    after = parse_jd(_task_state(jd))["requirements"]

    assert [(r.id, r.skill, r.weight, tuple(r.keywords)) for r in after] == [
        (r.id, r.skill, r.weight, tuple(r.keywords)) for r in before
    ]
    assert chat_spy.count == 1


def test_a_different_jd_in_the_same_task_is_parsed_separately(chat_spy):
    chat_spy.returns(json.dumps(VALID), json.dumps(OTHER))

    first = parse_jd(_task_state("Python required."))["requirements"]
    second = parse_jd(_task_state("Rust preferred.", jd_id="jd2"))["requirements"]

    assert chat_spy.count == 2
    assert [r.skill for r in first] == ["Python", "Kubernetes"]
    assert [r.skill for r in second] == ["Rust"]


def test_another_task_does_not_reuse_the_parse(chat_spy):
    """Tasks stay the isolation unit, exactly as for the resume."""
    jd = "Python required."
    chat_spy.returns(json.dumps(VALID), json.dumps(OTHER))

    parse_jd(_task_state(jd, task_id="task-1"))
    parse_jd(_task_state(jd, task_id="task-2"))

    assert chat_spy.count == 2


def test_whitespace_only_differences_still_hit(chat_spy):
    """The key is the stripped text the prompt actually carries."""
    chat_spy.returns(json.dumps(VALID), json.dumps(OTHER))

    parse_jd(_task_state("Python required."))
    parse_jd(_task_state("   Python required.\n\n"))

    assert chat_spy.count == 1


def test_the_artifact_lands_under_its_own_kind(chat_spy):
    """`jd_` files must not collide with `resume_` or `projects_` ones."""
    jd = "Python required."
    chat_spy.returns(json.dumps(VALID))

    parse_jd(_task_state(jd))

    stored = sorted(p.name for p in parse_store.parsed_dir("task-1").iterdir())
    assert stored == [f"jd_{cache_key(jd)[:12]}.json"]


# --------------------------------------------------------------------------
# live
# --------------------------------------------------------------------------
@pytest.mark.live
def test_three_consecutive_runs_are_all_legal(real_jd_text):
    """Three runs in a row must every time produce a schema-legal result.

    A distinct task_id per run on purpose: the parse cache is per task, and
    reusing one would make runs 2 and 3 read run 1's file instead of asking
    the model again — which is the opposite of what this test is for."""
    for run in range(3):
        requirements = parse_jd(
            {"task_id": f"live-run-{run}", "jd_id": f"live-{run}", "jd_raw": real_jd_text}
        )["requirements"]

        assert requirements, f"run {run} produced no requirements"
        for req in requirements:
            assert req.weight in ("hard", "nice"), f"run {run}: {req.weight}"
            assert len(req.keywords) >= 2, f"run {run}: {req.id} has {req.keywords}"
            assert req.skill.strip()
            assert req.id.startswith("R")
