"""P5: the facade drives the whole graph and reports progress honestly."""

from __future__ import annotations

import json

import pytest

from pipeline import api
from pipeline.constants import EMBED_DIM
from pipeline.models import Report
from pipeline.tools import cache, pdf_reader, report_store

RESUME_LINES = [
    "Senior Backend Engineer, Acme (2020-2024)",
    "Built a Kafka ingestion pipeline handling 2M events per day",
    "Cut p99 latency from 800ms to 120ms with a Redis cache",
    "Python, Go, PostgreSQL, Kafka, Kubernetes",
]

JD_TEXT = "We need a backend engineer. Python is required. Kubernetes preferred."

RESUME_REPLY = json.dumps(
    [
        {"text": RESUME_LINES[1], "section": "experience"},
        {"text": RESUME_LINES[2], "section": "experience"},
        {"text": RESUME_LINES[3], "section": "skills"},
    ]
)
JD_REPLY = json.dumps(
    [
        {"skill": "Python", "weight": "hard", "keywords": ["python", "py3"]},
        {"skill": "Kubernetes", "weight": "nice", "keywords": ["kubernetes", "k8s"]},
    ]
)
PROJECTS_REPLY = json.dumps(
    [{"name": "Radar", "description": "A Kafka-backed build dashboard"}]
)


def _advise_reply(req_id: str) -> str:
    return json.dumps(
        {
            "req_id": req_id,
            "explanation": "The resume covers the tool but not the outcome.",
            "suggestion": "Add a measurable result.",
            "refs": ["B1"],
        }
    )


def _overall_reply(gaps) -> str:
    return json.dumps(
        {
            "summary": "A reasonable fit with one clear gap.",
            "add_suggestions": [
                {"req_id": gap, "suggestion": f"Add a bullet for {gap}.", "refs": ["B1"]}
                for gap in gaps
            ],
            "refs": ["B1"],
        }
    )


@pytest.fixture
def stubbed_pipeline(tmp_path, monkeypatch, chat_spy):
    """Everything external faked: PDF text, embeddings, and the model."""
    monkeypatch.setattr(report_store, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(RESUME_LINES))

    def fake_embed(text: str) -> list[float]:
        # "python" lands near the requirement text that mentions python
        seed = 1.0 if "ython" in text else 0.2
        return [seed] + [0.3] * (EMBED_DIM - 1)

    monkeypatch.setattr(cache, "cached_embed", fake_embed)

    gaps: list[str] = []

    def handler(prompt: str) -> str:
        if "RESUME LINES:" in prompt:
            return RESUME_REPLY
        if "JOB DESCRIPTION:" in prompt:
            return JD_REPLY
        if "PROJECT DOCUMENT:" in prompt:
            return PROJECTS_REPLY
        if "overall verdict" in prompt:
            return _overall_reply(gaps)
        for req_id in ("R1", "R2", "R3"):
            if f"REQUIREMENT {req_id} [" in prompt:
                return _advise_reply(req_id)
        raise AssertionError(f"unexpected prompt: {prompt[:120]}")

    chat_spy.handler = handler

    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.7 stub")

    return {
        "resume": resume,
        "reports_dir": tmp_path / "reports",
        "gaps": gaps,
        "spy": chat_spy,
        "tmp": tmp_path,
    }


class StageRecorder:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def __call__(self, jd_id: str, stage: str) -> None:
        self.calls.append((jd_id, stage))

    @property
    def stages(self) -> list[str]:
        return [stage for _jd, stage in self.calls]


# --------------------------------------------------------------------------
def test_full_run_produces_a_report(stubbed_pipeline):
    report = api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )

    assert isinstance(report, Report)
    assert report.jd_id == "jd1"
    assert report.item_scores, "scoring ran"
    assert report.hard_checklist, "the hard checklist was built"
    assert report.per_bullet, "per-bullet advice was grouped"
    assert report.overall.summary


def test_stages_are_reported_in_order(stubbed_pipeline):
    recorder = StageRecorder()

    api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
        on_stage=recorder,
    )

    # advising may repeat if review rebounds; collapse repeats before comparing
    ordered: list[str] = []
    for stage in recorder.stages:
        if not ordered or ordered[-1] != stage:
            ordered.append(stage)

    assert ordered == ["parsing", "scoring", "advising", "done"]
    assert {jd for jd, _ in recorder.calls} == {"jd1"}


def test_report_lands_on_disk_and_deserialises(stubbed_pipeline):
    api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )

    path = stubbed_pipeline["reports_dir"] / "task-1_jd1.json"
    assert path.is_file()

    restored = Report.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert restored.jd_id == "jd1"
    assert restored.per_bullet


def test_evidence_in_the_report_is_traceable_to_a_parsed_bullet(stubbed_pipeline):
    """Iron rule 2 end to end: every evidence text is real resume text."""
    report = api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )

    bullet_texts = {row.bullet_text for row in report.per_bullet}
    seen = 0
    for row in report.per_bullet:
        for related in row.related:
            for evidence in related.evidences:
                assert evidence.text in bullet_texts or evidence.ref.startswith(("R", "P"))
                seen += 1
    assert seen, "the report actually carried evidence"


def test_projects_file_is_parsed_when_supplied(stubbed_pipeline):
    projects = stubbed_pipeline["tmp"] / "projects.md"
    projects.write_text("# Radar\nA Kafka-backed build dashboard\n", encoding="utf-8")

    api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=str(projects),
    )

    assert any(
        "PROJECT DOCUMENT:" in prompt for prompt in stubbed_pipeline["spy"].calls
    )


def test_second_jd_of_the_same_task_does_not_reparse_the_resume(stubbed_pipeline):
    """The caching acceptance, measured through the public entry point."""
    spy = stubbed_pipeline["spy"]

    api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )
    first_resume_calls = len(
        [p for p in spy.calls if "RESUME LINES:" in p]
    )
    assert first_resume_calls == 1

    api.run_analysis(
        task_id="task-1",
        jd_id="jd2",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )

    assert len([p for p in spy.calls if "RESUME LINES:" in p]) == 1, (
        "the second JD must reuse the parsed resume"
    )


def _vary_jd_requirements(stubbed_pipeline):
    """Make the model answer the JD prompt differently every time.

    Any run that actually re-parses the JD then scores differently, so a
    stable score can only come from the cache."""
    spy = stubbed_pipeline["spy"]
    original = spy.handler
    calls = {"n": 0}

    sets = [
        [{"skill": "Python", "weight": "hard", "keywords": ["python", "py3"]}],
        [
            {"skill": "Python", "weight": "nice", "keywords": ["python", "py3"]},
            {"skill": "Rust", "weight": "hard", "keywords": ["rust", "cargo"]},
        ],
        [
            {"skill": "Kafka", "weight": "hard", "keywords": ["kafka", "streaming"]},
            {"skill": "Rust", "weight": "hard", "keywords": ["rust", "cargo"]},
            {"skill": "Go", "weight": "nice", "keywords": ["golang", "go1"]},
        ],
    ]

    def handler(prompt: str) -> str:
        if "JOB DESCRIPTION:" in prompt:
            reply = sets[min(calls["n"], len(sets) - 1)]
            calls["n"] += 1
            return json.dumps(reply)
        return original(prompt)

    spy.handler = handler
    return calls


def test_same_jd_rerun_reproduces_the_same_score(stubbed_pipeline):
    """The point of caching parse_jd: a re-run lands on the same number."""
    calls = _vary_jd_requirements(stubbed_pipeline)

    def run():
        return api.run_analysis(
            task_id="task-repro",
            jd_id="jd1",
            resume_path=str(stubbed_pipeline["resume"]),
            jd_raw=JD_TEXT,
            projects_path=None,
        )

    first = run()
    second = run()

    assert calls["n"] == 1, "the JD must have been parsed exactly once"
    assert second.total_score == first.total_score
    assert [i.model_dump() for i in second.item_scores] == [
        i.model_dump() for i in first.item_scores
    ]
    assert second.coverage.model_dump() == first.coverage.model_dump()


def test_a_second_jd_slot_with_identical_text_reuses_the_parse(stubbed_pipeline):
    """Two JD slots holding the same text score identically, and cost one parse."""
    calls = _vary_jd_requirements(stubbed_pipeline)

    def run(jd_id):
        return api.run_analysis(
            task_id="task-dup",
            jd_id=jd_id,
            resume_path=str(stubbed_pipeline["resume"]),
            jd_raw=JD_TEXT,
            projects_path=None,
        )

    first = run("jd1")
    second = run("jd2")

    assert calls["n"] == 1
    assert second.total_score == first.total_score


def test_the_varying_stub_really_would_change_the_score(stubbed_pipeline):
    """Control: without a shared cache the same stub yields different scores.

    Without this, the reproducibility tests above could pass on a stub that
    happens to be constant."""
    calls = _vary_jd_requirements(stubbed_pipeline)

    def run(task_id):
        return api.run_analysis(
            task_id=task_id,
            jd_id="jd1",
            resume_path=str(stubbed_pipeline["resume"]),
            jd_raw=JD_TEXT,
            projects_path=None,
        )

    first = run("task-a")
    second = run("task-b")  # separate task -> separate cache -> re-parsed

    assert calls["n"] == 2
    assert second.total_score != first.total_score


def test_failure_reports_failed_and_re_raises(stubbed_pipeline, monkeypatch):
    recorder = StageRecorder()

    def boom(_path):
        raise ValueError(pdf_reader.SCANNED_PDF_MESSAGE)

    monkeypatch.setattr(pdf_reader, "read_lines", boom)

    with pytest.raises(ValueError, match="scanned or empty"):
        api.run_analysis(
            task_id="task-1",
            jd_id="jd1",
            resume_path=str(stubbed_pipeline["resume"]),
            jd_raw=JD_TEXT,
            projects_path=None,
            on_stage=recorder,
        )

    assert recorder.stages[-1] == "failed"
    assert "done" not in recorder.stages


def test_review_failure_still_returns_a_report(stubbed_pipeline):
    """A permanently unhappy review must not deadlock the run."""
    spy = stubbed_pipeline["spy"]
    original = spy.handler

    def handler(prompt: str) -> str:
        if "REQUIREMENT R1 [" in prompt:
            return json.dumps(
                {
                    "req_id": "R1",
                    "explanation": "e",
                    "suggestion": "s",
                    "refs": ["B99"],  # never resolves
                }
            )
        return original(prompt)

    spy.handler = handler

    report = api.run_analysis(
        task_id="task-1",
        jd_id="jd1",
        resume_path=str(stubbed_pipeline["resume"]),
        jd_raw=JD_TEXT,
        projects_path=None,
    )

    assert report.review_passed is False, "the report says so rather than hiding it"
