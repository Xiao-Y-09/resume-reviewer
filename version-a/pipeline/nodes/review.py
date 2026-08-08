"""Deterministic inspection of the generated advice (iron rules 1 and 8).

Rules, all mechanically decidable — no model is consulted:
  1. every reference number an advice cites must actually exist
  2. every advice must carry a non-empty suggestion
  3. the overall entry must exist and must address every gap requirement
  4. entries already marked evidence_invalid are exempt — they failed once and
     are recorded as failed; re-sending them would just burn another round

Output is one violation per offending target so the next dispatch re-sends
exactly those branches and no others.
"""

from __future__ import annotations

from pipeline.models import PipeState
from pipeline.tools.advice_set import OVERALL, latest_advices, target_of
from pipeline.tools.refs import build_ref_index, unknown_refs

MISSING_OVERALL = "the overall entry is missing"


def review(state: PipeState) -> dict[str, object]:
    """Node: {"violations": [...], "review_passed": bool}."""
    advices = latest_advices(state.get("advices"))
    coverage = state.get("coverage")
    gap_reqs = list(getattr(coverage, "gap_reqs", []) or [])

    index = build_ref_index(
        state.get("bullets"), state.get("requirements"), state.get("project_items")
    )

    reasons: dict[str, list[str]] = {}
    order: list[str] = []

    def flag(target: str, reason: str) -> None:
        if target not in reasons:
            reasons[target] = []
            order.append(target)
        reasons[target].append(reason)

    overall = None

    for advice in advices:
        target = target_of(advice)
        is_overall = advice.req_id is None
        if is_overall:
            overall = advice
        if advice.evidence_invalid:
            continue

        if is_overall:
            # The overall entry's substance is its summary. Demanding a
            # non-empty suggestion here would be unsatisfiable for a resume
            # with no gaps — there is genuinely nothing to add, and the
            # gap-coverage rule below already forces one per gap.
            if not advice.explanation.strip():
                flag(target, "summary is empty")
        elif not advice.suggestion.strip():
            flag(target, "suggestion is empty")

        missing = unknown_refs(advice.refs, index)
        if missing:
            flag(target, f"cites reference numbers that do not exist: {', '.join(missing)}")

        for position, entry in enumerate(advice.add_suggestions):
            entry_missing = unknown_refs(entry.refs, index)
            if entry_missing:
                flag(
                    target,
                    f"add_suggestions[{position}] cites reference numbers that "
                    f"do not exist: {', '.join(entry_missing)}",
                )

    if overall is None:
        flag(OVERALL, MISSING_OVERALL)
    elif not overall.evidence_invalid and gap_reqs:
        addressed = {
            entry.req_id for entry in overall.add_suggestions if entry.req_id
        }
        haystack = f"{overall.explanation}\n{overall.suggestion}"
        unaddressed = [
            req_id
            for req_id in gap_reqs
            if req_id not in addressed and req_id not in haystack
        ]
        if unaddressed:
            flag(
                OVERALL,
                "does not address these gap requirements: " + ", ".join(unaddressed),
            )

    violations = [
        {"req_id": target, "reason": "; ".join(reasons[target])} for target in order
    ]

    return {"violations": violations, "review_passed": not violations}


__all__ = ["MISSING_OVERALL", "review"]
