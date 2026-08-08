"""Mechanism A — requirement scoring. Fully deterministic (iron rule 1).

    keyword_score = hits / len(keywords)          over the whole resume text
    embed_score   = max over bullets of cosine(requirement, bullet)
    combined      = 0.5 * keyword_score + 0.5 * embed_score
    verdict       = good when combined >= GOOD_THRESHOLD
    hard_met      = hard requirement with >=1 keyword hit, or embed >= HARD_MEET_THRESHOLD
    total_score   = sum(combined * weight) / sum(weight) * 100

No language model is consulted here, and none may be: the verdict this file
produces is what the advice layer is later *told*, never what it decides.

Scores are rounded to similarity.PRECISION before any threshold comparison,
so the same input always lands on the same side of a boundary.
"""

from __future__ import annotations

from pipeline.constants import (
    GOOD_THRESHOLD,
    HARD_MEET_THRESHOLD,
    WEIGHT_HARD,
    WEIGHT_NICE,
)
from pipeline.models import ItemScore, PipeState
from pipeline.tools import cache
from pipeline.tools.similarity import (
    PRECISION,
    combine,
    cosine,
    keyword_hits,
    keyword_score,
    requirement_text,
)


def weight_of(weight: str) -> float:
    return WEIGHT_HARD if weight == "hard" else WEIGHT_NICE


def score(state: PipeState) -> dict[str, object]:
    """Node: {"item_scores": [...], "total_score": float}."""
    bullets = state.get("bullets") or []
    requirements = state.get("requirements") or []

    resume_blob = " ".join(bullet.text for bullet in bullets)
    bullet_vectors = {bullet.id: cache.cached_embed(bullet.text) for bullet in bullets}

    item_scores: list[ItemScore] = []
    weighted_sum = 0.0
    weight_sum = 0.0

    for requirement in requirements:
        kw_hits = keyword_hits(requirement.keywords, resume_blob)
        kw_score = keyword_score(requirement.keywords, resume_blob)

        best_bullet_id: str | None = None
        best_embed = 0.0

        if bullets:
            req_vector = cache.cached_embed(
                requirement_text(requirement.skill, requirement.keywords)
            )
            for bullet in bullets:
                similarity = cosine(req_vector, bullet_vectors[bullet.id])
                if best_bullet_id is None or similarity > best_embed:
                    best_bullet_id = bullet.id
                    best_embed = similarity

        combined = combine(kw_score, best_embed)

        hard_met: bool | None = None
        if requirement.weight == "hard":
            hard_met = len(kw_hits) >= 1 or best_embed >= HARD_MEET_THRESHOLD

        item_scores.append(
            ItemScore(
                req_id=requirement.id,
                best_bullet_id=best_bullet_id,
                keyword_score=kw_score,
                embed_score=best_embed,
                combined=combined,
                verdict="good" if combined >= GOOD_THRESHOLD else "bad",
                hard_met=hard_met,
            )
        )

        weight = weight_of(requirement.weight)
        weighted_sum += combined * weight
        weight_sum += weight

    # no requirements at all -> defend against dividing by zero
    total_score = round(weighted_sum / weight_sum * 100, PRECISION) if weight_sum else 0.0

    return {"item_scores": item_scores, "total_score": total_score}


__all__ = ["score", "weight_of"]
