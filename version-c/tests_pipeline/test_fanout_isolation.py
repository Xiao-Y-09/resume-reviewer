"""Iron rule 7: one broken advise branch must not take the graph down."""

from __future__ import annotations

from pipeline.graph import RECURSION_LIMIT, build_advise_graph
from pipeline.tools.advice_set import latest_advices

from tests_pipeline.advise_helpers import (
    base_state,
    one_reply,
    overall_reply,
    which_requirement,
)


def _run(state):
    return build_advise_graph().invoke(state, {"recursion_limit": RECURSION_LIMIT})


def test_one_failing_branch_leaves_the_other_four_intact(chat_spy):
    state = base_state(n_reqs=5)

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R3":
            raise RuntimeError("model exploded on R3")
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    advices = {a.req_id: a for a in latest_advices(result["advices"])}

    assert set(advices) == {"R1", "R2", "R3", "R4", "R5", None}

    broken = advices["R3"]
    assert broken.evidence_invalid is True
    assert "generation failed" in broken.explanation
    assert "model exploded on R3" in broken.explanation

    for req_id in ("R1", "R2", "R4", "R5"):
        assert advices[req_id].evidence_invalid is False
        assert advices[req_id].suggestion


def test_failed_branch_is_exempt_from_review_so_the_graph_still_passes(chat_spy):
    """An already-failed branch is recorded, not re-litigated (rule 8)."""
    state = base_state(n_reqs=3)

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R2":
            raise RuntimeError("nope")
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)

    assert result["review_passed"] is True
    assert result["violations"] == []
    assert result["review_round"] == 0, "no rebound was needed"


def test_persistently_bad_json_degrades_instead_of_raising(chat_spy):
    state = base_state(n_reqs=2)

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R1":
            return "I'm afraid I can't do that."
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    advices = {a.req_id: a for a in latest_advices(result["advices"])}

    assert advices["R1"].evidence_invalid is True
    assert advices["R2"].evidence_invalid is False


def test_every_branch_failing_still_produces_a_result(chat_spy):
    state = base_state(n_reqs=3)
    chat_spy.handler = lambda _prompt: (_ for _ in ()).throw(RuntimeError("all down"))

    result = _run(state)
    advices = latest_advices(result["advices"])

    assert len(advices) == 4, "3 requirements + overall"
    assert all(a.evidence_invalid for a in advices)
    assert result["review_passed"] is True, "everything is exempt, nothing to re-send"


def test_a_branch_failure_does_not_lose_the_overall_entry(chat_spy):
    """A failed requirement branch must not be mistaken for the overall one."""
    state = base_state(n_reqs=2)

    def handler(prompt: str) -> str:
        if which_requirement(prompt) == "overall":
            return overall_reply()
        raise RuntimeError("branch down")

    chat_spy.handler = handler

    result = _run(state)
    overall = [a for a in latest_advices(result["advices"]) if a.req_id is None]

    assert len(overall) == 1
    assert overall[0].evidence_invalid is False
    assert overall[0].explanation == "A reasonable fit overall."
