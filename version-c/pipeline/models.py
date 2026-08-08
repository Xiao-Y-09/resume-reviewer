"""Pydantic v2 models + the LangGraph state TypedDict for ResumeInsight.

Reference-number convention used across the whole pipeline:
    B{n} -> ResumeBullet   R{n} -> JDRequirement   P{n} -> ProjectItem

Iron rule 2 (evidence by reference number) relies on it: `advise` may only
emit these numbers, `assemble` back-fills the original text.
"""

from __future__ import annotations

import operator
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator

Weight = Literal["hard", "nice"]
Section = Literal["education", "experience", "projects", "skills"]
Verdict = Literal["good", "bad"]

_ALLOWED_WEIGHTS = ("hard", "nice")
_ALLOWED_SECTIONS = ("education", "experience", "projects", "skills")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Strict(BaseModel):
    """Base with validation on assignment so late mutation cannot smuggle in
    an illegal weight/section."""

    model_config = ConfigDict(validate_assignment=True, extra="forbid")


# --------------------------------------------------------------------------
# inputs
# --------------------------------------------------------------------------
class JDRequirement(_Strict):
    id: str
    skill: str
    weight: Weight
    keywords: list[str] = Field(default_factory=list)

    @field_validator("weight")
    @classmethod
    def _check_weight(cls, v: str) -> str:
        if v not in _ALLOWED_WEIGHTS:
            raise ValueError(f"weight must be one of {_ALLOWED_WEIGHTS}, got {v!r}")
        return v


class ResumeBullet(_Strict):
    id: str
    section: Section
    text: str

    @field_validator("section")
    @classmethod
    def _check_section(cls, v: str) -> str:
        if v not in _ALLOWED_SECTIONS:
            raise ValueError(f"section must be one of {_ALLOWED_SECTIONS}, got {v!r}")
        return v


class ProjectItem(_Strict):
    id: str
    name: str
    description: str


# --------------------------------------------------------------------------
# deterministic analysis (iron rule 1: produced without any LLM)
# --------------------------------------------------------------------------
class ItemScore(_Strict):
    req_id: str
    best_bullet_id: str | None = None
    keyword_score: float = 0.0
    embed_score: float = 0.0
    combined: float = 0.0
    verdict: Verdict = "bad"
    hard_met: bool | None = None


class MiningHint(_Strict):
    req_id: str
    project_item_id: str
    matched_keywords: list[str] = Field(default_factory=list)


class Coverage(_Strict):
    gap_reqs: list[str] = Field(default_factory=list)
    overloaded: list[str] = Field(default_factory=list)
    redundant: list[str] = Field(default_factory=list)
    mining: list[MiningHint] = Field(default_factory=list)


class HardCheckItem(_Strict):
    req_id: str
    skill: str
    met: bool
    evidence: str = ""


# --------------------------------------------------------------------------
# advice (LLM produced) + evidence back-fill
# --------------------------------------------------------------------------
class Evidence(_Strict):
    ref: str
    text: str


class AddSuggestion(_Strict):
    """One "new bullet you should add" proposal, targeted at a gap requirement.

    Carried on the overall branch only; keeps review's gap-coverage check
    structural instead of relying purely on substring matching."""

    req_id: str | None = None
    suggestion: str = ""
    refs: list[str] = Field(default_factory=list)
    evidences: list[Evidence] = Field(default_factory=list)


class Advice(_Strict):
    req_id: str | None = None  # None == the overall branch
    explanation: str = ""
    suggestion: str = ""
    refs: list[str] = Field(default_factory=list)
    evidence_invalid: bool = False
    # populated by the overall branch only
    add_suggestions: list[AddSuggestion] = Field(default_factory=list)
    # filled by assemble when back-filling refs -> original text
    evidences: list[Evidence] = Field(default_factory=list)


class RelatedAdvice(_Strict):
    req_id: str
    verdict: Verdict
    suggestion: str = ""
    evidences: list[Evidence] = Field(default_factory=list)
    evidence_invalid: bool = False


class PerBulletAdvice(_Strict):
    bullet_id: str
    bullet_text: str
    related: list[RelatedAdvice] = Field(default_factory=list)


class OverallSection(_Strict):
    summary: str = ""
    add_suggestions: list[AddSuggestion] = Field(default_factory=list)
    evidences: list[Evidence] = Field(default_factory=list)
    evidence_invalid: bool = False


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------
class Report(_Strict):
    jd_id: str
    total_score: float = 0.0
    hard_checklist: list[HardCheckItem] = Field(default_factory=list)
    overall: OverallSection = Field(default_factory=OverallSection)
    per_bullet: list[PerBulletAdvice] = Field(default_factory=list)
    item_scores: list[ItemScore] = Field(default_factory=list)
    coverage: Coverage = Field(default_factory=Coverage)
    review_passed: bool = True
    created_at: str = Field(default_factory=_utc_now_iso)


# --------------------------------------------------------------------------
# graph state
# --------------------------------------------------------------------------
class PipeState(TypedDict, total=False):
    task_id: str
    jd_id: str
    resume_path: str
    jd_raw: str
    projects_path: str | None

    bullets: list[ResumeBullet]
    requirements: list[JDRequirement]
    project_items: list[ProjectItem]

    item_scores: list[ItemScore]
    total_score: float
    coverage: Coverage
    hard_checklist: list[HardCheckItem]

    # fan-in from the parallel advise branches (iron rule 7)
    advices: Annotated[list[Advice], operator.add]

    violations: list[dict[str, Any]]
    review_round: int
    review_passed: bool
    report: Report


__all__ = [
    "Advice",
    "AddSuggestion",
    "Coverage",
    "Evidence",
    "HardCheckItem",
    "ItemScore",
    "JDRequirement",
    "MiningHint",
    "OverallSection",
    "PerBulletAdvice",
    "PipeState",
    "ProjectItem",
    "RelatedAdvice",
    "Report",
    "ResumeBullet",
    "Section",
    "Verdict",
    "Weight",
]
