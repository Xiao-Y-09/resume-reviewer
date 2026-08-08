"""P2: parsed artifacts are content-addressed, so a task parses a resume once.

This is the mechanism behind "N JDs, one resume parse" — the acceptance item
"同任务第 2 个 JD 不再调 parse_resume(计数 0)".
"""

from __future__ import annotations

import json

from pipeline.nodes.parse_resume import parse_resume
from pipeline.tools import parse_store, pdf_reader
from pipeline.tools.cache import cache_key

RESUME_LINES = [
    "Built a Kafka-based ingestion pipeline handling 2M events/day.",
    "Mentored three junior engineers through their first on-call rotation.",
]

REPLY = json.dumps(
    [
        {"text": RESUME_LINES[0], "section": "experience"},
        {"text": RESUME_LINES[1], "section": "experience"},
    ]
)


def _fake_pdf(tmp_path, monkeypatch, name="resume.pdf", content=b"%PDF-1.7 resume-A"):
    path = tmp_path / name
    path.write_bytes(content)
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(RESUME_LINES))
    return path


# --------------------------------------------------------------------------
# store primitives
# --------------------------------------------------------------------------
def test_save_load_roundtrip():
    key = cache_key("hello")
    saved = parse_store.save_parsed("task-1", "resume", key, [{"a": 1}])

    assert saved.is_file()
    assert parse_store.load_parsed("task-1", "resume", key) == [{"a": 1}]


def test_path_layout_uses_kind_and_key_prefix():
    key = cache_key("hello")
    path = parse_store.parsed_path("task-1", "resume", key)

    assert path.name == f"resume_{key[:12]}.json"
    assert path.parent.name == "parsed"
    assert path.parent.parent.name == "task-1"


def test_load_miss_returns_none():
    assert parse_store.load_parsed("task-1", "resume", cache_key("nope")) is None


def test_corrupt_artifact_is_a_miss_not_a_crash():
    key = cache_key("hello")
    path = parse_store.parsed_path("task-1", "resume", key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")

    assert parse_store.load_parsed("task-1", "resume", key) is None


# --------------------------------------------------------------------------
# the reuse behaviour that matters
# --------------------------------------------------------------------------
def test_second_jd_of_same_task_does_not_reparse_the_resume(tmp_path, monkeypatch, chat_spy):
    pdf = _fake_pdf(tmp_path, monkeypatch)
    chat_spy.returns(REPLY)

    first = parse_resume({"task_id": "task-1", "jd_id": "jd1", "resume_path": str(pdf)})
    assert chat_spy.count == 1

    second = parse_resume({"task_id": "task-1", "jd_id": "jd2", "resume_path": str(pdf)})

    assert chat_spy.count == 1, "second JD must reuse the parsed resume"
    assert [b.model_dump() for b in second["bullets"]] == [
        b.model_dump() for b in first["bullets"]
    ]


def test_reuse_survives_a_renamed_file(tmp_path, monkeypatch, chat_spy):
    """Addressing is by content, not filename (iron rule 9)."""
    original = _fake_pdf(tmp_path, monkeypatch, "original.pdf")
    chat_spy.returns(REPLY)
    parse_resume({"task_id": "task-1", "resume_path": str(original)})
    assert chat_spy.count == 1

    renamed = _fake_pdf(tmp_path, monkeypatch, "renamed.pdf", b"%PDF-1.7 resume-A")
    parse_resume({"task_id": "task-1", "resume_path": str(renamed)})

    assert chat_spy.count == 1, "same bytes, different name -> still a hit"


def test_different_content_reparses(tmp_path, monkeypatch, chat_spy):
    first_pdf = _fake_pdf(tmp_path, monkeypatch, "a.pdf", b"%PDF-1.7 resume-A")
    chat_spy.returns(REPLY)
    parse_resume({"task_id": "task-1", "resume_path": str(first_pdf)})

    other_pdf = _fake_pdf(tmp_path, monkeypatch, "b.pdf", b"%PDF-1.7 resume-B-different")
    parse_resume({"task_id": "task-1", "resume_path": str(other_pdf)})

    assert chat_spy.count == 2


def test_other_task_does_not_share_the_artifact(tmp_path, monkeypatch, chat_spy):
    """Tasks are the isolation unit; one upload must not leak into another."""
    pdf = _fake_pdf(tmp_path, monkeypatch)
    chat_spy.returns(REPLY)

    parse_resume({"task_id": "task-1", "resume_path": str(pdf)})
    parse_resume({"task_id": "task-2", "resume_path": str(pdf)})

    assert chat_spy.count == 2
