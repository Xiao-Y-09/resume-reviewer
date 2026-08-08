"""Iron rule 2: advice cites reference numbers, and phantom ones are caught.

P4 covers the review side (a phantom number is a violation, and a corrected
rebound clears it). P5 extends this file with the assemble side: back-filling
each number to its original text, and degrading the entry when it cannot be.
"""

from __future__ import annotations

import json

from pipeline.graph import RECURSION_LIMIT, build_advise_graph
from pipeline.models import JDRequirement, ProjectItem, ResumeBullet
from pipeline.nodes.advise_one import advise_one
from pipeline.nodes.review import review
from pipeline.tools.advice_set import latest_advices
from pipeline.tools.refs import build_ref_index, is_ref_shaped, unknown_refs

from tests_pipeline.advise_helpers import (
    base_state,
    one_reply,
    overall_reply,
    which_requirement,
)


def _run(state):
    return build_advise_graph().invoke(state, {"recursion_limit": RECURSION_LIMIT})


# --------------------------------------------------------------------------
# the reference index itself
# --------------------------------------------------------------------------
def test_ref_index_maps_numbers_to_original_text():
    index = build_ref_index(
        [ResumeBullet(id="B1", section="skills", text="Python, Go")],
        [JDRequirement(id="R1", skill="Python", weight="hard", keywords=["python", "py"])],
        [ProjectItem(id="P1", name="Radar", description="A dashboard")],
    )

    assert index["B1"] == "Python, Go"
    assert "Python" in index["R1"] and "hard" in index["R1"]
    assert index["P1"] == "Radar: A dashboard"


def test_unknown_refs_reports_only_the_missing_ones():
    index = build_ref_index([ResumeBullet(id="B1", section="skills", text="Go")])
    assert unknown_refs(["B1", "B99", "P4"], index) == ["B99", "P4"]


def test_ref_shape_check_accepts_only_numbered_references():
    assert is_ref_shaped("B3") and is_ref_shaped("R12") and is_ref_shaped("P1")
    assert not is_ref_shaped("bullet 3")
    assert not is_ref_shaped("Built a Kafka pipeline")
    assert not is_ref_shaped("X1")


# --------------------------------------------------------------------------
# refs that do not exist
# --------------------------------------------------------------------------
def test_phantom_reference_is_a_review_violation(chat_spy):
    state = base_state(n_reqs=2)

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        return one_reply(target, refs=("B99",) if target == "R1" else ("B1",))

    chat_spy.handler = handler
    state["advices"] = []

    result = _run(state)
    # the branch never corrects itself, so the violation survives the budget
    assert result["review_passed"] is False
    assert [v["req_id"] for v in result["violations"]] == ["R1"]
    assert "B99" in result["violations"][0]["reason"]


def test_corrected_rebound_clears_the_violation(chat_spy):
    state = base_state(n_reqs=2)
    attempts = {"R1": 0}

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R1":
            attempts["R1"] += 1
            return one_reply("R1", refs=("B99",) if attempts["R1"] == 1 else ("B2",))
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)

    assert result["review_passed"] is True
    assert result["violations"] == []
    advices = {a.req_id: a for a in latest_advices(result["advices"])}
    assert advices["R1"].refs == ["B2"]


def test_review_accepts_references_to_every_kind(chat_spy):
    state = base_state(n_reqs=1, projects=True)

    def handler(prompt: str) -> str:
        if which_requirement(prompt) == "overall":
            return overall_reply()
        return one_reply("R1", refs=("B1", "R1", "P1"))

    chat_spy.handler = handler

    result = _run(state)
    assert result["review_passed"] is True


def test_advise_one_rejects_prose_in_refs_before_it_ever_reaches_review(chat_spy):
    """Pasting resume text instead of a number fails local validation."""
    chat_spy.returns(
        json.dumps(
            {
                "req_id": "R1",
                "explanation": "why",
                "suggestion": "do this",
                "refs": ["Built a Kafka ingestion pipeline"],
            }
        )
    )
    state = base_state(n_reqs=1)

    result = advise_one(
        {
            "req": state["requirements"][0],
            "item_score": state["item_scores"][0],
            "best_bullet": state["bullets"][0],
        }
    )
    (advice,) = result["advices"]

    assert advice.evidence_invalid is True
    assert "reference number" in advice.explanation


# --------------------------------------------------------------------------
# a branch may only cite what it was shown
# --------------------------------------------------------------------------
def test_advise_one_prompt_lists_exactly_the_citable_numbers(chat_spy):
    chat_spy.returns(one_reply("R1"))
    state = base_state(n_reqs=1, projects=True)

    advise_one(
        {
            "req": state["requirements"][0],
            "item_score": state["item_scores"][0],
            "best_bullet": state["bullets"][0],
            "mining_hint": None,
            "project_item": state["project_items"][0],
        }
    )

    prompt = chat_spy.calls[0]
    assert "ONLY these reference numbers: B1, R1, P1" in prompt


def test_advise_one_without_a_project_does_not_offer_a_p_number(chat_spy):
    chat_spy.returns(one_reply("R1"))
    state = base_state(n_reqs=1)

    advise_one(
        {
            "req": state["requirements"][0],
            "item_score": state["item_scores"][0],
            "best_bullet": state["bullets"][0],
        }
    )

    prompt = chat_spy.calls[0]
    assert "ONLY these reference numbers: B1, R1" in prompt
    assert "P1" not in prompt, "nothing may hint at a project that was not supplied"


def test_advise_overall_prompt_shows_every_citable_item_with_its_text(chat_spy):
    """Without this the model guesses P-numbers it was never shown."""
    from pipeline.nodes.advise_overall import advise_overall

    chat_spy.returns(overall_reply())
    state = base_state(n_reqs=2, projects=True)

    advise_overall(
        {
            "total_score": 70.0,
            "hard_checklist": [],
            "coverage": state["coverage"],
            "requirements": state["requirements"],
            "project_items": state["project_items"],
            "bullets": state["bullets"],
        }
    )

    prompt = chat_spy.calls[0]
    assert "CITABLE ITEMS" in prompt
    assert "P1: Radar" in prompt, "the project's text, not just its number"
    assert "B1: " in prompt and "R1: " in prompt


def test_advise_overall_without_projects_shows_no_p_number(chat_spy):
    from pipeline.nodes.advise_overall import advise_overall

    chat_spy.returns(overall_reply())
    state = base_state(n_reqs=2)

    advise_overall(
        {
            "total_score": 70.0,
            "hard_checklist": [],
            "coverage": state["coverage"],
            "requirements": state["requirements"],
            "project_items": [],
            "bullets": state["bullets"],
        }
    )

    assert "P1" not in chat_spy.calls[0]


# --------------------------------------------------------------------------
# review used directly
# --------------------------------------------------------------------------
def test_review_exempts_an_already_failed_entry():
    from pipeline.models import Advice

    state = base_state(n_reqs=1)
    state["advices"] = [
        Advice(req_id="R1", evidence_invalid=True, explanation="generation failed: x"),
        Advice(req_id=None, explanation="summary", suggestion=""),
    ]

    result = review(state)
    assert result["review_passed"] is True


def test_review_flags_a_missing_overall():
    from pipeline.models import Advice

    state = base_state(n_reqs=1)
    state["advices"] = [Advice(req_id="R1", explanation="e", suggestion="s")]

    result = review(state)
    assert result["review_passed"] is False
    assert result["violations"][0]["req_id"] == "overall"
