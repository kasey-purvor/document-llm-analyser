# Custom Analyser — Project Guide

## What This Is

A CLI tool for batch document analysis. Queries documents from MongoDB, sends each to an LLM with a custom prompt, stores results back to MongoDB and disk. See `.context/project/design.md` for full behaviour specification.

## Design Documents

All design context lives in `.context/project/`. Read these before making any changes:

| File | Purpose |
|------|---------|
| `.context/project/design.md` | **What** we're building — behaviour, workflows, CLI, business rules |
| `.context/project/architecture.md` | **How** it's built — decisions, rationale, constraints. Read alongside the canonical D2 diagrams for structural understanding |
| `.context/project/data.md` | **What the data looks like** — schemas, models, contracts, examples |
| `.context/project/*.d2` | **Canonical diagrams** — component structure, data flow. D2 source (machine-readable) + rendered PNGs (human-readable) |

Sprint progress is tracked in `.context/ACTIVE-SPRINT` (points to the current sprint folder).

## Key Constraints (Non-Negotiable)

These are architectural invariants. Do not violate them without explicit user approval:

- **Synchronous only** — no async/await anywhere. Threading via `ThreadPoolExecutor` for concurrency
- **Immediate per-document writes** — every document result is written to both MongoDB and disk as soon as it completes. This is the crash-safety guarantee
- **Atomic disk writes** — write to `.tmp`, fsync, then `os.rename()`. No partial files on crash
- **Old results are never destroyed** — disk preserves all versions indefinitely. MongoDB caps at 3 per analysis key
- **Flat module structure** — all modules at the package root, no nested subdirectory packages
- **Functions for stateless logic, classes for stateful** — only use classes when there is state to manage
- **Orchestrator never interacts with user** — it exposes phases as methods. The CLI handles all user I/O

## Tech Stack

| Tool | Version/Choice | Why |
|------|---------------|-----|
| Python | 3.11+ | Minimum version |
| MongoDB driver | `pymongo` | Thread-safe, synchronous |
| HTTP client | `httpx` | Explicit timeout model (connect vs read), connection pooling |
| Console output | `rich` | Progress bars, formatted tables, auto-degrades in non-TTY |
| Schema validation | `jsonschema` | Full JSON Schema support, no provider lock-in |
| Token counting | `tiktoken` | Cost estimation (approximate for non-OpenAI models) |
| Config parsing | YAML via `pyyaml` | Single config file drives all behaviour |
| Config validation | `pydantic` (v2) | Typed nested models, defaults, validation with clear error messages |
| Testing | `pytest` | Unit + integration + light E2E. Tests in `tests/` directory |
| Packaging | `pyproject.toml` | `pip install -e .` for local dev. Entry point: `python -m custom_analyser` |

## Project Structure

```
custom_analyser/           # Package root — flat module structure
  __main__.py              # Entry point (python -m custom_analyser)
  cli.py                   # Argument parsing, user interaction, console output
  orchestrator.py          # Pipeline coordination, phase methods
  config.py                # YAML loading, validation, defaults
  document_client.py       # MongoDB queries, field extraction, result write-back
  audit_client.py          # _analysis_runs collection (run records)
  llm_client.py            # API communication, error classification
  rate_limiter.py          # Token bucket RPM throttling
  prompt_builder.py        # Template + field substitution
  response_parser.py       # finish_reason check, JSON parsing
  schema_validator.py      # YAML schema → JSON Schema, response validation
  result_aggregator.py     # Post-processing stats
  result_writer.py         # Disk output (atomic writes)
  failure_detector.py      # Systemic failure detection (consecutive + rate)
tests/                     # Mirrors package structure
  test_config.py
  test_document_client.py
  ...
output/                    # Run output (gitignored)
.context/                  # Design documents and sprint tracking
  project/                 # Design docs + canonical diagrams (D2 + PNG)
  sprints/                 # Sprint folders with plans, implementation, state
```

## Development Environment

Conda environment: `document_llm_analyser` (Python 3.11)

```bash
# Create (first time only)
conda create -n document_llm_analyser python=3.11

# Activate
conda activate document_llm_analyser
```

## Running

```bash
# Setup (inside conda env)
pip install -e .

# Run
python -m custom_analyser --config analysis_config.yaml

# Tests
pytest
pytest tests/test_config.py -v    # Single module
```
