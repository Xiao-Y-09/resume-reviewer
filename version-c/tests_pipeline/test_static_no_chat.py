"""Iron rule 1, enforced against the source text itself.

Scoring and judgement must be reproducible from the inputs alone. The cheapest
durable guarantee is that these files cannot even name the chat entry point —
so this test reads them and looks for the string. It is deliberately blunt: a
comment mentioning it fails too, which keeps the rule impossible to erode.
"""

from __future__ import annotations

from pathlib import Path

import pytest

NODES_DIR = Path(__file__).resolve().parents[1] / "pipeline" / "nodes"

# review.py joins this list in P4; it is checked as soon as it exists.
DETERMINISTIC_NODES = ["scorer.py", "coverage.py", "check_hard.py", "review.py"]

FORBIDDEN = "chat"


@pytest.mark.parametrize("filename", DETERMINISTIC_NODES)
def test_deterministic_node_never_mentions_the_chat_entry_point(filename):
    path = NODES_DIR / filename
    if not path.is_file():
        pytest.skip(f"{filename} does not exist yet (arrives in a later phase)")

    source = path.read_text(encoding="utf-8")
    offenders = [
        f"{filename}:{number}: {line.strip()}"
        for number, line in enumerate(source.splitlines(), start=1)
        if FORBIDDEN in line
    ]

    assert not offenders, "iron rule 1 violated:\n" + "\n".join(offenders)


def test_the_three_phase_three_nodes_exist():
    for filename in ("scorer.py", "coverage.py", "check_hard.py"):
        assert (NODES_DIR / filename).is_file(), f"missing {filename}"


def test_deterministic_nodes_do_not_import_the_llm_client():
    """Belt and braces: no indirect route to the model either."""
    for filename in DETERMINISTIC_NODES:
        path = NODES_DIR / filename
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        assert "llm_client" not in source, f"{filename} imports the model client"
