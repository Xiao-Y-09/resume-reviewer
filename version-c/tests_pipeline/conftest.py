"""Shared pipeline-test fixtures.

Two jobs: keep tests off the real cache/upload directories, and give every
test a countable stand-in for the chat model so "how many LLM calls did that
take" is an assertable fact (iron rules 1, 8 and the caching acceptance).
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import pytest

from pipeline import llm_client
from pipeline.constants import EMBED_DIM
from pipeline.tools import cache, parse_store

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = REPO_ROOT / "samples"


# --------------------------------------------------------------------------
# isolation
# --------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Redirect the embed cache and parsed-artifact store into tmp_path.

    Without this, call-count assertions would be decided by whatever a
    previous run left on disk."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "embed_cache")
    monkeypatch.setattr(parse_store, "UPLOADS_DIR", tmp_path / "uploads")
    cache.reset_memory_cache()
    yield
    cache.reset_memory_cache()


# --------------------------------------------------------------------------
# scripted chat model
# --------------------------------------------------------------------------
class ChatSpy:
    """Stand-in for llm_client.chat that records prompts and replays replies.

    - `returns(a, b, ...)` replays in order; the final reply repeats forever,
      which is what retry tests need ("the model keeps making the same mistake").
    - `handler = fn` answers based on the prompt, for fan-out tests where each
      branch must get a different reply.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._queue: deque[str] = deque()
        self.handler = None

    def returns(self, *replies: str) -> "ChatSpy":
        self._queue = deque(replies)
        return self

    @property
    def count(self) -> int:
        return len(self.calls)

    def calls_containing(self, needle: str) -> list[str]:
        return [prompt for prompt in self.calls if needle in prompt]

    def __call__(self, prompt: str, **_kwargs) -> str:
        self.calls.append(prompt)
        if self.handler is not None:
            return self.handler(prompt)
        if not self._queue:
            raise AssertionError("ChatSpy called but no reply was scripted")
        if len(self._queue) > 1:
            return self._queue.popleft()
        return self._queue[0]


@pytest.fixture
def chat_spy(monkeypatch) -> ChatSpy:
    spy = ChatSpy()
    monkeypatch.setattr(llm_client, "chat", spy)
    return spy


class EmbedSpy:
    """Deterministic fake embeddings driven by a {text: vector} table."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.vectors: dict[str, list[float]] = {}
        self.default: list[float] | None = None

    @property
    def count(self) -> int:
        return len(self.calls)

    def set(self, text: str, vector: list[float]) -> None:
        self.vectors[text] = vector

    def __call__(self, text: str, **_kwargs) -> list[float]:
        self.calls.append(text)
        if text in self.vectors:
            return list(self.vectors[text])
        if self.default is not None:
            return list(self.default)
        # orthogonal-ish filler so unseen text scores ~0 against everything
        return [0.0] * (EMBED_DIM - 1) + [1.0]


@pytest.fixture
def embed_spy(monkeypatch) -> EmbedSpy:
    spy = EmbedSpy()
    monkeypatch.setattr(llm_client, "embed", spy)
    return spy


@pytest.fixture
def no_chat(monkeypatch):
    """Fail loudly if anything reaches the chat model.

    Used to prove the zero-LLM paths really are zero-LLM."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError("chat() must not be called on this path")

    monkeypatch.setattr(llm_client, "chat", forbidden)


# --------------------------------------------------------------------------
# real samples for @live tests — skip, never fabricate
# --------------------------------------------------------------------------
def _require(path: Path, what: str) -> Path:
    if not path.is_file():
        pytest.skip(
            f"missing real sample: {path.relative_to(REPO_ROOT)} ({what}). "
            "See samples/README.md — live coverage stays pending until it is supplied."
        )
    return path


@pytest.fixture
def real_resume_pdf() -> Path:
    return _require(SAMPLES_DIR / "resume.pdf", "a text-based resume PDF")


@pytest.fixture
def real_jd_text() -> str:
    return _require(SAMPLES_DIR / "jd_1.txt", "a real job description").read_text(
        encoding="utf-8"
    )


@pytest.fixture
def real_jd_texts() -> list[str]:
    paths = [_require(SAMPLES_DIR / "jd_1.txt", "job description 1")]
    paths.append(_require(SAMPLES_DIR / "jd_2.txt", "job description 2"))
    return [p.read_text(encoding="utf-8") for p in paths]


@pytest.fixture
def real_projects_md() -> Path:
    return _require(SAMPLES_DIR / "projects.md", "a project write-up")
