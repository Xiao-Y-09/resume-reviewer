"""LangGraph assembly.

Front half is a straight line (parse -> score -> coverage -> hard check); the
back half fans out over requirements, reviews deterministically, and may
rebound a bounded number of times before assembling the report.

Stage callbacks are attached by wrapping node functions, so progress is
reported from the node's own entry rather than guessed from outside.
"""

from __future__ import annotations

from typing import Any, Callable

from langgraph.graph import END, StateGraph

from pipeline.constants import MAX_REVIEW_ROUNDS
from pipeline.models import PipeState
from pipeline.nodes.advise_one import advise_one
from pipeline.nodes.advise_overall import advise_overall
from pipeline.nodes.assemble import assemble
from pipeline.nodes.check_hard import check_hard
from pipeline.nodes.coverage import coverage
from pipeline.nodes.dispatch_advise import (
    ADVISE_ONE,
    ADVISE_OVERALL,
    dispatch_advise,
    prune_advices,
)
from pipeline.nodes.parse_jd import parse_jd
from pipeline.nodes.parse_projects import parse_projects
from pipeline.nodes.parse_resume import parse_resume
from pipeline.nodes.review import review
from pipeline.nodes.scorer import score

PARSE_RESUME = "parse_resume"
PARSE_JD = "parse_jd"
PARSE_PROJECTS = "parse_projects"
SCORE = "score"
COVERAGE = "coverage"
CHECK_HARD = "check_hard"
PRUNE_ADVICES = "prune_advices"
DISPATCH_ADVISE = "dispatch_advise"
REVIEW = "review"
ASSEMBLE = "assemble"

STAGE_PARSING = "parsing"
STAGE_SCORING = "scoring"
STAGE_ADVISING = "advising"
STAGE_DONE = "done"
STAGE_FAILED = "failed"

# The advise loop is 4 supersteps per round and runs at most
# MAX_REVIEW_ROUNDS + 1 times, on top of the 6-node front half.
RECURSION_LIMIT = 60

StageCallback = Callable[[str, str], None]


def _dispatch_marker(_state: PipeState) -> dict[str, Any]:
    """Where the fan-out happens, and where "advising" is reported.

    The Send list itself comes from the conditional edge below; this node
    gives the fan-out a named place in the graph."""
    return {}


def _staged(fn, stage: str, on_stage: StageCallback | None, jd_id: str | None):
    """Report `stage` on entering `fn`."""
    if on_stage is None:
        return fn

    def wrapper(state):
        on_stage(jd_id or "", stage)
        return fn(state)

    wrapper.__name__ = getattr(fn, "__name__", "node")
    return wrapper


def _assemble_staged(on_stage: StageCallback | None, jd_id: str | None):
    """"done" is reported after assemble succeeds, not on entry."""
    if on_stage is None:
        return assemble

    def wrapper(state):
        result = assemble(state)
        on_stage(jd_id or "", STAGE_DONE)
        return result

    wrapper.__name__ = "assemble"
    return wrapper


def _make_review_router(exit_target: str) -> Callable[[PipeState], str]:
    """Pass -> move on. Fail -> rebound, unless the round budget is spent."""

    def route_after_review(state: PipeState) -> str:
        if state.get("review_passed"):
            return exit_target
        if (state.get("review_round") or 0) >= MAX_REVIEW_ROUNDS:
            # Out of rounds: leave with review_passed already False so the
            # report shows the warning rather than silently looking clean.
            return exit_target
        return PRUNE_ADVICES

    return route_after_review


def add_advise_segment(
    builder: StateGraph,
    *,
    exit_target: str,
    on_stage: StageCallback | None = None,
    jd_id: str | None = None,
) -> None:
    """Wire prune -> dispatch -> (Send) advise_* -> review -> loop-or-exit."""
    builder.add_node(PRUNE_ADVICES, prune_advices)
    builder.add_node(
        DISPATCH_ADVISE, _staged(_dispatch_marker, STAGE_ADVISING, on_stage, jd_id)
    )
    builder.add_node(ADVISE_ONE, advise_one)
    builder.add_node(ADVISE_OVERALL, advise_overall)
    builder.add_node(REVIEW, review)

    builder.add_edge(PRUNE_ADVICES, DISPATCH_ADVISE)
    builder.add_conditional_edges(
        DISPATCH_ADVISE, dispatch_advise, [ADVISE_ONE, ADVISE_OVERALL]
    )
    builder.add_edge(ADVISE_ONE, REVIEW)
    builder.add_edge(ADVISE_OVERALL, REVIEW)
    builder.add_conditional_edges(
        REVIEW,
        _make_review_router(exit_target),
        {PRUNE_ADVICES: PRUNE_ADVICES, exit_target: exit_target},
    )


def build_advise_graph():
    """The advise segment alone, entered at prune_advices (P4 tests)."""
    builder = StateGraph(PipeState)
    add_advise_segment(builder, exit_target=END)
    builder.set_entry_point(PRUNE_ADVICES)
    return builder.compile()


def build_graph(on_stage: StageCallback | None = None, jd_id: str | None = None):
    """The whole pipeline: one resume + one JD -> one Report."""
    builder = StateGraph(PipeState)

    builder.add_node(PARSE_RESUME, _staged(parse_resume, STAGE_PARSING, on_stage, jd_id))
    builder.add_node(PARSE_JD, parse_jd)
    builder.add_node(PARSE_PROJECTS, parse_projects)
    builder.add_node(SCORE, _staged(score, STAGE_SCORING, on_stage, jd_id))
    builder.add_node(COVERAGE, coverage)
    builder.add_node(CHECK_HARD, check_hard)
    builder.add_node(ASSEMBLE, _assemble_staged(on_stage, jd_id))

    builder.set_entry_point(PARSE_RESUME)
    builder.add_edge(PARSE_RESUME, PARSE_JD)
    builder.add_edge(PARSE_JD, PARSE_PROJECTS)
    builder.add_edge(PARSE_PROJECTS, SCORE)
    builder.add_edge(SCORE, COVERAGE)
    builder.add_edge(COVERAGE, CHECK_HARD)
    builder.add_edge(CHECK_HARD, PRUNE_ADVICES)

    add_advise_segment(builder, exit_target=ASSEMBLE, on_stage=on_stage, jd_id=jd_id)

    builder.add_edge(ASSEMBLE, END)
    return builder.compile()


__all__ = [
    "ASSEMBLE",
    "DISPATCH_ADVISE",
    "PRUNE_ADVICES",
    "RECURSION_LIMIT",
    "REVIEW",
    "STAGE_ADVISING",
    "STAGE_DONE",
    "STAGE_FAILED",
    "STAGE_PARSING",
    "STAGE_SCORING",
    "add_advise_segment",
    "build_advise_graph",
    "build_graph",
]
