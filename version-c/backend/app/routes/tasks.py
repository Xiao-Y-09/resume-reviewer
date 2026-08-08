"""Task creation and progress.

Iron rule 10: every limit is checked synchronously, before a task exists.
A rejected upload leaves no task, no directory and no queue entry — the
caller gets a 422 saying exactly which limit it broke.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from backend.app import runner, storage, task_store
from backend.app.constants import (
    ALLOWED_PROJECT_SUFFIXES,
    JD_MAX_CHARS,
    JD_MAX_COUNT,
    PDF_MAX_BYTES,
    PDF_MAX_MB,
    PROJECTS_MAX_BYTES,
    PROJECTS_MAX_MB,
)

router = APIRouter(prefix="/api", tags=["tasks"])

_LABEL_MAX_CHARS = 60


def _reject(reason: str):
    return HTTPException(status_code=422, detail=reason)


async def _read_within(upload: UploadFile, max_bytes: int, what: str, max_mb: int) -> bytes:
    """Read at most max_bytes + 1 so an oversized upload is caught, not buffered."""
    content = await upload.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise _reject(f"{what} exceeds the {max_mb} MB limit")
    if not content:
        raise _reject(f"{what} is empty")
    return content


def _label_for(jd_text: str, fallback: str) -> str:
    for line in jd_text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:_LABEL_MAX_CHARS]
    return fallback


@router.post("/tasks", status_code=202)
async def create_task(
    resume: UploadFile = File(...),
    jd_texts: list[str] = Form(...),
    projects: UploadFile | None = File(None),
) -> dict[str, str]:
    # ---- validate everything first (iron rule 10) -------------------------
    if not (resume.filename or "").lower().endswith(".pdf"):
        raise _reject("resume must be a .pdf file")
    resume_bytes = await _read_within(resume, PDF_MAX_BYTES, "resume PDF", PDF_MAX_MB)

    cleaned_jds = [text.strip() for text in jd_texts]
    cleaned_jds = [text for text in cleaned_jds if text]
    if not cleaned_jds:
        raise _reject("at least one job description is required")
    if len(cleaned_jds) > JD_MAX_COUNT:
        raise _reject(f"at most {JD_MAX_COUNT} job descriptions are allowed")
    for index, text in enumerate(cleaned_jds, start=1):
        if len(text) > JD_MAX_CHARS:
            raise _reject(
                f"job description {index} exceeds {JD_MAX_CHARS} characters "
                f"(it has {len(text)})"
            )

    projects_bytes: bytes | None = None
    if projects is not None and projects.filename:
        if not projects.filename.lower().endswith(ALLOWED_PROJECT_SUFFIXES):
            raise _reject("project write-up must be a .txt or .md file")
        projects_bytes = await _read_within(
            projects, PROJECTS_MAX_BYTES, "project write-up", PROJECTS_MAX_MB
        )

    # ---- only now does anything exist -------------------------------------
    task_id = uuid.uuid4().hex
    resume_path = storage.save_upload(
        task_id, resume.filename or "resume.pdf", resume_bytes, default="resume.pdf"
    )

    projects_path = None
    if projects_bytes is not None:
        projects_path = storage.save_upload(
            task_id,
            projects.filename or "projects.md",
            projects_bytes,
            default="projects.md",
        )

    ids: list[str] = []
    texts: dict[str, str] = {}
    labels: dict[str, str] = {}
    for index, text in enumerate(cleaned_jds, start=1):
        jd_id = f"jd{index}"
        ids.append(jd_id)
        texts[jd_id] = text
        labels[jd_id] = _label_for(text, jd_id)
        storage.save_text(task_id, f"{jd_id}.txt", text, default=f"{jd_id}.txt")

    task_store.create(task_id, ids)
    task_store.set_inputs(
        task_id,
        task_store.TaskInputs(
            resume_path=str(resume_path),
            projects_path=str(projects_path) if projects_path else None,
            jd_texts=texts,
            labels=labels,
        ),
    )

    runner.submit(task_id)
    return {"task_id": task_id}


@router.get("/tasks/{task_id}")
def get_task(task_id: str) -> list[dict]:
    try:
        return task_store.get(task_id)
    except task_store.UnknownTask:
        raise HTTPException(status_code=404, detail="task not found") from None
