"""Resume PDF -> ResumeBullet list.

The model is allowed to do exactly two things: group lines into bullets and
label each bullet's section. It may not rewrite, summarise, translate or
"clean up" text. That is enforced locally, not trusted: every bullet, with
all whitespace removed, must be a substring of the extracted PDF text with
all whitespace removed. A violation raises — we never ship invented resume
content into a report.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.models import PipeState, ResumeBullet
from pipeline.tools import parse_store, pdf_reader
from pipeline.tools.cache import cache_key
from pipeline.tools.json_io import chat_json

_KIND = "resume"

_ALLOWED_SECTIONS = ("education", "experience", "projects", "skills")

_PROMPT = """You are segmenting a resume that has already been extracted to plain text.

TASK: group the numbered lines below into bullets, and label each bullet with a section.

ABSOLUTE RULE — COPY, DO NOT WRITE:
Every bullet's "text" must be an exact character-for-character copy of one line,
or of several consecutive lines joined by a single space. You may NOT reword,
summarise, translate, fix typos, expand abbreviations, add punctuation, or drop
words. If you change even one character the whole result is discarded.

Section must be exactly one of: education, experience, projects, skills.
Use "skills" for tool/technology lists, "education" for schools and degrees,
"projects" for named personal or side projects, "experience" for jobs and the
achievement lines under them.

Skip pure headers ("EXPERIENCE"), contact details, and page numbers.

Return ONLY a JSON array, no prose and no markdown fences:
[{"text": "<verbatim copy>", "section": "experience"}]

RESUME LINES:
{lines}
"""


def _strip_ws(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


def _validator(full_text: str):
    """Build a validator closing over the fidelity ground truth."""
    haystack = _strip_ws(full_text)

    def validate(data: Any) -> list[dict[str, str]]:
        if isinstance(data, dict):
            for field in ("bullets", "items", "result"):
                if isinstance(data.get(field), list):
                    data = data[field]
                    break
        if not isinstance(data, list) or not data:
            raise ValueError("expected a non-empty JSON array of bullets")

        cleaned: list[dict[str, str]] = []
        for index, raw in enumerate(data):
            if not isinstance(raw, dict):
                raise ValueError(f"bullet #{index} is not an object")

            text = str(raw.get("text", "")).strip()
            section = str(raw.get("section", "")).strip().lower()

            if not text:
                raise ValueError(f"bullet #{index} has empty text")
            if section not in _ALLOWED_SECTIONS:
                raise ValueError(
                    f"bullet #{index} has section {section!r}; "
                    f"must be one of {_ALLOWED_SECTIONS}"
                )
            if _strip_ws(text) not in haystack:
                raise ValueError(
                    f"bullet #{index} is not verbatim from the PDF "
                    f"(text was altered): {text[:80]!r}"
                )
            cleaned.append({"text": text, "section": section})
        return cleaned

    return validate


def parse_resume(state: PipeState) -> dict[str, list[ResumeBullet]]:
    """Node: {"bullets": [...]}. Cached per resume content, per task."""
    resume_path = state["resume_path"]
    task_id = state.get("task_id") or "_"

    key = cache_key(Path(resume_path).read_bytes())

    def parse() -> list[dict[str, str]]:
        lines = pdf_reader.read_lines(resume_path)
        full_text = "\n".join(lines)
        numbered = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))

        cleaned = chat_json(
            _PROMPT.replace("{lines}", numbered), validate=_validator(full_text)
        )
        return [
            ResumeBullet(
                id=f"B{i + 1}", section=item["section"], text=item["text"]
            ).model_dump()
            for i, item in enumerate(cleaned)
        ]

    # Second and later JDs of the same task cost zero LLM calls — including the
    # ones that started at the same instant, which wait here rather than
    # parsing a second copy.
    stored = parse_store.get_or_create(task_id, _KIND, key, parse)
    return {"bullets": [ResumeBullet.model_validate(item) for item in stored]}


__all__ = ["parse_resume"]
