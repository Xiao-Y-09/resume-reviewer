"""Reference-number bookkeeping for iron rule 2.

The advice layer may only emit reference numbers (B3, R2, P1). This module
owns the one mapping from a number to the original text, so "does this
reference exist" (review) and "what did it point at" (assemble) can never
disagree — they read the same index.
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

from pipeline.models import JDRequirement, ProjectItem, ResumeBullet

REF_PATTERN = re.compile(r"^[BRP][0-9]+$")


def is_ref_shaped(ref: str) -> bool:
    """True for B12 / R3 / P1, regardless of whether it exists."""
    return bool(REF_PATTERN.match(str(ref).strip()))


def build_ref_index(
    bullets: Sequence[ResumeBullet] | None = None,
    requirements: Sequence[JDRequirement] | None = None,
    project_items: Sequence[ProjectItem] | None = None,
) -> dict[str, str]:
    """ref -> original text, for every referenceable item in play."""
    index: dict[str, str] = {}

    for bullet in bullets or []:
        index[bullet.id] = bullet.text
    for requirement in requirements or []:
        keywords = ", ".join(requirement.keywords)
        index[requirement.id] = (
            f"{requirement.skill} [{requirement.weight}]"
            + (f" — {keywords}" if keywords else "")
        )
    for item in project_items or []:
        index[item.id] = f"{item.name}: {item.description}".strip(": ").strip()

    return index


def render_inventory(index: dict[str, str], *, limit: int = 160) -> str:
    """The citable items, one per line, for embedding in a prompt.

    A branch may only cite numbers it has actually been shown. Without this,
    a model will happily guess "P1" for a project it was never given — the
    number resolves to real text at back-fill time, producing evidence that
    looks sourced but was never actually consulted."""
    lines = []
    for ref, text in index.items():
        flat = " ".join(str(text).split())
        if len(flat) > limit:
            flat = flat[: limit - 1].rstrip() + "…"
        lines.append(f"  {ref}: {flat}")
    return "\n".join(lines)


def unknown_refs(refs: Iterable[str], index: dict[str, str]) -> list[str]:
    """Which of these reference numbers point at nothing."""
    missing: list[str] = []
    for ref in refs or []:
        text = str(ref).strip()
        if text not in index and text not in missing:
            missing.append(text)
    return missing


__all__ = [
    "REF_PATTERN",
    "build_ref_index",
    "is_ref_shaped",
    "render_inventory",
    "unknown_refs",
]
