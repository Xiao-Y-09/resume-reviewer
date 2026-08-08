"""P1: the embedding cache is content-addressed and survives a restart."""

from __future__ import annotations

import json

import pytest

from pipeline import llm_client
from pipeline.constants import EMBED_DIM
from pipeline.tools import cache


@pytest.fixture
def counting_embed(tmp_path, monkeypatch):
    """Point the cache at a temp dir and count real embed calls."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    cache.reset_memory_cache()

    calls: list[str] = []

    def fake_embed(text: str) -> list[float]:
        calls.append(text)
        return [float(len(text) % 7)] * EMBED_DIM

    monkeypatch.setattr(llm_client, "embed", fake_embed)
    yield calls
    cache.reset_memory_cache()


def test_cache_key_is_sha256_of_content(counting_embed):
    """Same content -> same key, regardless of where it came from."""
    assert cache.cache_key("hello") == cache.cache_key(b"hello")
    assert len(cache.cache_key("hello")) == 64
    assert cache.cache_key("hello") != cache.cache_key("hello ")


def test_same_text_embeds_once(counting_embed):
    first = cache.cached_embed("staff engineer, distributed systems")
    second = cache.cached_embed("staff engineer, distributed systems")

    assert first == second
    assert len(counting_embed) == 1


def test_different_text_embeds_again(counting_embed):
    cache.cached_embed("alpha")
    cache.cached_embed("beta")
    assert len(counting_embed) == 2


def test_disk_layer_hits_after_process_restart(counting_embed, tmp_path):
    """Clearing the dict but keeping the file must not re-embed."""
    original = cache.cached_embed("kafka streaming pipelines")
    assert len(counting_embed) == 1
    assert (tmp_path / "embeddings.json").is_file()

    cache.reset_memory_cache()  # models a fresh process

    again = cache.cached_embed("kafka streaming pipelines")
    assert again == original
    assert len(counting_embed) == 1, "disk layer should have served this"


def test_disk_file_is_keyed_by_sha256(counting_embed, tmp_path):
    cache.cached_embed("observability")
    stored = json.loads((tmp_path / "embeddings.json").read_text(encoding="utf-8"))
    assert list(stored) == [cache.cache_key("observability")]


def test_corrupt_cache_file_does_not_break_embedding(counting_embed, tmp_path):
    (tmp_path / "embeddings.json").write_text("{not json", encoding="utf-8")
    cache.reset_memory_cache()

    vector = cache.cached_embed("resilience")
    assert len(vector) == EMBED_DIM
    assert len(counting_embed) == 1


def test_returned_vector_is_a_copy(counting_embed):
    """Callers must not be able to poison the cache by mutating a result."""
    first = cache.cached_embed("immutability")
    first[0] = 999.0
    second = cache.cached_embed("immutability")
    assert second[0] != 999.0
