"""Backend test fixtures: isolated storage, clean task state, a test client."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import runner, storage, task_store
from backend.app.main import app
from pipeline.tools import report_store


@pytest.fixture(autouse=True)
def isolated_backend(tmp_path, monkeypatch):
    """Uploads and reports go to tmp_path; task and queue state start empty."""
    monkeypatch.setattr(storage, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    task_store.reset()
    runner.reset()
    yield
    # let the worker settle before the next test swaps the stubs out from under it
    runner.wait_idle(timeout=10.0)
    runner.reset()
    task_store.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def pdf_bytes() -> bytes:
    return b"%PDF-1.7\n" + b"resume content " * 20


def upload_files(pdf: bytes, *, filename: str = "resume.pdf"):
    return {"resume": (filename, pdf, "application/pdf")}
