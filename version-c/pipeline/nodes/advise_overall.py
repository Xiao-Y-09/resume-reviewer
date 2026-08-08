"""The whole-resume summary branch, plus one "add this" proposal per gap.

Emits an Advice with req_id=None — the marker for the overall entry. Like
advise_one it never raises: a failure downgrades to an evidence_invalid
overall so the report still assembles (iron rule 7).
"""

from __future__ import annotations

from typing import Any

from pipeline.models import AddSuggestion, Advice
from pipeline.tools.json_io import chat_json
from pipeline.tools.refs import build_ref_index, is_ref_shaped, render_inventory

_PROMPT = """You are writing the overall verdict on how well a resume fits one job.

OVERALL FIT SCORE: {total_score} / 100

HARD REQUIREMENT CHECKLIST (already decided — do not re-judge):
{hard_block}
COVERAGE ANALYSIS (computed, not opinion):
  Gap requirements (nothing in the resume covers these): {gap_list}
  Overloaded bullets (one bullet answering too many requirements): {overloaded_list}
  Redundant bullets (earning nothing for this job): {redundant_list}
{inventory_block}{mining_block}{violation_block}
OUTPUT — a single JSON object, no prose and no markdown fences:
{{"summary": "<3-5 sentences: overall fit, main strengths, main risks>",
  "add_suggestions": [
    {{"req_id": "<gap requirement id>",
      "suggestion": "<a concrete bullet to add to the resume>",
      "refs": [{ref_example}]}}
  ],
  "refs": [{ref_example}]}}

You MUST include one entry in "add_suggestions" for EVERY gap requirement
listed above ({gap_list}) — one each, no more, no fewer.
"refs" may contain ONLY the reference numbers listed under CITABLE ITEMS above.
Never paste text into refs, and never cite a number that is not on that list —
you have not been shown what it refers to.
"""


def _validate(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")

    summary = str(data.get("summary", "")).strip()
    if not summary:
        raise ValueError("'summary' must not be empty")

    def clean_refs(raw: Any, where: str) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError(f"{where} 'refs' must be an array")
        refs: list[str] = []
        for ref in raw:
            text = str(ref).strip()
            if not is_ref_shaped(text):
                raise ValueError(
                    f"{where} ref {text!r} is not a reference number "
                    "(use B3 / R2 / P1 style only)"
                )
            if text not in refs:
                refs.append(text)
        return refs

    raw_adds = data.get("add_suggestions") or []
    if not isinstance(raw_adds, list):
        raise ValueError("'add_suggestions' must be an array")

    add_suggestions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_adds):
        if not isinstance(raw, dict):
            raise ValueError(f"add_suggestions[{index}] is not an object")
        suggestion = str(raw.get("suggestion", "")).strip()
        if not suggestion:
            raise ValueError(f"add_suggestions[{index}] has an empty suggestion")
        add_suggestions.append(
            {
                "req_id": str(raw.get("req_id", "")).strip() or None,
                "suggestion": suggestion,
                "refs": clean_refs(raw.get("refs"), f"add_suggestions[{index}]"),
            }
        )

    return {
        "summary": summary,
        "add_suggestions": add_suggestions,
        "refs": clean_refs(data.get("refs"), "top-level"),
    }


def _build_prompt(branch: dict[str, Any]) -> str:
    coverage = branch.get("coverage")
    requirements = branch.get("requirements") or []
    project_items = branch.get("project_items") or []
    hard_checklist = branch.get("hard_checklist") or []
    violation_reason = branch.get("violation_reason")

    gaps = list(getattr(coverage, "gap_reqs", []) or [])
    overloaded = list(getattr(coverage, "overloaded", []) or [])
    redundant = list(getattr(coverage, "redundant", []) or [])
    mining = list(getattr(coverage, "mining", []) or [])

    hard_block = (
        "\n".join(
            f"  {row.req_id} {row.skill}: {'MET' if row.met else 'NOT MET'} ({row.evidence})"
            for row in hard_checklist
        )
        or "  (no hard requirements)"
    )

    # Everything this branch is allowed to cite, with its text, so a P-number
    # is never guessed at.
    index = build_ref_index(branch.get("bullets"), requirements, project_items)
    inventory_block = "\nCITABLE ITEMS (cite these numbers, nothing else):\n" + (
        render_inventory(index) or "  (none)"
    )
    # even the worked example must only name a number that really exists
    first_ref = next(iter(index), None)
    ref_example = f'"{first_ref}"' if first_ref else ""

    mining_block = ""
    if mining and project_items:
        by_id = {item.id: item for item in project_items}
        lines = []
        for hint in mining:
            item = by_id.get(hint.project_item_id)
            if item is None:
                continue
            lines.append(
                f"  {hint.req_id} could be covered by {item.id} "
                f"({item.name}: {item.description})"
            )
        if lines:
            mining_block = (
                "\n\nPROJECTS NOT ON THE RESUME THAT WOULD CLOSE A GAP "
                "(cite them by their P-number):\n" + "\n".join(lines)
            )

    violation_block = ""
    if violation_reason:
        violation_block = (
            f"\n\nYOUR PREVIOUS ANSWER WAS REJECTED: {violation_reason}\n"
            "Fix exactly that problem in this answer."
        )

    return _PROMPT.format(
        total_score=branch.get("total_score", 0.0),
        hard_block=hard_block,
        gap_list=", ".join(gaps) or "(none)",
        overloaded_list=", ".join(overloaded) or "(none)",
        redundant_list=", ".join(redundant) or "(none)",
        inventory_block=inventory_block,
        ref_example=ref_example,
        mining_block=mining_block,
        violation_block=violation_block,
    )


def _suggestion_text(add_suggestions: list[dict[str, Any]]) -> str:
    """Flatten the per-gap proposals into the Advice.suggestion field.

    Each line is prefixed with its requirement id, which is also what makes
    review's gap-coverage check readable in the rendered report."""
    lines = []
    for entry in add_suggestions:
        prefix = f"{entry['req_id']}: " if entry.get("req_id") else ""
        lines.append(f"{prefix}{entry['suggestion']}")
    return "\n".join(lines)


def advise_overall(branch: dict[str, Any]) -> dict[str, list[Advice]]:
    """Branch node: {"advices": [Advice(req_id=None)]}. Never raises."""
    try:
        result = chat_json(_build_prompt(branch), validate=_validate)
        add_suggestions = [
            AddSuggestion(
                req_id=entry["req_id"], suggestion=entry["suggestion"], refs=entry["refs"]
            )
            for entry in result["add_suggestions"]
        ]
        return {
            "advices": [
                Advice(
                    req_id=None,
                    explanation=result["summary"],
                    suggestion=_suggestion_text(result["add_suggestions"]),
                    refs=result["refs"],
                    add_suggestions=add_suggestions,
                )
            ]
        }
    except Exception as exc:  # noqa: BLE001 - isolation is the point
        return {
            "advices": [
                Advice(
                    req_id=None,
                    evidence_invalid=True,
                    explanation=f"generation failed: {exc}",
                    suggestion="",
                )
            ]
        }


__all__ = ["advise_overall"]
