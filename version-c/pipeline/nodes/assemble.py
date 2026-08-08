"""Turn the accumulated state into a Report and write it to disk.

Two jobs, both of them iron rules.

Rule 2 — evidence back-fill. Advice carries only reference numbers; here each
number is resolved against the ref index to its original text. A number that
resolves to nothing marks that advice `evidence_invalid`, which the UI greys
out. Nothing is invented to fill the hole.

Rule 3 — the per-bullet view reports `verdict` from `item_scores`, never from
anything the advice layer said.
"""

from __future__ import annotations

from collections import defaultdict

from pipeline.models import (
    AddSuggestion,
    Advice,
    Coverage,
    Evidence,
    OverallSection,
    PerBulletAdvice,
    PipeState,
    RelatedAdvice,
    Report,
)
from pipeline.tools.advice_set import latest_advices
from pipeline.tools.refs import build_ref_index
from pipeline.tools.report_store import save_report


def _resolve(refs: list[str], index: dict[str, str]) -> tuple[list[Evidence], bool]:
    """Reference numbers -> Evidence. Returns (evidences, any_unresolved)."""
    evidences: list[Evidence] = []
    unresolved = False

    for ref in refs or []:
        key = str(ref).strip()
        text = index.get(key)
        if text is None:
            unresolved = True
            continue
        evidences.append(Evidence(ref=key, text=text))

    return evidences, unresolved


def _backfill(advice: Advice, index: dict[str, str]) -> Advice:
    """A copy of `advice` with evidence attached and invalidity recorded."""
    evidences, unresolved = _resolve(advice.refs, index)

    filled_adds: list[AddSuggestion] = []
    for entry in advice.add_suggestions:
        entry_evidences, entry_unresolved = _resolve(entry.refs, index)
        unresolved = unresolved or entry_unresolved
        filled_adds.append(entry.model_copy(update={"evidences": entry_evidences}))

    return advice.model_copy(
        update={
            "evidences": evidences,
            "add_suggestions": filled_adds,
            "evidence_invalid": advice.evidence_invalid or unresolved,
        }
    )


def assemble(state: PipeState) -> dict[str, Report]:
    """Node: {"report": Report}, also persisted to backend/output/reports/."""
    task_id = state.get("task_id") or "_"
    jd_id = state.get("jd_id") or "_"

    bullets = state.get("bullets") or []
    requirements = state.get("requirements") or []
    project_items = state.get("project_items") or []
    item_scores = state.get("item_scores") or []

    index = build_ref_index(bullets, requirements, project_items)
    advices = [_backfill(advice, index) for advice in latest_advices(state.get("advices"))]
    by_req = {advice.req_id: advice for advice in advices if advice.req_id is not None}

    # --- overall section ----------------------------------------------------
    overall_advice = next((a for a in advices if a.req_id is None), None)
    if overall_advice is None:
        overall = OverallSection()
    else:
        overall = OverallSection(
            summary=overall_advice.explanation,
            add_suggestions=overall_advice.add_suggestions,
            evidences=overall_advice.evidences,
            evidence_invalid=overall_advice.evidence_invalid,
        )

    # --- per-bullet view: reverse-group the scores by their best bullet ------
    grouped: dict[str, list] = defaultdict(list)
    for item in item_scores:
        if item.best_bullet_id:
            grouped[item.best_bullet_id].append(item)

    per_bullet: list[PerBulletAdvice] = []
    for bullet in bullets:
        related_items = grouped.get(bullet.id)
        if not related_items:
            continue

        related: list[RelatedAdvice] = []
        for item in related_items:
            advice = by_req.get(item.req_id)
            related.append(
                RelatedAdvice(
                    req_id=item.req_id,
                    # from the score, never from the advice (iron rule 3)
                    verdict=item.verdict,
                    suggestion=advice.suggestion if advice else "",
                    evidences=advice.evidences if advice else [],
                    evidence_invalid=advice.evidence_invalid if advice else True,
                )
            )

        per_bullet.append(
            PerBulletAdvice(bullet_id=bullet.id, bullet_text=bullet.text, related=related)
        )

    report = Report(
        jd_id=jd_id,
        total_score=state.get("total_score") or 0.0,
        hard_checklist=state.get("hard_checklist") or [],
        overall=overall,
        per_bullet=per_bullet,
        item_scores=item_scores,
        coverage=state.get("coverage") or Coverage(),
        review_passed=bool(state.get("review_passed", True)),
    )

    save_report(task_id, jd_id, report.model_dump())
    return {"report": report}


__all__ = ["assemble"]
