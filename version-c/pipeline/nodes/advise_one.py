"""Explain and advise on one requirement.

Two rules shape this node.

Iron rule 3 — the verdict is already decided by the score. The prompt is told
the conclusion and forbidden from overturning it, and structurally it cannot:
`Advice` has no verdict field, so there is nowhere for a dissenting opinion to
be recorded even if the model writes one in prose.

Iron rule 7 — this branch never raises. Any failure (bad JSON twice, transport
error, malformed payload) becomes an `evidence_invalid` advice so the other
branches and the graph as a whole still complete.
"""

from __future__ import annotations

from typing import Any

from pipeline.models import Advice
from pipeline.tools.json_io import chat_json
from pipeline.tools.refs import is_ref_shaped

_PROMPT = """You are advising a candidate on ONE requirement from a job description.

REQUIREMENT {req_id} [{weight}]: {skill}
Keywords: {keywords}

SCORING RESULT — ALREADY DECIDED, NOT YOURS TO CHANGE:
  keyword match {keyword_score} | similarity {embed_score} | combined {combined}
  VERDICT: {verdict_word}

This verdict was computed deterministically. Do NOT argue with it, do NOT say
the candidate actually does or does not meet it. Your job is only to explain
why the resume reads this way and what to do about it.
{best_bullet_block}{project_block}{violation_block}
OUTPUT — a single JSON object, no prose and no markdown fences:
{{"req_id": "{req_id}",
  "explanation": "<2-3 sentences on why the resume scored this way>",
  "suggestion": "<one concrete, actionable change to the resume>",
  "refs": ["{ref_example}"]}}

"refs" must contain ONLY these reference numbers: {allowed_refs}
Never paste resume text into refs, and never cite a number that is not in that
list — you have not been shown what it refers to.
"""

_GOOD = "GOOD — the resume already supports this requirement"
_BAD = "BAD — the resume does not yet support this requirement"


def _validate(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")

    explanation = str(data.get("explanation", "")).strip()
    suggestion = str(data.get("suggestion", "")).strip()
    if not suggestion:
        raise ValueError("'suggestion' must not be empty")

    raw_refs = data.get("refs") or []
    if not isinstance(raw_refs, list):
        raise ValueError("'refs' must be an array of reference numbers")

    refs: list[str] = []
    for ref in raw_refs:
        text = str(ref).strip()
        if not is_ref_shaped(text):
            raise ValueError(
                f"ref {text!r} is not a reference number; use B3 / R2 / P1 style only"
            )
        if text not in refs:
            refs.append(text)

    return {"explanation": explanation, "suggestion": suggestion, "refs": refs}


def _build_prompt(branch: dict[str, Any]) -> str:
    requirement = branch["req"]
    item = branch.get("item_score")
    best_bullet = branch.get("best_bullet")
    project_item = branch.get("project_item")
    hint = branch.get("mining_hint")
    violation_reason = branch.get("violation_reason")

    verdict = getattr(item, "verdict", "bad")

    # Only what this branch is actually shown may be cited.
    allowed: list[str] = [requirement.id]

    best_bullet_block = ""
    ref_example = requirement.id
    if best_bullet is not None:
        best_bullet_block = (
            f"\nCLOSEST RESUME BULLET {best_bullet.id}:\n"
            f"  \"{best_bullet.text}\"\n"
        )
        ref_example = best_bullet.id
        allowed.insert(0, best_bullet.id)

    project_block = ""
    if project_item is not None:
        allowed.append(project_item.id)
        matched = ", ".join(getattr(hint, "matched_keywords", []) or [])
        project_block = (
            f"\nUNUSED PROJECT {project_item.id} that appears to cover this "
            f"requirement (it is in the project write-up but NOT on the resume):\n"
            f"  {project_item.name}: {project_item.description}\n"
            + (f"  matched keywords: {matched}\n" if matched else "")
            + "  Recommend putting this on the resume, and cite it as "
            f"{project_item.id}.\n"
        )

    violation_block = ""
    if violation_reason:
        violation_block = (
            f"\nYOUR PREVIOUS ANSWER WAS REJECTED: {violation_reason}\n"
            "Fix exactly that problem in this answer.\n"
        )

    return _PROMPT.format(
        req_id=requirement.id,
        weight=requirement.weight,
        skill=requirement.skill,
        keywords=", ".join(requirement.keywords) or "(none)",
        keyword_score=getattr(item, "keyword_score", 0.0),
        embed_score=getattr(item, "embed_score", 0.0),
        combined=getattr(item, "combined", 0.0),
        verdict_word=_GOOD if verdict == "good" else _BAD,
        best_bullet_block=best_bullet_block,
        project_block=project_block,
        violation_block=violation_block,
        ref_example=ref_example,
        allowed_refs=", ".join(allowed),
    )


UNKNOWN_REQ_ID = "UNKNOWN"


def advise_one(branch: dict[str, Any]) -> dict[str, list[Advice]]:
    """Branch node: {"advices": [Advice]}. Never raises (iron rule 7)."""
    # Resolved before the try block: req_id=None is reserved for the overall
    # branch, so a failure here must never borrow that identity.
    req_id = getattr(branch.get("req"), "id", None) or UNKNOWN_REQ_ID

    try:
        result = chat_json(_build_prompt(branch), validate=_validate)
        return {
            "advices": [
                Advice(
                    req_id=req_id,
                    explanation=result["explanation"],
                    suggestion=result["suggestion"],
                    refs=result["refs"],
                )
            ]
        }
    except Exception as exc:  # noqa: BLE001 - isolation is the point
        return {
            "advices": [
                Advice(
                    req_id=req_id,
                    evidence_invalid=True,
                    explanation=f"generation failed: {exc}",
                    suggestion="",
                )
            ]
        }


__all__ = ["advise_one"]
