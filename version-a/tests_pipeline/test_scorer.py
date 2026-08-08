"""P3: mechanism A, checked against scores worked out by hand.

Vectors are chosen so every cosine is an exact value (unit vectors in R^3 and
the 3-4-5 pair), which lets the expected scores be asserted with `==` rather
than approximately.
"""

from __future__ import annotations

import pytest

from pipeline.models import JDRequirement, ResumeBullet
from pipeline.nodes.scorer import score
from pipeline.tools import cache
from pipeline.tools.similarity import requirement_text

E1 = [1.0, 0.0, 0.0]
E2 = [0.0, 1.0, 0.0]
E3 = [0.0, 0.0, 1.0]
V60 = [0.6, 0.8, 0.0]  # cosine 0.6 with E1, 0.8 with E2
V80 = [0.8, 0.6, 0.0]  # cosine 0.8 with E1, 0.6 with E2


@pytest.fixture
def embeddings(monkeypatch):
    """A {text: vector} table standing in for the embedder."""
    table: dict[str, list[float]] = {}

    def fake_cached_embed(text: str) -> list[float]:
        return list(table.get(text, E3))

    monkeypatch.setattr(cache, "cached_embed", fake_cached_embed)
    return table


def _req(id_, skill, weight, keywords):
    return JDRequirement(id=id_, skill=skill, weight=weight, keywords=keywords)


def _bullet(id_, text, section="experience"):
    return ResumeBullet(id=id_, section=section, text=text)


BULLET_PY = _bullet("B1", "Built services in Python and Django")
BULLET_AWS = _bullet("B2", "Managed AWS infrastructure and on-call rotations")

REQ_PYTHON = _req("R1", "Python", "hard", ["python", "django"])
REQ_K8S = _req("R2", "Kubernetes", "nice", ["kubernetes", "k8s"])
REQ_DOCKER = _req("R3", "Docker", "hard", ["docker", "containerd"])


def _register(table, requirement, vector):
    table[requirement_text(requirement.skill, requirement.keywords)] = vector


# --------------------------------------------------------------------------
# hand-computed case 1: one hard hit outright, one nice matched only by embedding
# --------------------------------------------------------------------------
def test_hand_computed_case_one(embeddings):
    embeddings[BULLET_PY.text] = E1
    embeddings[BULLET_AWS.text] = E2
    _register(embeddings, REQ_PYTHON, E1)
    _register(embeddings, REQ_K8S, V60)

    result = score(
        {"bullets": [BULLET_PY, BULLET_AWS], "requirements": [REQ_PYTHON, REQ_K8S]}
    )
    r1, r2 = result["item_scores"]

    # R1: both keywords appear -> 2/2; cosine(E1,E1)=1 -> combined 1.0
    assert r1.keyword_score == 1.0
    assert r1.embed_score == 1.0
    assert r1.combined == 1.0
    assert r1.verdict == "good"
    assert r1.best_bullet_id == "B1"
    assert r1.hard_met is True

    # R2: no keyword appears -> 0; best cosine is 0.8 against B2 -> combined 0.4
    assert r2.keyword_score == 0.0
    assert r2.embed_score == 0.8
    assert r2.combined == 0.4
    assert r2.verdict == "bad"
    assert r2.best_bullet_id == "B2"
    assert r2.hard_met is None, "nice requirements carry no hard verdict"

    # (1.0*1.0 + 0.4*0.5) / (1.0 + 0.5) * 100 = 80.0
    assert result["total_score"] == 80.0


# --------------------------------------------------------------------------
# hand-computed case 2: hard_met by similarity alone, while the verdict is bad
# --------------------------------------------------------------------------
def test_hand_computed_case_two(embeddings):
    embeddings[BULLET_PY.text] = E1
    embeddings[BULLET_AWS.text] = E2
    _register(embeddings, REQ_DOCKER, V80)

    result = score({"bullets": [BULLET_PY, BULLET_AWS], "requirements": [REQ_DOCKER]})
    (r3,) = result["item_scores"]

    assert r3.keyword_score == 0.0
    assert r3.embed_score == 0.8
    assert r3.combined == 0.4
    assert r3.verdict == "bad", "0.4 < GOOD_THRESHOLD"
    assert r3.hard_met is True, "0.8 >= HARD_MEET_THRESHOLD, so the hard bar is cleared"
    assert result["total_score"] == 40.0


def test_keyword_hit_alone_meets_a_hard_requirement(embeddings):
    """One keyword hit out of two satisfies hard_met even when similarity is 0."""
    python_only = _bullet("B1", "Wrote Python scripts for nightly data cleanup")
    embeddings[python_only.text] = E3  # orthogonal to the requirement vector
    _register(embeddings, REQ_PYTHON, E1)

    (item,) = score({"bullets": [python_only], "requirements": [REQ_PYTHON]})["item_scores"]

    assert item.embed_score == 0.0
    assert item.keyword_score == 0.5, "python hits, django does not"
    assert item.combined == 0.25
    assert item.verdict == "bad"
    assert item.hard_met is True


# --------------------------------------------------------------------------
# determinism and boundaries
# --------------------------------------------------------------------------
def test_two_runs_are_identical(embeddings):
    embeddings[BULLET_PY.text] = E1
    embeddings[BULLET_AWS.text] = E2
    _register(embeddings, REQ_PYTHON, E1)
    _register(embeddings, REQ_K8S, V60)

    state = {"bullets": [BULLET_PY, BULLET_AWS], "requirements": [REQ_PYTHON, REQ_K8S]}
    first = score(state)
    second = score(state)

    assert first["total_score"] == second["total_score"]
    assert [i.model_dump() for i in first["item_scores"]] == [
        i.model_dump() for i in second["item_scores"]
    ]


def test_no_bullets_scores_zero_and_fails_everything(embeddings):
    result = score({"bullets": [], "requirements": [REQ_PYTHON, REQ_K8S, REQ_DOCKER]})

    assert result["total_score"] == 0.0
    for item in result["item_scores"]:
        assert item.combined == 0.0
        assert item.verdict == "bad"
        assert item.best_bullet_id is None
        assert item.embed_score == 0.0
    hard = [i for i in result["item_scores"] if i.hard_met is not None]
    assert hard and all(i.hard_met is False for i in hard)


def test_empty_keywords_score_zero(embeddings):
    empty = _req("R9", "Vibes", "nice", [])
    embeddings[BULLET_PY.text] = E1
    embeddings[requirement_text("Vibes", [])] = E1

    (item,) = score({"bullets": [BULLET_PY], "requirements": [empty]})["item_scores"]

    assert item.keyword_score == 0.0
    assert item.embed_score == 1.0
    assert item.combined == 0.5


def test_no_requirements_defends_against_zero_weight(embeddings):
    result = score({"bullets": [BULLET_PY], "requirements": []})
    assert result["total_score"] == 0.0
    assert result["item_scores"] == []


def test_single_requirement_total_equals_its_combined(embeddings):
    embeddings[BULLET_PY.text] = E1
    _register(embeddings, REQ_PYTHON, E1)

    result = score({"bullets": [BULLET_PY], "requirements": [REQ_PYTHON]})
    assert result["total_score"] == 100.0


def test_keyword_matching_is_case_insensitive(embeddings):
    shouty = _bullet("B1", "BUILT SERVICES IN PYTHON AND DJANGO")
    embeddings[shouty.text] = E3
    _register(embeddings, REQ_PYTHON, E1)

    (item,) = score({"bullets": [shouty], "requirements": [REQ_PYTHON]})["item_scores"]
    assert item.keyword_score == 1.0


def test_keywords_are_matched_across_the_whole_resume(embeddings):
    """A keyword in one bullet counts even when another bullet is the best match."""
    embeddings[BULLET_PY.text] = E2
    embeddings[BULLET_AWS.text] = E1
    _register(embeddings, REQ_PYTHON, E1)

    (item,) = score(
        {"bullets": [BULLET_PY, BULLET_AWS], "requirements": [REQ_PYTHON]}
    )["item_scores"]

    assert item.best_bullet_id == "B2", "AWS bullet is the nearest by similarity"
    assert item.keyword_score == 1.0, "but the keywords were found in B1"


def test_bullet_unrelated_to_every_requirement_scores_zero(embeddings):
    """A bullet orthogonal to the requirement contributes nothing."""
    _register(embeddings, REQ_K8S, E1)
    embeddings[BULLET_AWS.text] = E3

    (item,) = score({"bullets": [BULLET_AWS], "requirements": [REQ_K8S]})["item_scores"]

    assert item.embed_score == 0.0
    assert item.combined == 0.0
    assert item.best_bullet_id == "B2", "still reported as the nearest of the candidates"
