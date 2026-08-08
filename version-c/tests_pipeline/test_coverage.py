"""P3: mechanism B — gaps, overload, redundancy, project mining."""

from __future__ import annotations

import pytest

from pipeline.models import ItemScore, JDRequirement, ProjectItem, ResumeBullet
from pipeline.nodes.coverage import coverage
from pipeline.tools import cache
from pipeline.tools.similarity import requirement_text

E1 = [1.0, 0.0, 0.0]
E2 = [0.0, 1.0, 0.0]
E3 = [0.0, 0.0, 1.0]
NEAR_E1 = [0.8, 0.6, 0.0]  # cosine 0.8 with E1 -> above REDUNDANT_T


@pytest.fixture
def embeddings(monkeypatch):
    table: dict[str, list[float]] = {}

    def fake_cached_embed(text: str) -> list[float]:
        return list(table.get(text, E3))

    monkeypatch.setattr(cache, "cached_embed", fake_cached_embed)
    return table


def _req(id_, skill, weight="hard", keywords=("a", "b")):
    return JDRequirement(id=id_, skill=skill, weight=weight, keywords=list(keywords))


def _bullet(id_, text):
    return ResumeBullet(id=id_, section="experience", text=text)


def _item(req_id, best_bullet_id, combined, verdict=None):
    return ItemScore(
        req_id=req_id,
        best_bullet_id=best_bullet_id,
        combined=combined,
        verdict=verdict or ("good" if combined >= 0.55 else "bad"),
    )


def _register(table, requirement, vector):
    table[requirement_text(requirement.skill, requirement.keywords)] = vector


# --------------------------------------------------------------------------
# gaps
# --------------------------------------------------------------------------
def test_gap_reqs_are_the_requirements_nothing_satisfies(embeddings):
    result = coverage(
        {
            "bullets": [_bullet("B1", "one")],
            "requirements": [_req("R1", "Python"), _req("R2", "Rust")],
            "item_scores": [_item("R1", "B1", 0.9), _item("R2", "B1", 0.2)],
        }
    )["coverage"]

    assert result.gap_reqs == ["R2"]


def test_score_exactly_at_the_threshold_is_not_a_gap(embeddings):
    result = coverage(
        {
            "bullets": [_bullet("B1", "one")],
            "requirements": [_req("R1", "Python")],
            "item_scores": [_item("R1", "B1", 0.55)],
        }
    )["coverage"]

    assert result.gap_reqs == []


# --------------------------------------------------------------------------
# overload
# --------------------------------------------------------------------------
def test_bullet_chosen_by_three_requirements_is_overloaded(embeddings):
    bullets = [_bullet("B1", "one"), _bullet("B2", "two")]
    requirements = [_req("R1", "A"), _req("R2", "B"), _req("R3", "C")]
    for requirement in requirements:
        _register(embeddings, requirement, E1)
    embeddings["one"] = E1
    embeddings["two"] = E1

    result = coverage(
        {
            "bullets": bullets,
            "requirements": requirements,
            "item_scores": [
                _item("R1", "B1", 0.9),
                _item("R2", "B1", 0.9),
                _item("R3", "B1", 0.9),
            ],
        }
    )["coverage"]

    assert result.overloaded == ["B1"]


def test_two_requirements_is_below_the_overload_bar(embeddings):
    result = coverage(
        {
            "bullets": [_bullet("B1", "one")],
            "requirements": [_req("R1", "A"), _req("R2", "B")],
            "item_scores": [_item("R1", "B1", 0.9), _item("R2", "B1", 0.9)],
        }
    )["coverage"]

    assert result.overloaded == [], "OVERLOAD_N is 3"


# --------------------------------------------------------------------------
# redundancy
# --------------------------------------------------------------------------
def test_unchosen_and_dissimilar_bullet_is_redundant(embeddings):
    """B2 is nobody's best match and sits below REDUNDANT_T against every req."""
    requirement = _req("R1", "Python")
    _register(embeddings, requirement, E1)
    embeddings["chosen"] = E1
    embeddings["unrelated hobby line"] = E3  # cosine 0 with the requirement

    result = coverage(
        {
            "bullets": [_bullet("B1", "chosen"), _bullet("B2", "unrelated hobby line")],
            "requirements": [requirement],
            "item_scores": [_item("R1", "B1", 0.9)],
        }
    )["coverage"]

    assert result.redundant == ["B2"]


def test_unchosen_but_similar_bullet_is_not_redundant(embeddings):
    """Above REDUNDANT_T it still earns something, even without being the best."""
    requirement = _req("R1", "Python")
    _register(embeddings, requirement, E1)
    embeddings["chosen"] = E1
    embeddings["supporting line"] = NEAR_E1  # cosine 0.8 >= REDUNDANT_T

    result = coverage(
        {
            "bullets": [_bullet("B1", "chosen"), _bullet("B2", "supporting line")],
            "requirements": [requirement],
            "item_scores": [_item("R1", "B1", 0.9)],
        }
    )["coverage"]

    assert result.redundant == []


def test_a_chosen_bullet_is_never_redundant(embeddings):
    requirement = _req("R1", "Python")
    _register(embeddings, requirement, E1)
    embeddings["chosen"] = E3  # dissimilar, but it *was* the best available

    result = coverage(
        {
            "bullets": [_bullet("B1", "chosen")],
            "requirements": [requirement],
            "item_scores": [_item("R1", "B1", 0.1)],
        }
    )["coverage"]

    assert result.redundant == []


# --------------------------------------------------------------------------
# project mining
# --------------------------------------------------------------------------
def test_gap_matched_by_a_project_produces_a_mining_hint(embeddings):
    gap_req = _req("R2", "Kubernetes", keywords=["kubernetes", "k8s"])
    covered_req = _req("R1", "Python", keywords=["python", "django"])
    _register(embeddings, gap_req, E1)
    _register(embeddings, covered_req, E2)

    project = ProjectItem(
        id="P1",
        name="Cluster Ops",
        description="Ran kubernetes in production and wrote k8s operators",
    )
    embeddings[f"{project.name} {project.description}"] = E1
    embeddings["python work"] = E2

    result = coverage(
        {
            "bullets": [_bullet("B1", "python work")],
            "requirements": [covered_req, gap_req],
            "item_scores": [_item("R1", "B1", 0.9), _item("R2", "B1", 0.1)],
            "project_items": [project],
        }
    )["coverage"]

    assert result.gap_reqs == ["R2"]
    assert len(result.mining) == 1
    hint = result.mining[0]
    assert hint.req_id == "R2"
    assert hint.project_item_id == "P1"
    assert hint.matched_keywords == ["kubernetes", "k8s"]


def test_project_below_the_mine_threshold_is_not_hinted(embeddings):
    gap_req = _req("R2", "Kubernetes", keywords=["kubernetes", "k8s"])
    _register(embeddings, gap_req, E1)

    project = ProjectItem(id="P1", name="Recipe App", description="A React frontend")
    embeddings[f"{project.name} {project.description}"] = E3  # cosine 0, no keywords

    result = coverage(
        {
            "bullets": [_bullet("B1", "python work")],
            "requirements": [gap_req],
            "item_scores": [_item("R2", "B1", 0.1)],
            "project_items": [project],
        }
    )["coverage"]

    assert result.mining == []


def test_covered_requirements_are_never_mined(embeddings):
    """Mining only ever addresses gaps."""
    covered = _req("R1", "Kubernetes", keywords=["kubernetes", "k8s"])
    _register(embeddings, covered, E1)
    project = ProjectItem(id="P1", name="Cluster", description="kubernetes and k8s")
    embeddings[f"{project.name} {project.description}"] = E1

    result = coverage(
        {
            "bullets": [_bullet("B1", "kubernetes everywhere")],
            "requirements": [covered],
            "item_scores": [_item("R1", "B1", 0.95)],
            "project_items": [project],
        }
    )["coverage"]

    assert result.gap_reqs == []
    assert result.mining == []


def test_no_project_items_means_no_mining(embeddings):
    """The acceptance item: absent project doc -> no P* reference can exist."""
    gap_req = _req("R2", "Kubernetes", keywords=["kubernetes", "k8s"])
    _register(embeddings, gap_req, E1)

    result = coverage(
        {
            "bullets": [_bullet("B1", "python work")],
            "requirements": [gap_req],
            "item_scores": [_item("R2", "B1", 0.1)],
            "project_items": [],
        }
    )["coverage"]

    assert result.mining == []


def test_best_project_wins_when_several_match(embeddings):
    gap_req = _req("R2", "Kubernetes", keywords=["kubernetes", "k8s"])
    _register(embeddings, gap_req, E1)

    weak = ProjectItem(id="P1", name="Side", description="touched kubernetes once")
    strong = ProjectItem(id="P2", name="Cluster", description="kubernetes and k8s daily")
    embeddings[f"{weak.name} {weak.description}"] = NEAR_E1  # 0.8
    embeddings[f"{strong.name} {strong.description}"] = E1  # 1.0

    result = coverage(
        {
            "bullets": [_bullet("B1", "python work")],
            "requirements": [gap_req],
            "item_scores": [_item("R2", "B1", 0.1)],
            "project_items": [weak, strong],
        }
    )["coverage"]

    assert [h.project_item_id for h in result.mining] == ["P2"]


def test_empty_inputs_produce_an_empty_coverage(embeddings):
    result = coverage({})["coverage"]

    assert result.gap_reqs == []
    assert result.overloaded == []
    assert result.redundant == []
    assert result.mining == []
