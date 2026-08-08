"""Hard-requirement checklist. Deterministically assembled (iron rule 1).

One row per hard requirement. `met` is copied straight from the score — this
file decides nothing, it only explains. The evidence string is built by string
formatting, never generated, so it can always be traced back to either a
literal keyword hit or a named bullet and its similarity.
"""

from __future__ import annotations

from pipeline.models import HardCheckItem, PipeState
from pipeline.tools.similarity import keyword_hits

NO_EVIDENCE = "简历中未找到可比对内容"


def check_hard(state: PipeState) -> dict[str, list[HardCheckItem]]:
    """Node: {"hard_checklist": [...]}. Nice-to-have requirements are excluded."""
    bullets = state.get("bullets") or []
    requirements = state.get("requirements") or []
    item_scores = state.get("item_scores") or []

    by_req = {item.req_id: item for item in item_scores}
    bullet_text = {bullet.id: bullet.text for bullet in bullets}
    resume_blob = " ".join(bullet.text for bullet in bullets)

    checklist: list[HardCheckItem] = []
    for requirement in requirements:
        if requirement.weight != "hard":
            continue

        item = by_req.get(requirement.id)
        hits = keyword_hits(requirement.keywords, resume_blob)

        if hits:
            evidence = "关键词命中:" + "、".join(hits)
        elif item is not None and item.best_bullet_id in bullet_text:
            evidence = f"最相近条目 {item.best_bullet_id}(相似度 {item.embed_score:.2f})"
        else:
            evidence = NO_EVIDENCE

        checklist.append(
            HardCheckItem(
                req_id=requirement.id,
                skill=requirement.skill,
                met=bool(item.hard_met) if item is not None else False,
                evidence=evidence,
            )
        )

    return {"hard_checklist": checklist}


__all__ = ["NO_EVIDENCE", "check_hard"]
