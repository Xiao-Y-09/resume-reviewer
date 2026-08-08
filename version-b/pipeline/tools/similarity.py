"""Deterministic matching math shared by scoring and coverage.

Pure functions over text and vectors — no model calls, no state. Both the
scorer (requirement vs resume bullets) and coverage's project mining
(requirement vs project items) run the identical formula through here, which
is what makes "same matching" in mechanism B literally the same code.
"""

from __future__ import annotations

import re
from functools import lru_cache
from math import sqrt
from typing import Iterable, Sequence

# how many decimals reported scores carry; see score_precision note in scorer
PRECISION = 6


@lru_cache(maxsize=4096)
def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    """Case-insensitive match that must begin at a word start.

    Still a substring match — "postgres" deliberately matches "PostgreSQL",
    and "k8s" matches "k8s." — but it may not begin in the middle of a word.
    Without the anchor, short keywords a model likes to invent as
    "abbreviations" produce nonsense hits: "dl" inside "handling" and "rs"
    inside "quarters" were enough to mark deep learning and recommendation
    systems as MET on a resume containing neither."""
    return re.compile(r"(?<![0-9A-Za-z])" + re.escape(keyword), re.IGNORECASE)


def requirement_text(skill: str, keywords: Sequence[str]) -> str:
    """The text a requirement is embedded as: skill plus its keywords."""
    return f"{skill} {' '.join(keywords)}".strip()


def keyword_hits(keywords: Iterable[str], haystack: str) -> list[str]:
    """Case-insensitive hits anchored to a word start, in keyword order."""
    hits: list[str] = []
    for keyword in keywords:
        text = str(keyword).strip().lower()
        if text and text not in hits and _keyword_pattern(text).search(haystack):
            hits.append(text)
    return hits


def keyword_score(keywords: Sequence[str], haystack: str) -> float:
    """hits / len(keywords); an empty keyword list scores 0."""
    if not keywords:
        return 0.0
    return round(len(keyword_hits(keywords, haystack)) / len(keywords), PRECISION)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; a zero-length vector yields 0 rather than dividing by 0."""
    if not a or not b or len(a) != len(b):
        return 0.0

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y

    denominator = sqrt(norm_a) * sqrt(norm_b)
    if denominator == 0.0:
        return 0.0
    return round(dot / denominator, PRECISION)


def combine(keyword_component: float, embed_component: float) -> float:
    """The 50/50 blend used everywhere a requirement is matched."""
    return round(0.5 * keyword_component + 0.5 * embed_component, PRECISION)


__all__ = [
    "PRECISION",
    "combine",
    "cosine",
    "keyword_hits",
    "keyword_score",
    "requirement_text",
]
