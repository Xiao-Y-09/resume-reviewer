# ResumeReviewer — One System, Three Task-Orchestration Strategies

A resume-vs-JD fit analysis tool: upload one resume (PDF) and multiple job
descriptions, get a ranked overview plus per-JD reports with scored
requirements, evidence-backed suggestions, and a hard-requirement checklist.

**Stack:** React + Vite + Tailwind · FastAPI · LangGraph · local Ollama
(qwen2.5:14b + bge-m3)

## Why three versions?

All three versions share the same frontend and analysis pipeline (P1–P6):
deterministic scoring (keyword + embedding), parallel LLM advice generation
(LangGraph Send fan-out), a deterministic review loop with precise re-dispatch,
and evidence-by-reference to prevent fabricated citations.

They differ **only in the runner** — how the backend drives analysis tasks:

| Version | Strategy | Behavior |
|---|---|---|
| [version-a](./version-a) | Serial queue (single background thread) | JDs processed one at a time, FIFO; simplest and most predictable |
| [version-b](./version-b) | Thread pool (bounded parallelism) | JDs run concurrently up to a cap; exposed and fixed a real check-then-act race in the parse cache |
| [version-c](./version-c) | SQLite queue + independent worker process | Tasks survive backend restarts; worker can crash and resume from the queue |

The point of the comparison: where the "run it again" decision lives
(orchestration-in-graph vs. orchestration-in-harness vs. persistent queue)
changes debuggability, fault tolerance, and throughput — with identical
business logic.

## Design principles

- **LLM generates, deterministic code judges.** Scores, verdicts, coverage
  analysis, and review checks never call an LLM.
- **Evidence by reference.** The LLM outputs citation IDs only; code backfills
  the original text. Invalid IDs degrade gracefully instead of fabricating.
- **Single LLM entry point** (`llm_client.py`), swappable backend.
- **Grep-verifiable architecture rules** enforced per phase.

## Running locally

Requires Python 3.11+, Node 20+, and Ollama with `qwen2.5:14b` and `bge-m3`
pulled. Each version directory contains its full build manual
(`ResumeInsight_Build_Manual_*.md`) with setup, phase-by-phase construction
steps, and the acceptance checklist. Provide your own resume PDF and JD text
files for live runs.

## Provenance

Built as a systems-architecture exercise: specs were converged through
structured requirements sessions, then executed phase-by-phase by an
autonomous coding agent against grep-verifiable constraints and pytest
gates (194+ tests per version). The build manuals in each directory are the
exact instructions the agent ran.
