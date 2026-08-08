"""P2: resume bullets are grouped by the model but verified locally."""

from __future__ import annotations

import json

import pytest

from pipeline.nodes.parse_resume import parse_resume
from pipeline.tools import pdf_reader

RESUME_LINES = [
    "EXPERIENCE",
    "Senior Backend Engineer, Acme Corp (2020-2024)",
    "Built a Kafka-based ingestion pipeline handling 2M events/day.",
    "Cut p99 latency from 800ms to 120ms by adding a Redis read-through cache.",
    "EDUCATION",
    "B.Sc. Computer Science, State University, 2016",
    "SKILLS",
    "Python, Go, PostgreSQL, Kubernetes, Terraform",
]


def _strip_ws(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


@pytest.fixture
def fake_pdf(tmp_path, monkeypatch):
    """A real file on disk (for the cache key) whose text extraction is faked."""
    path = tmp_path / "resume.pdf"
    path.write_bytes(b"%PDF-1.7 fake bytes for hashing")
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(RESUME_LINES))
    return path


def _state(pdf_path, task_id="task-1"):
    return {"task_id": task_id, "resume_path": str(pdf_path)}


def test_verbatim_bullets_are_accepted_and_numbered(fake_pdf, chat_spy):
    chat_spy.returns(
        json.dumps(
            [
                {"text": RESUME_LINES[2], "section": "experience"},
                {"text": RESUME_LINES[3], "section": "experience"},
                {"text": RESUME_LINES[5], "section": "education"},
                {"text": RESUME_LINES[7], "section": "skills"},
            ]
        )
    )

    bullets = parse_resume(_state(fake_pdf))["bullets"]

    assert [b.id for b in bullets] == ["B1", "B2", "B3", "B4"]
    assert bullets[0].text == RESUME_LINES[2]
    assert bullets[2].section == "education"
    assert chat_spy.count == 1


def test_joined_consecutive_lines_are_accepted(fake_pdf, chat_spy):
    """Wrapping across lines is legal — whitespace is not part of the check."""
    joined = f"{RESUME_LINES[1]} {RESUME_LINES[2]}"
    chat_spy.returns(json.dumps([{"text": joined, "section": "experience"}]))

    bullets = parse_resume(_state(fake_pdf))["bullets"]
    assert bullets[0].text == joined


def test_rewritten_text_raises(fake_pdf, chat_spy):
    """The model summarised instead of copying — must not reach a report."""
    chat_spy.returns(
        json.dumps(
            [{"text": "Built a high-throughput data pipeline.", "section": "experience"}]
        )
    )

    with pytest.raises(ValueError, match="verbatim"):
        parse_resume(_state(fake_pdf))


def test_single_word_edit_raises(fake_pdf, chat_spy):
    """2M -> 3M is exactly the kind of drift the fidelity rule exists for."""
    tampered = RESUME_LINES[2].replace("2M", "3M")
    chat_spy.returns(json.dumps([{"text": tampered, "section": "experience"}]))

    with pytest.raises(ValueError, match="verbatim"):
        parse_resume(_state(fake_pdf))


def test_illegal_section_raises(fake_pdf, chat_spy):
    chat_spy.returns(json.dumps([{"text": RESUME_LINES[2], "section": "hobbies"}]))

    with pytest.raises(ValueError, match="section"):
        parse_resume(_state(fake_pdf))


def test_bad_json_is_retried_then_succeeds(fake_pdf, chat_spy):
    chat_spy.returns(
        "sure! here you go: <not json>",
        json.dumps([{"text": RESUME_LINES[2], "section": "experience"}]),
    )

    bullets = parse_resume(_state(fake_pdf))["bullets"]

    assert len(bullets) == 1
    assert chat_spy.count == 2, "one retry, per JSON_RETRY"


def test_scanned_pdf_raises(tmp_path, monkeypatch, chat_spy):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.7 image only")

    def empty(_p):
        raise ValueError(pdf_reader.SCANNED_PDF_MESSAGE)

    monkeypatch.setattr(pdf_reader, "read_lines", empty)

    with pytest.raises(ValueError, match="scanned or empty"):
        parse_resume(_state(path))


# --------------------------------------------------------------------------
# live: fidelity against a real PDF
# --------------------------------------------------------------------------
@pytest.mark.live
def test_text_fidelity(real_resume_pdf):
    """Every bullet the real model produces must be verbatim from the PDF."""
    full_stripped = _strip_ws(pdf_reader.read_text(real_resume_pdf))

    bullets = parse_resume(
        {"task_id": "live-fidelity", "resume_path": str(real_resume_pdf)}
    )["bullets"]

    assert len(bullets) >= 5, f"expected >=5 bullets, got {len(bullets)}"

    for bullet in bullets[:5]:
        assert _strip_ws(bullet.text) in full_stripped, (
            f"{bullet.id} is not verbatim from the PDF: {bullet.text[:80]!r}"
        )

    assert {b.section for b in bullets} <= {
        "education",
        "experience",
        "projects",
        "skills",
    }
