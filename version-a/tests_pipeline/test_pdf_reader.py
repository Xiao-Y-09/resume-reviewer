"""P2 (retrofit): the real pypdf extraction path, against real PDF bytes.

Everywhere else `read_lines` is monkeypatched so tests can control the text.
That left the actual extraction untested, which is exactly the layer a
scanned resume breaks on.
"""

from __future__ import annotations

import pytest

from pipeline.nodes.parse_resume import parse_resume
from pipeline.tools import pdf_reader

from tests_pipeline.pdf_fixture import build_text_pdf, write_text_pdf

LINES = [
    "JORDAN SYNTHETIC",
    "EXPERIENCE",
    "Built a Kafka ingestion pipeline handling 2M events per day.",
    "Cut p99 latency from 800ms to 120ms (Redis read-through cache).",
    "SKILLS",
    "Python, Go, PostgreSQL, Kubernetes",
]


def test_lines_round_trip_through_a_real_pdf(tmp_path):
    path = write_text_pdf(tmp_path / "resume.pdf", LINES)
    assert pdf_reader.read_lines(path) == LINES


def test_parentheses_and_backslashes_survive(tmp_path):
    tricky = ["Reduced cost (by 40%) using C:\\tools\\pipeline", "Ran A/B tests (n=1200)"]
    path = write_text_pdf(tmp_path / "tricky.pdf", tricky)
    assert pdf_reader.read_lines(path) == tricky


def test_read_text_joins_lines(tmp_path):
    path = write_text_pdf(tmp_path / "resume.pdf", LINES)
    assert pdf_reader.read_text(path) == "\n".join(LINES)


def test_blank_lines_are_dropped(tmp_path):
    path = write_text_pdf(tmp_path / "gappy.pdf", ["first", "", "   ", "second"])
    assert pdf_reader.read_lines(path) == ["first", "second"]


def test_a_pdf_with_no_text_is_reported_as_scanned(tmp_path):
    path = write_text_pdf(tmp_path / "blank.pdf", [])

    with pytest.raises(ValueError, match="scanned or empty"):
        pdf_reader.read_lines(path)


def test_missing_file_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        pdf_reader.read_lines(tmp_path / "absent.pdf")


def test_fidelity_check_runs_against_really_extracted_text(tmp_path, chat_spy):
    """End to end through the real reader: a rewritten bullet is still caught."""
    import json

    path = write_text_pdf(tmp_path / "resume.pdf", LINES)
    chat_spy.returns(
        json.dumps([{"text": "Built a high-throughput data platform", "section": "experience"}])
    )

    with pytest.raises(ValueError, match="verbatim"):
        parse_resume({"task_id": "t1", "resume_path": str(path)})


def test_verbatim_bullet_passes_against_really_extracted_text(tmp_path, chat_spy):
    import json

    path = write_text_pdf(tmp_path / "resume.pdf", LINES)
    chat_spy.returns(json.dumps([{"text": LINES[2], "section": "experience"}]))

    bullets = parse_resume({"task_id": "t1", "resume_path": str(path)})["bullets"]
    assert bullets[0].text == LINES[2]


def test_generated_pdf_is_structurally_a_pdf():
    raw = build_text_pdf(["hello"])
    assert raw.startswith(b"%PDF-")
    assert raw.rstrip().endswith(b"%%EOF")
