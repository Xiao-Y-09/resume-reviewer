"""Optional project write-up (.txt/.md) -> ProjectItem list.

The input is optional by design. When it is absent this node costs zero LLM
calls and returns an empty list, which makes mining a no-op downstream and
guarantees no P* reference can appear in a report (nothing to invent from).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.models import PipeState, ProjectItem
from pipeline.tools import parse_store
from pipeline.tools.cache import cache_key
from pipeline.tools.json_io import chat_json

_KIND = "projects"

_PROMPT = """Split this project write-up into individual projects.

For each project produce:
- "name": the project's name, copied from the document
- "description": what was built and what the author did, in the document's own
  words. Copy and condense; do not invent capabilities, metrics or technologies
  that are not written down.

Return ONLY a JSON array, no prose and no markdown fences:
[{"name": "Radar", "description": "A dashboard that ..."}]

PROJECT DOCUMENT:
{content}
"""


def _validate(data: Any) -> list[dict[str, str]]:
    if isinstance(data, dict):
        for field in ("projects", "project_items", "items", "result"):
            if isinstance(data.get(field), list):
                data = data[field]
                break
    if not isinstance(data, list):
        raise ValueError("expected a JSON array of projects")

    cleaned: list[dict[str, str]] = []
    for index, raw in enumerate(data):
        if not isinstance(raw, dict):
            raise ValueError(f"project #{index} is not an object")
        name = str(raw.get("name", "")).strip()
        description = str(raw.get("description", "")).strip()
        if not name:
            raise ValueError(f"project #{index} has empty name")
        cleaned.append({"name": name, "description": description})
    return cleaned


def parse_projects(state: PipeState) -> dict[str, list[ProjectItem]]:
    """Node: {"project_items": [...]}. No file -> no LLM call, empty list."""
    projects_path = state.get("projects_path")
    if not projects_path:
        return {"project_items": []}

    path = Path(projects_path)
    content = path.read_text(encoding="utf-8", errors="replace").strip()
    if not content:
        return {"project_items": []}

    task_id = state.get("task_id") or "_"
    key = cache_key(content)

    cached = parse_store.load_parsed(task_id, _KIND, key)
    if cached is not None:
        return {"project_items": [ProjectItem.model_validate(item) for item in cached]}

    cleaned = chat_json(_PROMPT.replace("{content}", content), validate=_validate)

    items = [
        ProjectItem(id=f"P{i + 1}", name=item["name"], description=item["description"])
        for i, item in enumerate(cleaned)
    ]

    parse_store.save_parsed(task_id, _KIND, key, [item.model_dump() for item in items])
    return {"project_items": items}


__all__ = ["parse_projects"]
