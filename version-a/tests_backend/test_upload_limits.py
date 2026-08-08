"""Iron rule 10: limits are enforced at the door, before a task exists.

Each rejection asserts two things — the 422 with a specific reason, and that
no task was created. A limit that only fires after queueing would leave the
user with a task that can never succeed.
"""

from __future__ import annotations

import pytest

from backend.app import storage, task_store
from backend.app.constants import (
    JD_MAX_CHARS,
    JD_MAX_COUNT,
    PDF_MAX_BYTES,
    PROJECTS_MAX_BYTES,
)


@pytest.fixture(autouse=True)
def never_runs(monkeypatch):
    """A rejected upload must never reach the runner."""
    from backend.app.routes import tasks as tasks_route

    submitted: list[str] = []
    monkeypatch.setattr(tasks_route.runner, "submit", lambda task_id: submitted.append(task_id))
    return submitted


def _no_task_was_created():
    from backend.app import task_store as store

    return not store._stages  # noqa: SLF001 - asserting the store really is empty


# --------------------------------------------------------------------------
# the four limits
# --------------------------------------------------------------------------
def test_oversized_pdf_is_rejected(client, never_runs):
    oversized = b"%PDF-1.7" + b"x" * PDF_MAX_BYTES

    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", oversized, "application/pdf")},
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 422
    assert "MB limit" in response.json()["detail"]
    assert _no_task_was_created()
    assert never_runs == []


def test_too_many_job_descriptions_is_rejected(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", pdf_bytes, "application/pdf")},
        data={"jd_texts": [f"job description {i}" for i in range(JD_MAX_COUNT + 1)]},
    )

    assert response.status_code == 422
    assert str(JD_MAX_COUNT) in response.json()["detail"]
    assert _no_task_was_created()
    assert never_runs == []


def test_overlong_job_description_is_rejected(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", pdf_bytes, "application/pdf")},
        data={"jd_texts": ["x" * (JD_MAX_CHARS + 1)]},
    )

    assert response.status_code == 422
    assert str(JD_MAX_CHARS) in response.json()["detail"]
    assert _no_task_was_created()
    assert never_runs == []


def test_oversized_project_file_is_rejected(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={
            "resume": ("resume.pdf", pdf_bytes, "application/pdf"),
            "projects": ("projects.md", b"y" * (PROJECTS_MAX_BYTES + 1), "text/markdown"),
        },
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 422
    assert "MB limit" in response.json()["detail"]
    assert _no_task_was_created()
    assert never_runs == []


# --------------------------------------------------------------------------
# type and emptiness
# --------------------------------------------------------------------------
def test_non_pdf_resume_is_rejected(client, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.docx", b"not a pdf", "application/octet-stream")},
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 422
    assert ".pdf" in response.json()["detail"]
    assert _no_task_was_created()


def test_wrong_project_extension_is_rejected(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={
            "resume": ("resume.pdf", pdf_bytes, "application/pdf"),
            "projects": ("projects.pdf", b"content", "application/pdf"),
        },
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 422
    assert ".txt" in response.json()["detail"]
    assert _no_task_was_created()


def test_blank_job_descriptions_are_rejected(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", pdf_bytes, "application/pdf")},
        data={"jd_texts": ["   ", ""]},
    )

    assert response.status_code == 422
    assert _no_task_was_created()


def test_empty_pdf_is_rejected(client, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", b"", "application/pdf")},
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 422
    assert _no_task_was_created()


# --------------------------------------------------------------------------
# a valid upload does create a task
# --------------------------------------------------------------------------
def test_a_valid_upload_creates_a_queued_task(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("resume.pdf", pdf_bytes, "application/pdf")},
        data={"jd_texts": ["first job description", "second job description"]},
    )

    assert response.status_code == 202
    task_id = response.json()["task_id"]

    rows = task_store.get(task_id)
    assert [row["jd_id"] for row in rows] == ["jd1", "jd2"]
    assert all(row["stage"] == "queued" for row in rows)
    assert never_runs == [task_id]


# --------------------------------------------------------------------------
# filename sanitising
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "hostile",
    [
        "../../../etc/passwd.pdf",
        "..\\..\\windows\\system32\\evil.pdf",
        "/absolute/path/resume.pdf",
        "....//....//resume.pdf",
    ],
)
def test_traversal_filenames_are_neutralised(hostile):
    cleaned = storage.sanitize_filename(hostile)

    assert "/" not in cleaned
    assert "\\" not in cleaned
    assert not cleaned.startswith(".")


def test_sanitised_upload_stays_inside_the_task_directory(client, pdf_bytes, never_runs):
    response = client.post(
        "/api/tasks",
        files={"resume": ("../../escape.pdf", pdf_bytes, "application/pdf")},
        data={"jd_texts": ["a real job description"]},
    )

    assert response.status_code == 202
    task_id = response.json()["task_id"]

    directory = storage.task_dir(task_id).resolve()
    written = list(directory.glob("*"))
    assert written, "the resume should have landed in the task directory"
    for path in written:
        assert directory in path.resolve().parents


def test_empty_filename_falls_back_to_a_default():
    assert storage.sanitize_filename("", default="resume.pdf") == "resume.pdf"
    assert storage.sanitize_filename("...", default="resume.pdf") == "resume.pdf"
