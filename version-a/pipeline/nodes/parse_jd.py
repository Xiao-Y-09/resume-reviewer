"""JD text -> JDRequirement list.

Weight is decided by the language of obligation, not by how important the
requirement sounds: mandatory phrasing is "hard", preference phrasing is
"nice", and anything genuinely ambiguous falls back to "nice" so we never
overstate what a candidate is missing.

The result is cached by sha256 of the JD text (iron rule 9), like the resume
and project parses. Requirement extraction is the one remaining model call
upstream of scoring, so caching it is what makes a re-run of the same JD
land on the same score instead of re-rolling the requirement set.
"""

from __future__ import annotations

from typing import Any

from pipeline.models import JDRequirement, PipeState
from pipeline.tools import parse_store
from pipeline.tools.cache import cache_key
from pipeline.tools.json_io import chat_json

_KIND = "jd"
_MIN_KEYWORDS = 2

_PROMPT = """Extract the hiring requirements from this job description.

For each distinct requirement produce:
- "skill": a short name for what is required (e.g. "Python", "distributed systems")
- "weight": "hard" or "nice"
- "keywords": at least {min_keywords} lowercase search terms that would appear in a
  resume of someone who has this skill. Include the obvious synonyms, spellings and
  abbreviations (e.g. for Kubernetes: ["kubernetes", "k8s"]).

WEIGHT RULES:
- "hard"  -> the JD uses mandatory language: 必须 / 要求 / 须具备 / required / must /
             minimum / at least N years
- "nice"  -> the JD uses preference language: 加分 / 优先 / nice to have / preferred /
             bonus / a plus
- If you cannot tell, use "nice". Never guess "hard".

Merge duplicates. Skip company boilerplate, benefits, and equal-opportunity text.

Return ONLY a JSON array, no prose and no markdown fences:
[{"skill": "Python", "weight": "hard", "keywords": ["python", "py"]}]

JOB DESCRIPTION:
{jd_raw}
"""


def _validate(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        for field in ("requirements", "items", "result"):
            if isinstance(data.get(field), list):
                data = data[field]
                break
    if not isinstance(data, list) or not data:
        raise ValueError("expected a non-empty JSON array of requirements")

    cleaned: list[dict[str, Any]] = []
    for index, raw in enumerate(data):
        if not isinstance(raw, dict):
            raise ValueError(f"requirement #{index} is not an object")

        skill = str(raw.get("skill", "")).strip()
        weight = str(raw.get("weight", "")).strip().lower()
        keywords_raw = raw.get("keywords") or []

        if not skill:
            raise ValueError(f"requirement #{index} has empty skill")
        if weight not in ("hard", "nice"):
            raise ValueError(
                f"requirement #{index} has weight {weight!r}; must be 'hard' or 'nice'"
            )
        if not isinstance(keywords_raw, list):
            raise ValueError(f"requirement #{index} keywords must be an array")

        keywords: list[str] = []
        for keyword in keywords_raw:
            text = str(keyword).strip().lower()
            if text and text not in keywords:
                keywords.append(text)

        if len(keywords) < _MIN_KEYWORDS:
            raise ValueError(
                f"requirement #{index} ({skill!r}) has {len(keywords)} keyword(s); "
                f"at least {_MIN_KEYWORDS} distinct keywords are required"
            )

        cleaned.append({"skill": skill, "weight": weight, "keywords": keywords})
    return cleaned


def parse_jd(state: PipeState) -> dict[str, list[JDRequirement]]:
    """Node: {"requirements": [...]}."""
    jd_raw = (state.get("jd_raw") or "").strip()
    if not jd_raw:
        raise ValueError("jd_raw is empty; nothing to parse")

    task_id = state.get("task_id") or "_"
    key = cache_key(jd_raw)

    cached = parse_store.load_parsed(task_id, _KIND, key)
    if cached is not None:
        # Re-running the same JD reuses the same requirements, so the
        # deterministic layer downstream reproduces the same score.
        return {"requirements": [JDRequirement.model_validate(item) for item in cached]}

    prompt = _PROMPT.replace("{min_keywords}", str(_MIN_KEYWORDS)).replace("{jd_raw}", jd_raw)
    cleaned = chat_json(prompt, validate=_validate)

    requirements = [
        JDRequirement(
            id=f"R{i + 1}",
            skill=item["skill"],
            weight=item["weight"],
            keywords=item["keywords"],
        )
        for i, item in enumerate(cleaned)
    ]

    parse_store.save_parsed(task_id, _KIND, key, [r.model_dump() for r in requirements])
    return {"requirements": requirements}


__all__ = ["parse_jd"]
