"""P2 @live: do the prompts actually work against the real chat model?

Scope note — this is a MECHANISM check, not the fidelity acceptance. The input
here is openly synthetic (an invented person), so it proves the prompt, the
JSON contract and the local fidelity guard survive contact with qwen2.5:14b.
The acceptance item "真实简历 PDF 抽 5 条保真" lives in
test_parse_resume.py::test_text_fidelity and stays pending until a real
resume PDF is supplied in samples/.
"""

from __future__ import annotations

import pytest

from pipeline.nodes.parse_jd import parse_jd
from pipeline.nodes.parse_projects import parse_projects
from pipeline.nodes.parse_resume import parse_resume
from pipeline.tools import pdf_reader

pytestmark = pytest.mark.live

SYNTHETIC_RESUME_LINES = [
    "JORDAN SYNTHETIC",
    "EXPERIENCE",
    "Senior Backend Engineer, Fictional Systems Inc (2020-2024)",
    "Built a Kafka-based ingestion pipeline handling 2M events per day.",
    "Cut p99 latency from 800ms to 120ms by introducing a Redis read-through cache.",
    "Led the migration of 40 services from EC2 to Kubernetes over two quarters.",
    "Backend Engineer, Imaginary Labs (2017-2020)",
    "Designed a PostgreSQL schema supporting 15 million rows with sub-second queries.",
    "Mentored three junior engineers through their first on-call rotation.",
    "EDUCATION",
    "B.Sc. Computer Science, Nowhere State University, 2016",
    "SKILLS",
    "Python, Go, PostgreSQL, Kafka, Redis, Kubernetes, Terraform, AWS",
]

SYNTHETIC_JD = """Senior Backend Engineer

About the role:
We are looking for a backend engineer to own our event processing platform.

Requirements:
- 5+ years of professional experience with Python is required
- Must have hands-on experience operating Kubernetes in production
- Strong knowledge of PostgreSQL and query optimisation is required
- Experience with Kafka or a similar streaming platform

Nice to have:
- Familiarity with Go is a plus
- Terraform experience preferred
- Prior work on observability tooling would be a bonus

We offer competitive compensation and are an equal opportunity employer.
"""

SYNTHETIC_PROJECTS = """# Radar
A build-observability dashboard. Consumes CI events from Kafka, aggregates them
in Postgres, and renders per-team flakiness trends. Written in Go.

# Ledger
A double-entry accounting library with a strict invariant checker. Python.
"""


def _strip_ws(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


def test_resume_prompt_yields_verbatim_bullets(tmp_path, monkeypatch):
    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"%PDF-1.7 synthetic-mechanism-check")
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(SYNTHETIC_RESUME_LINES))

    bullets = parse_resume({"task_id": "live-mech", "resume_path": str(pdf)})["bullets"]

    assert len(bullets) >= 5
    haystack = _strip_ws("\n".join(SYNTHETIC_RESUME_LINES))
    for bullet in bullets:
        assert _strip_ws(bullet.text) in haystack, f"not verbatim: {bullet.text!r}"
        assert bullet.section in ("education", "experience", "projects", "skills")
    assert [b.id for b in bullets] == [f"B{i + 1}" for i in range(len(bullets))]


def test_jd_prompt_yields_legal_requirements():
    requirements = parse_jd({"jd_id": "live-mech", "jd_raw": SYNTHETIC_JD})["requirements"]

    assert len(requirements) >= 4
    for req in requirements:
        assert req.weight in ("hard", "nice")
        assert len(req.keywords) >= 2, f"{req.id} keywords: {req.keywords}"
        assert req.keywords == [k.lower() for k in req.keywords]

    weights = {r.weight for r in requirements}
    assert "hard" in weights, "explicit 'required'/'must' language should yield hard"

    blob = " ".join(f"{r.skill} {' '.join(r.keywords)}" for r in requirements).lower()
    assert "python" in blob
    assert "kubernetes" in blob or "k8s" in blob


def test_projects_prompt_yields_named_items(tmp_path):
    path = tmp_path / "projects.md"
    path.write_text(SYNTHETIC_PROJECTS, encoding="utf-8")

    items = parse_projects({"task_id": "live-mech", "projects_path": str(path)})[
        "project_items"
    ]

    assert len(items) >= 2
    names = " ".join(item.name for item in items).lower()
    assert "radar" in names and "ledger" in names
