"""Keyword matching is anchored to a word start.

Found during the P6 walkthrough: a JD parsed "deep learning" with the
abbreviation keyword "dl" and "recommendation systems" with "rs". Plain
substring matching found "dl" inside "handling" and "rs" inside "quarters",
and the report told a candidate with neither skill that both hard
requirements were MET.
"""

from __future__ import annotations

import pytest

from pipeline.models import ItemScore, JDRequirement, ResumeBullet
from pipeline.nodes.check_hard import check_hard
from pipeline.tools.similarity import keyword_hits, keyword_score

RESUME = (
    "Built a Kafka-based ingestion pipeline handling 2M events per day. "
    "Led the migration of 40 services from EC2 to Kubernetes over two quarters. "
    "Designed a PostgreSQL schema supporting 15 million rows."
)


# --------------------------------------------------------------------------
# the regression itself
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("keyword", "inside"),
    [("dl", "handling"), ("rs", "quarters"), ("ion", "migration"), ("ent", "events")],
)
def test_mid_word_fragments_do_not_count(keyword, inside):
    assert inside in RESUME, "the containing word really is in the text"
    assert keyword_hits([keyword], RESUME) == []


def test_a_bogus_abbreviation_no_longer_marks_a_hard_requirement_met():
    requirement = JDRequirement(
        id="R1", skill="deep learning", weight="hard", keywords=["deep learning", "dl"]
    )
    bullet = ResumeBullet(id="B1", section="experience", text=RESUME)
    item = ItemScore(req_id="R1", best_bullet_id="B1", embed_score=0.2, hard_met=False)

    (row,) = check_hard(
        {"bullets": [bullet], "requirements": [requirement], "item_scores": [item]}
    )["hard_checklist"]

    assert row.met is False
    assert "关键词命中" not in row.evidence, "no keyword should have matched"


# --------------------------------------------------------------------------
# what must keep working
# --------------------------------------------------------------------------
def test_prefix_matching_is_preserved():
    """The reason substring matching was chosen in the first place."""
    assert keyword_hits(["postgres"], "Designed a PostgreSQL schema") == ["postgres"]
    assert keyword_hits(["kubernet"], "moved onto Kubernetes") == ["kubernet"]


def test_matching_is_case_insensitive():
    assert keyword_hits(["python"], "PYTHON and Go") == ["python"]
    assert keyword_hits(["kafka"], "Kafka-based pipeline") == ["kafka"]


def test_punctuation_and_hyphens_still_delimit_words():
    assert keyword_hits(["kafka"], "(Kafka) based") == ["kafka"]
    assert keyword_hits(["based"], "Kafka-based pipeline") == ["based"]
    assert keyword_hits(["k8s"], "we run k8s.") == ["k8s"]


def test_alphanumeric_keywords_match_at_a_word_start():
    assert keyword_hits(["ec2"], "from EC2 to Kubernetes") == ["ec2"]
    assert keyword_hits(["p99"], "Cut p99 latency") == ["p99"]


def test_a_number_prefix_does_not_create_a_word_start():
    assert keyword_hits(["m2"], "handles 2M2 units") == []


def test_multi_word_keywords_work():
    assert keyword_hits(["ingestion pipeline"], RESUME) == ["ingestion pipeline"]
    assert keyword_hits(["pipeline ingestion"], RESUME) == []


def test_keyword_score_reflects_the_anchored_hits():
    # only "kafka" is a genuine hit; "dl" is a mid-word fragment
    assert keyword_score(["kafka", "dl"], RESUME) == 0.5
    assert keyword_score(["kafka", "kubernetes"], RESUME) == 1.0
    assert keyword_score([], RESUME) == 0.0


def test_duplicate_keywords_are_reported_once():
    assert keyword_hits(["kafka", "kafka"], RESUME) == ["kafka"]
