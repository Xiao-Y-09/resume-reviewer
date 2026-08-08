"""P1 @live: the real local model server answers and embeds at the right size."""

from __future__ import annotations

import pytest

from pipeline import llm_client
from pipeline.constants import EMBED_DIM

pytestmark = pytest.mark.live


def test_chat_returns_non_empty_text():
    reply = llm_client.chat("Reply with the single word: ready")
    assert isinstance(reply, str)
    assert reply.strip()


def test_embed_returns_expected_dimension():
    vector = llm_client.embed("distributed systems engineer")
    assert len(vector) == EMBED_DIM
    assert all(isinstance(x, float) for x in vector)


def test_embed_is_stable_for_same_input():
    a = llm_client.embed("kafka")
    b = llm_client.embed("kafka")
    assert a == pytest.approx(b, abs=1e-6)
