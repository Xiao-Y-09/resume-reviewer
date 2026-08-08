"""Fan the advice work out, one branch per requirement plus one overall.

On the first pass every requirement is dispatched. On a review rebound only
the branches review actually rejected are re-sent, each carrying the reason it
was rejected — that precision is iron rule 8, and it is what keeps a second
round from costing another full sweep of model calls.
"""

from __future__ import annotations

from langgraph.types import Send

from pipeline.models import PipeState
from pipeline.tools.advice_set import OVERALL

ADVISE_ONE = "advise_one"
ADVISE_OVERALL = "advise_overall"


def prune_advices(state: PipeState) -> dict[str, int]:
    """Bookkeeping node that runs immediately before each dispatch.

    Counts the round. It cannot physically delete superseded advice entries —
    the `advices` channel reduces by concatenation — so staleness is resolved
    downstream by advice_set.latest_advices(), which keeps the newest entry per
    requirement. Same result, honest about the reducer.
    """
    review_round = state.get("review_round") or 0
    if state.get("violations"):
        return {"review_round": review_round + 1}
    return {"review_round": review_round}


def dispatch_advise(state: PipeState) -> list[Send]:
    """Conditional-edge function: the Send list for this round."""
    requirements = state.get("requirements") or []
    item_scores = {item.req_id: item for item in state.get("item_scores") or []}
    bullets = {bullet.id: bullet for bullet in state.get("bullets") or []}
    project_items = {item.id: item for item in state.get("project_items") or []}
    coverage = state.get("coverage")
    violations = state.get("violations") or []

    reasons = {
        str(violation.get("req_id")): str(violation.get("reason", ""))
        for violation in violations
    }
    is_rebound = bool(reasons)

    if is_rebound:
        targets = [req for req in requirements if req.id in reasons]
        include_overall = OVERALL in reasons
    else:
        targets = list(requirements)
        include_overall = True

    mining_by_req = {hint.req_id: hint for hint in (coverage.mining if coverage else [])}

    sends: list[Send] = []
    for requirement in targets:
        item = item_scores.get(requirement.id)
        best_bullet = (
            bullets.get(item.best_bullet_id) if item and item.best_bullet_id else None
        )
        hint = mining_by_req.get(requirement.id)
        sends.append(
            Send(
                ADVISE_ONE,
                {
                    "req": requirement,
                    "item_score": item,
                    "best_bullet": best_bullet,
                    "mining_hint": hint,
                    "project_item": project_items.get(hint.project_item_id) if hint else None,
                    "violation_reason": reasons.get(requirement.id),
                },
            )
        )

    if include_overall or not sends:
        sends.append(
            Send(
                ADVISE_OVERALL,
                {
                    "total_score": state.get("total_score") or 0.0,
                    "hard_checklist": state.get("hard_checklist") or [],
                    "coverage": coverage,
                    "requirements": requirements,
                    "project_items": list(project_items.values()),
                    # so B-numbers in the summary are grounded in text the
                    # branch was actually shown
                    "bullets": list(bullets.values()),
                    "violation_reason": reasons.get(OVERALL),
                },
            )
        )

    return sends


__all__ = ["ADVISE_ONE", "ADVISE_OVERALL", "dispatch_advise", "prune_advices"]
