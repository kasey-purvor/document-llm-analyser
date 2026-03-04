# Sprint State: Custom Analyser

**Sprint Folder:** `.context/sprints/2026-02-25-custom-analyser/`
**Last Updated:** 2026-03-04
**Updated By:** Junior Developer (chunk 7 complete)
**Sprint Goal:** Build the custom analyser CLI tool from design spec to working software

## Status

🟢 On Track

## Chunk Progress

| Chunk | Plan | Status | Progress |
|-------|------|--------|----------|
| 01 — Project Setup & Configuration | [01-project-setup-configuration.md](implementation/01-project-setup-configuration.md) | ✅ Complete | ✅1-7 |
| 02 — Prompt & Response Pipeline | [02-prompt-response-pipeline.md](implementation/02-prompt-response-pipeline.md) | ✅ Complete | ✅1-5 |
| 03 — Database Layer | [03-database-layer.md](implementation/03-database-layer.md) | ✅ Complete | ✅1-8 |
| 04 — LLM Communication Layer | [04-llm-communication-layer.md](implementation/04-llm-communication-layer.md) | ✅ Complete | ✅1-7 |
| 05 — Output & Monitoring | [05-output-monitoring.md](implementation/05-output-monitoring.md) | ✅ Complete | ✅1-8 |
| 06 — Orchestrator | [06-orchestrator.md](implementation/06-orchestrator.md) | ✅ Complete | ✅1-9 |
| 07 — CLI & Console Interface | [07-cli-console-interface.md](implementation/07-cli-console-interface.md) | ✅ Complete | ✅1-9 |
| A — End-to-End Tests | — | 🔄 Scoped, awaiting chunk 7 | |

## Current Work

**Chunk:** 07 — CLI & Console Interface — ✅ Complete
**Tests:** 289 total passing (69 new CLI tests + 220 existing)
**Deliverables:**
- `custom_analyser/cli.py` — RunMode dataclass, _parse_args, _confirm, _display_config_diff, _resolve_run_mode, _display_preflight, _format_duration, _display_final_summary, ProgressDisplay class, main()
- `custom_analyser/__main__.py` — Rewritten to import and call cli.main()
- `custom_analyser/orchestrator.py` — Added PreflightResult.sample_documents/sample_prompt, RunResult.status
- `tests/test_cli.py` — 69 tests across 7 test classes (TestParseArgs, TestConfirm, TestDisplayConfigDiff, TestResolveRunMode, TestDisplayPreflight, TestDisplayFinalSummary, TestProgressDisplay, TestMain)

### Previous Chunk (06 — Orchestrator)
Complete + Reviewed. 41 orchestrator tests, 220 total passing. 4 post-review fixes applied.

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

## Blockers

- None

## Notes for Next Session

- Chunks 01–07 complete — 289 tests passing (220 existing + 69 new CLI tests: 13 parse_args + 5 confirm + 5 config_diff + 16 resolve_run_mode + 7 display_preflight + 9 display_final_summary + 6 progress_display + 8 (2 new orchestrator) + 6 main)
- Chunk 07 deliverables: cli.py (RunMode, _parse_args, _confirm, _display_config_diff, _resolve_run_mode, _display_preflight, _format_duration, _display_final_summary, ProgressDisplay, main). __main__.py rewritten. orchestrator.py additions (PreflightResult.sample_documents/sample_prompt, RunResult.status).
- Chunk 07 deviations: Console no_color=True instead of force_terminal=True for test assertions. Top-level imports instead of lazy imports in main().
- Previous: Chunks 01–06 had 220 tests passing
- Chunk 06 deliverables: orchestrator.py (5 dataclasses: CostEstimate, VersionStatus, PreflightResult, ProgressEvent, RunResult; 2 helpers: _extract_fields_from_sample, _check_array_in_path; Orchestrator class with __init__, close, preflight, get_resume_statuses, get_config_snapshot, get_run_metadata, run). Also fixed audit_client.update_run_record to filter on status="running".
- Chunk 06 deviations: ProgressEvent.error_type field added (plan-anticipated), SIGINT MockTransport double-wrapping fix, SIGINT run_status "interrupted" fix, audit_client.update_run_record status filter fix
- Chunk 06 post-review cleanup: removed dead alias, replaced custom _take with islice, fixed PreflightResult type annotation, consolidated retry backoff code. Deferred: disk read-back for aggregation (perf, not correctness).
- Chunk 05 code review: approved, no critical/important issues. 3 minor observations (FailureDetector None error_type edge case, Counter key accumulation over long runs, import placement in test file). No deviations from plan.
- Chunk 04 review deferred items (non-blocking): context-length check not gated to 400 (more defensive as-is), `_PROVIDER_BASE_URLS` empty-string fallback dead code (Pydantic validates provider), concurrency test only checks no crash, factory tests assert on private `_base_url`
- C3 non-blocking items still outstanding: `_extract_field` null ambiguity, `AuditClient.create_run_record` input mutation, `sample_documents` returns ObjectId in `_id`
