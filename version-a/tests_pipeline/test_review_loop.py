"""Iron rule 8: rebounds are precise and bounded.

Precise — a second round re-sends only the branches review rejected, proven by
counting model calls per branch rather than by inspecting the plan.
Bounded — a branch that never satisfies review costs exactly MAX_REVIEW_ROUNDS
rebounds, then the graph leaves with review_passed=False rather than looping.
"""

from __future__ import annotations

from collections import Counter

from pipeline.constants import MAX_REVIEW_ROUNDS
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


def _per_branch(chat_spy) -> Counter:
    return Counter(which_requirement(prompt) for prompt in chat_spy.calls)


def test_only_the_violating_branch_is_re_sent(chat_spy):
    """R2 cites a reference that does not exist; R1/R3 are untouched."""
    state = base_state(n_reqs=3)
    seen_r2 = {"count": 0}

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R2":
            seen_r2["count"] += 1
            # first attempt cites a phantom bullet, then it corrects itself
            if seen_r2["count"] == 1:
                return one_reply("R2", refs=("B99",))
            return one_reply("R2", refs=("B1",))
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    counts = _per_branch(chat_spy)

    assert counts["R1"] == 1, "a clean branch must not be re-sent"
    assert counts["R3"] == 1, "a clean branch must not be re-sent"
    assert counts["overall"] == 1, "the overall branch was not flagged"
    assert counts["R2"] == 2, "only the violating branch runs again"

    assert result["review_passed"] is True
    assert result["review_round"] == 1
    advices = {a.req_id: a for a in latest_advices(result["advices"])}
    assert advices["R2"].refs == ["B1"], "the corrected answer replaced the rejected one"


def test_rebound_prompt_carries_the_rejection_reason(chat_spy):
    state = base_state(n_reqs=2)
    attempts = {"R1": 0}

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R1":
            attempts["R1"] += 1
            return one_reply("R1", refs=("B99",) if attempts["R1"] == 1 else ("B1",))
        return one_reply(target)

    chat_spy.handler = handler
    _run(state)

    second_attempt = [
        prompt for prompt in chat_spy.calls if which_requirement(prompt) == "R1"
    ][1]
    assert "REJECTED" in second_attempt
    assert "B99" in second_attempt


def test_a_branch_that_never_satisfies_review_stops_after_the_round_budget(chat_spy):
    state = base_state(n_reqs=3)

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        if target == "R2":
            return one_reply("R2", refs=("B99",))  # always phantom
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    counts = _per_branch(chat_spy)

    assert result["review_round"] == MAX_REVIEW_ROUNDS
    assert result["review_passed"] is False
    assert result["violations"], "the unresolved violation is reported, not hidden"

    # one initial pass plus MAX_REVIEW_ROUNDS rebounds
    assert counts["R2"] == MAX_REVIEW_ROUNDS + 1
    assert counts["R1"] == 1
    assert counts["R3"] == 1
    assert counts["overall"] == 1


def test_overall_that_ignores_a_gap_is_rebounded_alone(chat_spy):
    state = base_state(n_reqs=3, gap_reqs=["R3"])
    attempts = {"overall": 0}

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            attempts["overall"] += 1
            if attempts["overall"] == 1:
                return overall_reply(gap_reqs=())  # silent about the gap
            return overall_reply(gap_reqs=("R3",))
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    counts = _per_branch(chat_spy)

    assert counts["overall"] == 2
    assert counts["R1"] == 1 and counts["R2"] == 1 and counts["R3"] == 1
    assert result["review_passed"] is True


def test_a_clean_first_pass_never_rebounds(chat_spy):
    state = base_state(n_reqs=4, gap_reqs=["R4"])

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply(gap_reqs=("R4",))
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)

    assert result["review_round"] == 0
    assert result["review_passed"] is True
    assert chat_spy.count == 5, "4 requirements + overall, once each"


def test_two_violating_branches_are_both_re_sent_and_no_others(chat_spy):
    state = base_state(n_reqs=4)
    attempts: Counter = Counter()

    def handler(prompt: str) -> str:
        target = which_requirement(prompt)
        if target == "overall":
            return overall_reply()
        attempts[target] += 1
        if target in ("R2", "R4") and attempts[target] == 1:
            return one_reply(target, refs=("B99",))
        return one_reply(target)

    chat_spy.handler = handler

    result = _run(state)
    counts = _per_branch(chat_spy)

    assert counts["R2"] == 2 and counts["R4"] == 2
    assert counts["R1"] == 1 and counts["R3"] == 1
    assert counts["overall"] == 1
    assert result["review_passed"] is True
