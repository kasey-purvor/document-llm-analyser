# Sprint State: Custom Analyser

**Sprint Folder:** `.context/sprints/2026-02-25-custom-analyser/`
**Last Updated:** 2026-03-04
**Updated By:** Implementer (chunk A complete, sprint done)
**Sprint Goal:** Build the custom analyser CLI tool from design spec to working software

## Status

✅ Sprint Complete

## Chunk Progress

| Chunk | Plan | Status | Progress |
|-------|------|--------|----------|
| 01 — Project Setup & Configuration | [01-project-setup-configuration.md](implementation/01-project-setup-configuration.md) | ✅ Complete | ✅1-7 |
| 02 — Prompt & Response Pipeline | [02-prompt-response-pipeline.md](implementation/02-prompt-response-pipeline.md) | ✅ Complete | ✅1-5 |
| 03 — Database Layer | [03-database-layer.md](implementation/03-database-layer.md) | ✅ Complete | ✅1-8 |
| 04 — LLM Communication Layer | [04-llm-communication-layer.md](implementation/04-llm-communication-layer.md) | ✅ Complete | ✅1-7 |
| 05 — Output & Monitoring | [05-output-monitoring.md](implementation/05-output-monitoring.md) | ✅ Complete | ✅1-8 |
| 06 — Orchestrator | [06-orchestrator.md](implementation/06-orchestrator.md) | ✅ Complete | ✅1-9 |
| 07 — CLI & Console Interface | [07-cli-console-interface.md](implementation/07-cli-console-interface.md) | ✅ Complete + Reviewed | ✅1-9 |
| A — End-to-End Tests | [0A-end-to-end-tests.md](implementation/0A-end-to-end-tests.md) | ✅ Complete | ✅1-5 |

## Current Work

**Chunk:** A — End-to-End Tests — ✅ Complete
**Tests:** 297 total (293 unit/integration + 4 E2E). E2E tests excluded from default `pytest` runs via `addopts`.
**Deliverables:**
- `tests/test_e2e.py` — 4 E2E scenarios (happy path, dry run, resume, context length exceeded)
- `pyproject.toml` — `e2e` marker registered, `addopts = "-m 'not e2e'"` to exclude from default runs

**No deviations.** All tasks executed as planned. E2E tests verified as correctly skipped when `OPENAI_API_KEY` not set, and correctly deselected from default `pytest` runs.

### Previous Chunk (07 — CLI & Console Interface)
Complete + Reviewed. 73 CLI/aggregator tests, 293 total passing. 6 review fixes applied.

## Deviations

| Task | Summary |
|------|---------|
| 7.2 | Parametrized hash test: `selection.*` cases initially failed with `KeyError` — `_minimal_config()` doesn't include `selection` key (Pydantic creates defaults). Junior fixed dot-path traversal to use `setdefault()` for intermediate dicts. Correct fix, no impact on test validity. Plan also predicted 36 tests but actual is 35 (miscounted parametrized function). |
| 1.4, 3.4 | Plan predicted 9 tests each for prompt builder Task 1 and response parser Task 3, but test code defines 8 functions each. Plan miscount, not missing tests. Total chunk 2 tests: 32 (not 34). |
| C3 1.5 | Existing parametrized config hash test for `selection.random_sample: True` failed after new `_validate_random_sample_requires_limit` validator was added. Junior fixed by adding `limit: 50` fixup in the test helper. Correct fix — test was using an invalid config combination. |
| C3 review | Code review found `fetch_documents` bug: `skip_doc_ids` silently overwrote any existing `_id` filter in the query. Implementer added test proving the bug, fixed with `$and` merge when `_id` already present. Also added `test_finds_highest_across_documents` for `detect_existing_results` multi-document edge case (test gap, code was correct). |
| C4 5.5 | `httpx.Timeout(connect=5.0, read=...)` requires all four params in installed httpx version. Junior added `write=5.0, pool=5.0`. Same outcome, no behavioral change. |
| C4 review | Code review found two bugs: (1) `_parse_http_response` — malformed 200 body (missing keys, empty choices) raised unclassified KeyError/IndexError bypassing worker retry logic. Implementer added try/except for KeyError/IndexError/TypeError, raises `LLMError("api_error", retriable=True)`. (2) `send()` only caught `TimeoutException` — other `httpx.TransportError` subclasses (DNS failure, connection reset) propagated unclassified. Implementer added second except clause for `TransportError`. 4 tests added (ConnectTimeout, ConnectError, malformed body, empty choices). |
| C6 8.1 | Three fixes: (1) Added `error_type: str | None` to ProgressEvent (plan-anticipated — `failure_detector.record()` expects error_type string, not human-readable message). (2) SIGINT test passed `MockTransport(handler)` to `_patch_provider` which wraps in MockTransport again — double wrapping. Fixed: pass raw handler. (3) SIGINT handler set `shutdown_event` but `run_status` stayed "completed". Added finally-block check to set "interrupted" when shutdown_event is set. |
| C6 9.1 | `audit_client.update_run_record` used `update_one({analysis_key, run_number})` — in resume scenario two records share the same key pair, so `update_one` hit the wrong record. Fixed by adding `status: "running"` to the filter. All 8 existing audit_client tests still pass. |
| C7 6.4 | Tests used `Console(file=buf, no_color=True, width=80)` instead of `force_terminal=True` as plan specified. Rich's `force_terminal=True` injects ANSI escape codes that split strings, breaking string assertions. `no_color=True` produces clean output. |
| C7 8.3 | Moved `Path`, `yaml`, `ValidationError`, `pymongo.errors`, `Console`, `Config`, `Orchestrator` imports to module top-level (plan had them as lazy imports inside `main()`). This also removed 4 redundant lazy `from rich.console import Console` inside display functions. |
| C7 review | Six review fixes: (1) Added `except YAMLError` to `main()` — malformed YAML showed raw traceback. (2) `_display_config_diff` filters operational keys via `_OPERATIONAL_KEYS` frozenset. (3) Removed redundant `run_mode.dry_run = args.dry_run` — `_resolve_run_mode` already sets it. (4) Moved 3 local imports from `_update_display()` hot path into `__init__` as `self._RichText`, `self._RichPanel`, `self._Group`. (5) High-cardinality display matches design.md: `(N unique values, count/total — pct%)` + `[high cardinality - see output file]`. (6) `result_aggregator.aggregate()` stores `unique_count` in `field_discovery` for high-cardinality fields. 4 new tests (1 aggregator + 3 CLI). |

## Blockers

- None

## Notes

- **All chunks complete** — 297 total tests (293 unit/integration + 4 E2E)
- E2E tests run with: `pytest -m e2e -o "addopts=" -v` (requires `OPENAI_API_KEY` + local MongoDB)
- E2E tests have not been run against real OpenAI API yet — verified only that they skip correctly when key is absent
- Deferred items (non-blocking, all chunks): `_extract_field` null ambiguity (C3), `AuditClient.create_run_record` input mutation (C3), `sample_documents` returns ObjectId in `_id` (C3), context-length check gating (C4), `_PROVIDER_BASE_URLS` dead code (C4), disk read-back for aggregation (C6 perf)
