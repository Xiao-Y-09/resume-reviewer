"""Shared builders for the P4/P5 advice tests."""

from __future__ import annotations

import json
import re

from pipeline.models import Coverage, ItemScore, JDRequirement, ProjectItem, ResumeBullet

REQ_IN_PROMPT = re.compile(r"REQUIREMENT (R\d+) \[")
OVERALL_MARKER = "overall verdict"


def bullets(count: int = 2) -> list[ResumeBullet]:
    texts = [
        "Built a Kafka ingestion pipeline handling 2M events per day",
        "Cut p99 latency from 800ms to 120ms with a Redis cache",
        "Led a migration of 40 services onto Kubernetes",
        "Designed a PostgreSQL schema for 15 million rows",
        "Mentored three junior engineers through on-call",
    ]
    return [
        ResumeBullet(id=f"B{i + 1}", section="experience", text=texts[i % len(texts)])
        for i in range(count)
    ]


def requirements(count: int = 3) -> list[JDRequirement]:
    skills = ["Python", "Kubernetes", "PostgreSQL", "Kafka", "Go"]
    return [
        JDRequirement(
            id=f"R{i + 1}",
            skill=skills[i % len(skills)],
            weight="hard" if i % 2 == 0 else "nice",
            keywords=[skills[i % len(skills)].lower(), f"kw{i + 1}"],
        )
        for i in range(count)
    ]


def item_scores(reqs, best_bullet_id: str = "B1", combined: float = 0.9) -> list[ItemScore]:
    return [
        ItemScore(
            req_id=req.id,
            best_bullet_id=best_bullet_id,
            keyword_score=combined,
            embed_score=combined,
            combined=combined,
            verdict="good" if combined >= 0.55 else "bad",
            hard_met=True if req.weight == "hard" else None,
        )
        for req in reqs
    ]


def base_state(n_reqs: int = 3, gap_reqs=None, projects=False) -> dict:
    reqs = requirements(n_reqs)
    project_items = (
        [ProjectItem(id="P1", name="Radar", description="A Kafka build dashboard")]
        if projects
        else []
    )
    return {
        "task_id": "t1",
        "jd_id": "jd1",
        "bullets": bullets(2),
        "requirements": reqs,
        "project_items": project_items,
        "item_scores": item_scores(reqs),
        "total_score": 72.0,
        "coverage": Coverage(gap_reqs=list(gap_reqs or [])),
        "hard_checklist": [],
    }


def which_requirement(prompt: str) -> str | None:
    """Which branch a captured prompt belongs to: "R2", "overall", or None."""
    if OVERALL_MARKER in prompt:
        return "overall"
    found = REQ_IN_PROMPT.search(prompt)
    return found.group(1) if found else None


def one_reply(req_id: str = "R1", refs=("B1",), suggestion: str = "Add a metric.") -> str:
    return json.dumps(
        {
            "req_id": req_id,
            "explanation": "The bullet covers the tool but not the outcome.",
            "suggestion": suggestion,
            "refs": list(refs),
        }
    )


def overall_reply(gap_reqs=(), refs=("B1",), summary: str = "A reasonable fit overall.") -> str:
    return json.dumps(
        {
            "summary": summary,
            "add_suggestions": [
                {"req_id": gap, "suggestion": f"Add a bullet covering {gap}.", "refs": ["B1"]}
                for gap in gap_reqs
            ],
            "refs": list(refs),
        }
    )
