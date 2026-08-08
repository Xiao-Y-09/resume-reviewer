"""Mechanism B — coverage statistics. Pure counting, no model (iron rule 1).

    gap_reqs   requirements no bullet manages to satisfy
    overloaded bullets chosen as best match by >= OVERLOAD_N requirements
               (one bullet carrying too much of the resume's weight)
    redundant  bullets no requirement chose and that sit below REDUNDANT_T
               against every requirement (they earn nothing for this JD)
    mining     for each gap, the best project-write-up item that would cover it

Mining feeds advice only. It never touches a score — a project the candidate
did not put on their resume cannot silently raise their fit.
"""

from __future__ import annotations

from collections import Counter

from pipeline.constants import (
    GOOD_THRESHOLD,
    MINE_THRESHOLD,
    OVERLOAD_N,
    REDUNDANT_T,
)
from pipeline.models import Coverage, MiningHint, PipeState
from pipeline.tools import cache
from pipeline.tools.similarity import (
    combine,
    cosine,
    keyword_hits,
    keyword_score,
    requirement_text,
)


def coverage(state: PipeState) -> dict[str, Coverage]:
    """Node: {"coverage": Coverage}."""
    bullets = state.get("bullets") or []
    requirements = state.get("requirements") or []
    item_scores = state.get("item_scores") or []
    project_items = state.get("project_items") or []

    # --- gaps: nothing in the resume clears the bar --------------------------
    gap_reqs = [
        item.req_id for item in item_scores if item.combined < GOOD_THRESHOLD
    ]

    # --- overloaded: one bullet is answering too many requirements -----------
    chosen_counts = Counter(
        item.best_bullet_id for item in item_scores if item.best_bullet_id
    )
    overloaded = [
        bullet.id for bullet in bullets if chosen_counts.get(bullet.id, 0) >= OVERLOAD_N
    ]

    # --- redundant: chosen by nobody and close to nothing --------------------
    requirement_vectors = {
        requirement.id: cache.cached_embed(
            requirement_text(requirement.skill, requirement.keywords)
        )
        for requirement in requirements
    }

    redundant: list[str] = []
    for bullet in bullets:
        if chosen_counts.get(bullet.id, 0):
            continue
        bullet_vector = cache.cached_embed(bullet.text)
        if all(
            cosine(vector, bullet_vector) < REDUNDANT_T
            for vector in requirement_vectors.values()
        ):
            redundant.append(bullet.id)

    # --- mining: can an off-resume project close a gap? ----------------------
    mining: list[MiningHint] = []
    if project_items:
        by_id = {requirement.id: requirement for requirement in requirements}

        for req_id in gap_reqs:
            requirement = by_id.get(req_id)
            if requirement is None:
                continue

            req_vector = requirement_vectors.get(requirement.id)
            best: tuple[float, MiningHint] | None = None

            for item in project_items:
                item_text = f"{item.name} {item.description}".strip()
                hits = keyword_hits(requirement.keywords, item_text)
                matched = combine(
                    keyword_score(requirement.keywords, item_text),
                    cosine(req_vector or [], cache.cached_embed(item_text)),
                )
                if matched >= MINE_THRESHOLD and (best is None or matched > best[0]):
                    best = (
                        matched,
                        MiningHint(
                            req_id=requirement.id,
                            project_item_id=item.id,
                            matched_keywords=hits,
                        ),
                    )

            if best is not None:
                mining.append(best[1])

    return {
        "coverage": Coverage(
            gap_reqs=gap_reqs,
            overloaded=overloaded,
            redundant=redundant,
            mining=mining,
        )
    }


__all__ = ["coverage"]
