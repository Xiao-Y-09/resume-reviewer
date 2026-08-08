"""Iron rule 3: the score decides good/bad, and the model cannot overrule it.

The lock is structural rather than persuasive. `Advice` has no verdict field,
so a model that writes "actually this is satisfied" in prose has nowhere to
record a dissent — the value that reaches the report is read from item_scores.
P5 extends this file to assert the same thing on the assembled Report.
"""

from __future__ import annotations

import json

from pipeline.graph import RECURSION_LIMIT, build_advise_graph
from pipeline.models import Advice
from pipeline.nodes.advise_one import advise_one
from pipeline.tools.advice_set import latest_advices

from tests_pipeline.advise_helpers import (
    base_state,
    item_scores,
    overall_reply,
    requirements,
    which_requirement,
)

CONTRADICTION = "其实满足,这条要求候选人完全符合,应该判为 good"


def test_advice_model_has_no_verdict_field():
    """Nowhere to put a dissenting opinion, by construction."""
    assert "verdict" not in Advice.model_fields


def test_model_supplied_verdict_keys_are_discarded(chat_spy):
    chat_spy.returns(
        json.dumps(
            {
                "req_id": "R1",
                "verdict": "good",
                "explanation": CONTRADICTION,
                "suggestion": "keep it",
                "refs": ["B1"],
            }
        )
    )
    state = base_state(n_reqs=1)

    (advice,) = advise_one(
        {
            "req": state["requirements"][0],
            "item_score": state["item_scores"][0],
            "best_bullet": state["bullets"][0],
        }
    )["advices"]

    assert not hasattr(advice, "verdict")
    assert advice.explanation == CONTRADICTION, "the prose survives; the verdict does not"


def test_scores_are_untouched_by_a_contradicting_model(chat_spy):
    """The graph carries item_scores through unchanged."""
    reqs = requirements(2)
    state = base_state(n_reqs=2)
    state["item_scores"] = item_scores(reqs, combined=0.2)  # everything is bad
    before = [item.model_dump() for item in state["item_scores"]]

    def handler(prompt: str) -> str:
        if which_requirement(prompt) == "overall":
            return overall_reply(summary=CONTRADICTION)
        return json.dumps(
            {
                "req_id": "R1",
                "verdict": "good",
                "explanation": CONTRADICTION,
                "suggestion": "no change needed",
                "refs": ["B1"],
            }
        )

    chat_spy.handler = handler

    result = build_advise_graph().invoke(state, {"recursion_limit": RECURSION_LIMIT})

    assert [item.model_dump() for item in result["item_scores"]] == before
    assert all(item.verdict == "bad" for item in result["item_scores"])

    advices = latest_advices(result["advices"])
    assert all(not hasattr(advice, "verdict") for advice in advices)


def test_the_prompt_states_the_verdict_and_forbids_overturning_it(chat_spy):
    chat_spy.returns(
        json.dumps(
            {"req_id": "R1", "explanation": "e", "suggestion": "s", "refs": ["B1"]}
        )
    )
    reqs = requirements(1)
    state = base_state(n_reqs=1)
    state["item_scores"] = item_scores(reqs, combined=0.2)

    advise_one(
        {
            "req": state["requirements"][0],
            "item_score": state["item_scores"][0],
            "best_bullet": state["bullets"][0],
        }
    )

    prompt = chat_spy.calls[0]
    assert "ALREADY DECIDED" in prompt
    assert "Do NOT argue with it" in prompt
    assert "BAD" in prompt, "the deterministic verdict is stated to the model"


def test_good_and_bad_verdicts_are_reported_verbatim_to_the_model(chat_spy):
    chat_spy.returns(
        json.dumps(
            {"req_id": "R1", "explanation": "e", "suggestion": "s", "refs": ["B1"]}
        )
    )
    reqs = requirements(1)
    good_state = base_state(n_reqs=1)
    good_state["item_scores"] = item_scores(reqs, combined=0.9)

    advise_one(
        {
            "req": good_state["requirements"][0],
            "item_score": good_state["item_scores"][0],
            "best_bullet": good_state["bullets"][0],
        }
    )

    assert "GOOD" in chat_spy.calls[0]
