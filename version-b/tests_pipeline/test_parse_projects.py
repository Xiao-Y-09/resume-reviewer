"""P2: the optional project write-up costs nothing when it is absent."""

from __future__ import annotations

import json

import pytest

from pipeline.nodes.parse_projects import parse_projects

PROJECT_DOC = """# Radar
A Kafka consumer that streams build events into a live dashboard.

# Ledger
A double-entry accounting library in Go.
"""

PARSED = [
    {"name": "Radar", "description": "A Kafka consumer streaming build events."},
    {"name": "Ledger", "description": "A double-entry accounting library in Go."},
]


def test_no_path_returns_empty_without_calling_the_model(no_chat):
    """`no_chat` turns any LLM call into a hard failure."""
    result = parse_projects({"task_id": "t1", "projects_path": None})
    assert result == {"project_items": []}


def test_missing_key_returns_empty_without_calling_the_model(no_chat):
    assert parse_projects({"task_id": "t1"}) == {"project_items": []}


def test_empty_file_returns_empty_without_calling_the_model(tmp_path, no_chat):
    path = tmp_path / "projects.md"
    path.write_text("   \n\n", encoding="utf-8")

    assert parse_projects({"task_id": "t1", "projects_path": str(path)}) == {
        "project_items": []
    }


def test_projects_are_numbered(tmp_path, chat_spy):
    path = tmp_path / "projects.md"
    path.write_text(PROJECT_DOC, encoding="utf-8")
    chat_spy.returns(json.dumps(PARSED))

    items = parse_projects({"task_id": "t1", "projects_path": str(path)})["project_items"]

    assert [p.id for p in items] == ["P1", "P2"]
    assert items[0].name == "Radar"
    assert chat_spy.count == 1


def test_second_parse_of_same_content_skips_the_model(tmp_path, chat_spy):
    path = tmp_path / "projects.md"
    path.write_text(PROJECT_DOC, encoding="utf-8")
    chat_spy.returns(json.dumps(PARSED))

    state = {"task_id": "t1", "projects_path": str(path)}
    first = parse_projects(state)["project_items"]
    second = parse_projects(state)["project_items"]

    assert first == second
    assert chat_spy.count == 1, "the parsed artifact should have been reused"


def test_empty_name_is_rejected(tmp_path, chat_spy):
    path = tmp_path / "projects.md"
    path.write_text(PROJECT_DOC, encoding="utf-8")
    chat_spy.returns(json.dumps([{"name": "", "description": "x"}]))

    with pytest.raises(ValueError, match="name"):
        parse_projects({"task_id": "t1", "projects_path": str(path)})


# --------------------------------------------------------------------------
# live
# --------------------------------------------------------------------------
@pytest.mark.live
def test_real_project_doc_parses(real_projects_md):
    items = parse_projects(
        {"task_id": "live-projects", "projects_path": str(real_projects_md)}
    )["project_items"]

    assert items, "expected at least one project"
    for item in items:
        assert item.id.startswith("P")
        assert item.name.strip()
