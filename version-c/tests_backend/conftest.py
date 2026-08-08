"""Backend test fixtures: isolated storage, a private queue db, a test client."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import queue_db, storage, task_store
from backend.app.main import app
from pipeline.tools import report_store


@pytest.fixture(autouse=True)
def isolated_backend(tmp_path, monkeypatch):
    """Uploads, reports and the job queue all live under tmp_path.

    The queue is a file now, so tests that shared one would inherit each
    other's jobs; every test gets its own database."""
    monkeypatch.setattr(storage, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(queue_db, "DB_PATH", tmp_path / "queue.sqlite")

    task_store.reset()
    yield
    task_store.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def pdf_bytes() -> bytes:
    return b"%PDF-1.7\n" + b"resume content " * 20


def upload_files(pdf: bytes, *, filename: str = "resume.pdf"):
    return {"resume": (filename, pdf, "application/pdf")}
