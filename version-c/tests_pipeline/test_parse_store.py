"""P2: parsed artifacts are content-addressed, so a task parses a resume once.

This is the mechanism behind "N JDs, one resume parse" — the acceptance item
"同任务第 2 个 JD 不再调 parse_resume(计数 0)".
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from pipeline.nodes.parse_resume import parse_resume
from pipeline.tools import parse_store, pdf_reader
from pipeline.tools.cache import cache_key
from pipeline.tools.json_io import JSONParseError

RESUME_LINES = [
    "Built a Kafka-based ingestion pipeline handling 2M events/day.",
    "Mentored three junior engineers through their first on-call rotation.",
]

REPLY = json.dumps(
    [
        {"text": RESUME_LINES[0], "section": "experience"},
        {"text": RESUME_LINES[1], "section": "experience"},
    ]
)


def _fake_pdf(tmp_path, monkeypatch, name="resume.pdf", content=b"%PDF-1.7 resume-A"):
    path = tmp_path / name
    path.write_bytes(content)
    monkeypatch.setattr(pdf_reader, "read_lines", lambda _p: list(RESUME_LINES))
    return path


# --------------------------------------------------------------------------
# store primitives
# --------------------------------------------------------------------------
def test_save_load_roundtrip():
    key = cache_key("hello")
    saved = parse_store.save_parsed("task-1", "resume", key, [{"a": 1}])

    assert saved.is_file()
    assert parse_store.load_parsed("task-1", "resume", key) == [{"a": 1}]


def test_path_layout_uses_kind_and_key_prefix():
    key = cache_key("hello")
    path = parse_store.parsed_path("task-1", "resume", key)

    assert path.name == f"resume_{key[:12]}.json"
    assert path.parent.name == "parsed"
    assert path.parent.parent.name == "task-1"


def test_load_miss_returns_none():
    assert parse_store.load_parsed("task-1", "resume", cache_key("nope")) is None


def test_corrupt_artifact_is_a_miss_not_a_crash():
    key = cache_key("hello")
    path = parse_store.parsed_path("task-1", "resume", key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")

    assert parse_store.load_parsed("task-1", "resume", key) is None


# --------------------------------------------------------------------------
# the reuse behaviour that matters
# --------------------------------------------------------------------------
def test_second_jd_of_same_task_does_not_reparse_the_resume(tmp_path, monkeypatch, chat_spy):
    pdf = _fake_pdf(tmp_path, monkeypatch)
    chat_spy.returns(REPLY)

    first = parse_resume({"task_id": "task-1", "jd_id": "jd1", "resume_path": str(pdf)})
    assert chat_spy.count == 1

    second = parse_resume({"task_id": "task-1", "jd_id": "jd2", "resume_path": str(pdf)})

    assert chat_spy.count == 1, "second JD must reuse the parsed resume"
    assert [b.model_dump() for b in second["bullets"]] == [
        b.model_dump() for b in first["bullets"]
    ]


def test_reuse_survives_a_renamed_file(tmp_path, monkeypatch, chat_spy):
    """Addressing is by content, not filename (iron rule 9)."""
    original = _fake_pdf(tmp_path, monkeypatch, "original.pdf")
    chat_spy.returns(REPLY)
    parse_resume({"task_id": "task-1", "resume_path": str(original)})
    assert chat_spy.count == 1

    renamed = _fake_pdf(tmp_path, monkeypatch, "renamed.pdf", b"%PDF-1.7 resume-A")
    parse_resume({"task_id": "task-1", "resume_path": str(renamed)})

    assert chat_spy.count == 1, "same bytes, different name -> still a hit"


def test_different_content_reparses(tmp_path, monkeypatch, chat_spy):
    first_pdf = _fake_pdf(tmp_path, monkeypatch, "a.pdf", b"%PDF-1.7 resume-A")
    chat_spy.returns(REPLY)
    parse_resume({"task_id": "task-1", "resume_path": str(first_pdf)})

    other_pdf = _fake_pdf(tmp_path, monkeypatch, "b.pdf", b"%PDF-1.7 resume-B-different")
    parse_resume({"task_id": "task-1", "resume_path": str(other_pdf)})

    assert chat_spy.count == 2


def test_other_task_does_not_share_the_artifact(tmp_path, monkeypatch, chat_spy):
    """Tasks are the isolation unit; one upload must not leak into another."""
    pdf = _fake_pdf(tmp_path, monkeypatch)
    chat_spy.returns(REPLY)

    parse_resume({"task_id": "task-1", "resume_path": str(pdf)})
    parse_resume({"task_id": "task-2", "resume_path": str(pdf)})

    assert chat_spy.count == 2


# --------------------------------------------------------------------------
# concurrency: "once, not N times" must not be a matter of timing
#
# Check-load-miss, compute, write is three steps. Two threads asking for the
# same artifact at the same moment both used to miss and both used to call the
# model. Single-worker deployments never hit it; two JDs started together do.
# --------------------------------------------------------------------------
def _run_together(target, count=2, timeout=10.0):
    """Start `count` threads that all pass a barrier before doing the work."""
    ready = threading.Barrier(count, timeout=timeout)
    results: list = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def body(index: int) -> None:
        try:
            ready.wait()
            value = target(index)
        except BaseException as exc:  # noqa: BLE001 - reported to the test
            with lock:
                errors.append(exc)
        else:
            with lock:
                results.append(value)

    threads = [threading.Thread(target=body, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=timeout)
        assert not thread.is_alive(), "a thread never finished; the lock deadlocked"

    assert not errors, f"threads raised: {errors!r}"
    return results


def test_two_threads_requesting_one_parse_call_the_model_once(
    tmp_path, monkeypatch, chat_spy
):
    """The regression this lock exists for."""
    pdf = _fake_pdf(tmp_path, monkeypatch)

    def slow_reply(_prompt: str) -> str:
        time.sleep(0.05)  # widen the window a missing lock would fall into
        return REPLY

    chat_spy.handler = slow_reply

    results = _run_together(
        lambda i: parse_resume(
            {"task_id": "task-1", "jd_id": f"jd{i + 1}", "resume_path": str(pdf)}
        )
    )

    assert chat_spy.count == 1, "the resume was parsed twice"
    assert len(results) == 2
    first, second = ([b.model_dump() for b in r["bullets"]] for r in results)
    assert first == second, "the two JDs got different bullets"

    # one artifact, and no writer left its temp file behind
    parsed = sorted(p.name for p in parse_store.parsed_dir("task-1").iterdir())
    key = cache_key(pdf.read_bytes())
    assert parsed == [f"resume_{key[:12]}.json"]


def test_the_lock_is_per_artifact_not_global(tmp_path, monkeypatch, chat_spy):
    """Granularity is (task_id, kind, key), so unrelated parses stay parallel.

    The barrier inside `compute` only clears if both threads are inside their
    own computation at once — one coarse lock would hold thread B outside and
    time the barrier out."""
    first = _fake_pdf(tmp_path, monkeypatch, "a.pdf", b"%PDF-1.7 resume-A")
    other = _fake_pdf(tmp_path, monkeypatch, "b.pdf", b"%PDF-1.7 resume-B-different")

    both_inside = threading.Barrier(2, timeout=5.0)

    def handler(_prompt: str) -> str:
        both_inside.wait()
        return REPLY

    chat_spy.handler = handler

    _run_together(
        lambda i: parse_resume(
            {"task_id": "task-1", "resume_path": str([first, other][i])}
        )
    )

    assert chat_spy.count == 2, "two different resumes must both be parsed"


def test_concurrent_parses_of_different_tasks_do_not_serialise(
    tmp_path, monkeypatch, chat_spy
):
    """Same document, different tasks: still two independent artifacts."""
    pdf = _fake_pdf(tmp_path, monkeypatch)

    both_inside = threading.Barrier(2, timeout=5.0)

    def handler(_prompt: str) -> str:
        both_inside.wait()
        return REPLY

    chat_spy.handler = handler

    _run_together(
        lambda i: parse_resume({"task_id": f"task-{i}", "resume_path": str(pdf)})
    )

    assert chat_spy.count == 2


def test_a_failed_parse_stores_nothing_and_the_next_caller_retries(
    tmp_path, monkeypatch, chat_spy
):
    """A held lock must not outlive a failure, and no half-artifact may land."""
    pdf = _fake_pdf(tmp_path, monkeypatch)

    attempts: list[int] = []

    def handler(_prompt: str) -> str:
        attempts.append(1)
        if len(attempts) <= 2:  # the node retries bad JSON once itself
            raise RuntimeError("model exploded")
        return REPLY

    chat_spy.handler = handler
    state = {"task_id": "task-1", "resume_path": str(pdf)}

    with pytest.raises(JSONParseError):
        parse_resume(state)

    key = cache_key(pdf.read_bytes())
    assert parse_store.load_parsed("task-1", "resume", key) is None

    parsed_dir = parse_store.parsed_dir("task-1")
    leftovers = [p.name for p in parsed_dir.iterdir()] if parsed_dir.is_dir() else []
    assert leftovers == [], f"a failed parse left files behind: {leftovers}"

    # the lock was released, so the retry gets through rather than hanging
    result = parse_resume(state)
    assert len(result["bullets"]) == len(RESUME_LINES)
    assert parse_store.load_parsed("task-1", "resume", key) is not None
