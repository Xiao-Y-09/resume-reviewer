"""Collapse the accumulated advice list to one entry per target.

`PipeState.advices` fans in under an `operator.add` reducer, so a review
rebound *appends* the corrected branch rather than replacing the rejected one.
A reducer that concatenates cannot subtract, so the prune step cannot delete
the stale entry — instead the newest entry wins here, which is the same
observable result: exactly one advice per requirement, and it is the latest.

Both review and assemble read through this, so they always judge and render
the same set.
"""

from __future__ import annotations

from typing import Sequence

from pipeline.models import Advice

OVERALL = "overall"


def target_of(advice: Advice) -> str:
    """The key an advice competes on: its requirement id, or "overall"."""
    return advice.req_id or OVERALL


def latest_advices(advices: Sequence[Advice] | None) -> list[Advice]:
    """One advice per target, keeping the last occurrence, in first-seen order."""
    chosen: dict[str, Advice] = {}
    order: list[str] = []

    for advice in advices or []:
        key = target_of(advice)
        if key not in chosen:
            order.append(key)
        chosen[key] = advice

    return [chosen[key] for key in order]


def overall_advice(advices: Sequence[Advice] | None) -> Advice | None:
    for advice in latest_advices(advices):
        if advice.req_id is None:
            return advice
    return None


__all__ = ["OVERALL", "latest_advices", "overall_advice", "target_of"]
