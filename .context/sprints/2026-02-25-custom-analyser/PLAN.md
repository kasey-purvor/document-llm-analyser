# Sprint Plan: Custom Analyser

**Sprint Goal:** Build the custom analyser CLI tool from design spec to working software
**Build Strategy:** Bottom-up — leaf components first, tested in isolation, then integration through orchestrator and CLI on top

## Chunks

| # | Name | Dependencies | Status |
|---|------|-------------|--------|
| 1 | Project Setup & Configuration | — | Not started |
| 2 | Prompt & Response Pipeline | 1 | Not started |
| 3 | Database Layer | 1 | Not started |
| 4 | LLM Communication Layer | 1 | Not started |
| 5 | Output & Monitoring | 1 | Not started |
| 6 | Orchestrator | 2, 3, 4, 5 | Scoped |
| 7 | CLI & Console Interface | 6 | Scoped |
| A | End-to-End Tests | 7 | Scoped |

## Chunk Descriptions

### Chunk 1: Project Setup & Configuration
Project scaffolding (pyproject.toml, package structure, entry point), test infrastructure (pytest, conftest, test directory), and the config loader built TDD-style as the first real component. Config covers YAML loading, validation, defaults, env var resolution, and the config hash mechanism. This chunk establishes the foundation everything else builds on — including proving the TDD workflow works.

### Chunk 2: Prompt & Response Pipeline
The stateless data transformation chain: prompt builder (template substitution, field formatting, JSON instruction auto-append), response parser (finish_reason check, JSON parsing), and schema validator (YAML-to-JSON-Schema translation, response validation via jsonschema). No external dependencies — pure input/output transformations.

### Chunk 3: Database Layer
MongoDB client: connection management, document queries with selection criteria, field extraction with dot-notation traversal, field coverage aggregation (server-side), result write-back with version cap enforcement, and existing results detection for version/resume logic.

### Chunk 4: LLM Communication Layer
LLMProvider protocol and OpenAICompatibleProvider implementation (httpx, provider-specific parameter mapping for reasoning models, error classification with retriability). Rate limiter (token bucket, thread-safe RPM throttling). These are the components that talk to the LLM API.

### Chunk 5: Output & Monitoring
Result writer (atomic disk writes via tmp+rename, directory structure creation, config snapshot). Failure detector (consecutive streak + error rate sliding window). Result aggregator (field discovery, value counts, numeric stats, custom aggregations).

### Chunk 6: Orchestrator
Pipeline coordination: preflight phase (returns PreflightResult), run phase (ThreadPoolExecutor concurrency, worker loop, progress events, retry logic with retriability checks). Run mode handling (normal, resume, overwrite, dry-run). Graceful shutdown (Ctrl+C). Wires all components from chunks 1-5 together.

### Chunk 7: CLI & Console Interface
Argument parsing (__main__.py + cli.py), rich console output (pre-flight summary, live progress display, final summary with aggregation), user interaction (confirmation prompts, resume/overwrite decisions). Thin layer that sequences orchestrator phases with user I/O between them.

### Chunk A: End-to-End Tests
Real API calls against OpenAI (gpt-4o-mini) with real MongoDB. Exercises the full pipeline from CLI entry point through to verified results on disk and in the database. Marked with `@pytest.mark.e2e` and excluded from default test runs. Four scenarios: happy path, dry run, resume, and context length exceeded.

## Chunk 01 Scope: Project Setup & Configuration

### What Gets Built

**Project scaffolding:**
- Conda environment `document_llm_analyser` with Python 3.11 (`conda create -n document_llm_analyser python=3.11`). All project work happens inside this environment.
- `pyproject.toml` with all project dependencies declared upfront (pymongo, httpx, rich, jsonschema, tiktoken, pyyaml, pydantic, pytest). Standard Python project — `pip install -e .` for local dev, `python -m custom_analyser` entry point.
- `custom_analyser/` package directory with `__init__.py` and `__main__.py` (minimal entry point stub — just enough to prove `python -m custom_analyser` runs)
- `tests/` directory with `conftest.py`

**Test infrastructure:**
- pytest configured in pyproject.toml (test paths, any standard options)
- `tests/conftest.py` with a `write_config` fixture: takes a dict, writes it as YAML to a temp file (via pytest's built-in `tmp_path`), returns the path. This eliminates boilerplate in config tests and is available to all future test modules.
- Test data lives inline in test functions, not in shared fixture files.

**Config loader (`custom_analyser/config.py`):**
- `load_config(path) -> Config` — reads YAML file, validates via Pydantic, returns typed Config model. Raises clear errors on invalid config.
- `Config` — Pydantic v2 model with nested models for each config section (database, selection, llm, api, processing, logging, pricing). All fields typed with defaults per `data.md` Section 2. Required fields enforced by Pydantic.
- `Config.analysis_hash() -> str` — computes SHA-256 hex digest of analysis-affecting fields only. Canonical serialization: extract hashed fields into a dict, `json.dumps(sort_keys=True, separators=(",", ":"))`, full 64-char hex digest. See `design.md` Section 3 (Config Hash) for which fields are hashed vs excluded.
- The config loader validates that the config file is well-formed and all values are valid types/ranges. It does NOT validate runtime readiness (env vars exist, MongoDB reachable, etc.) — that's the responsibility of the components that use those values.
- `example_config.yaml` at the project root — shows every config field with sensible defaults and comments. Must validate cleanly through `load_config()`.

**Built with TDD:** Config loader is the first real component. Tests written first, implementation follows. This proves the TDD workflow (pytest + conftest fixture + test structure) works end-to-end before any other chunk starts.

### What's NOT in Scope

- No module stubs for other components (chunks 2-7 create their own modules)
- No env var resolution or runtime validation (components handle their own)
- No CLI argument parsing (chunk 7)
- No output directory creation (chunk 5)

### Reference

- Config field definitions: `data.md` Section 2 (complete schema with types, defaults, constraints)
- Config hash fields: `design.md` Section 3 (Config Hash)
- Hash mechanism: `architecture.md` Section 2.9
- Output schema YAML syntax: `data.md` Section 2.6
- Custom aggregation config syntax: `data.md` Section 2.12

## Chunk 02 Scope: Prompt & Response Pipeline

### What Gets Built

Three stateless components with no external dependencies — pure input/output transformations. All built TDD.

**Prompt Builder (`custom_analyser/prompt_builder.py`):**
- `build_prompt(template, source_fields, field_format, output_schema) -> str` — performs `str.replace()` substitution for `{document}` and `{schema}` placeholders. Formats fields as `key_value` or `json` per config. Appends `"\n\nRespond with valid JSON."` if the prompt text doesn't contain the word "JSON" (case-insensitive check).
- **Schema/prompt consistency validation:** `{schema}` in prompt + no `output_schema` → error. `output_schema` defined + no `{schema}` in prompt → error. Both present → substitute. Neither present → fine.
- No conversation history, no message splitting — single string in, single string out.

**Response Parser (`custom_analyser/response_parser.py`):**
- `parse_response(raw_response) -> ParsedResult` — checks `finish_reason` first: `"length"` means truncated → `truncated_response` error. Then parses `content` as JSON. Invalid JSON → `malformed_response` error. Returns the parsed dict on success.

**Schema Validator (`custom_analyser/schema_validator.py`):**
- `build_json_schema(output_schema_config) -> dict` — translates the simplified YAML schema syntax (see `data.md` Section 2.6) into a full JSON Schema dict. Supported types: string, number, integer, boolean, array, object. Supported constraints: enum, nested properties, items.
- `validate_response(parsed_result, json_schema) -> None | ValidationError` — validates via `jsonschema` library. Returns validation error details on failure.
- The JSON Schema is also what gets injected at the `{schema}` placeholder (as a string representation for the LLM to read).

### What's NOT in Scope

- LLM communication, HTTP calls, retry logic (chunk 4)
- MongoDB interaction (chunk 3)
- CLI output or user interaction (chunk 7)
- Config loading or validation (chunk 1 — these components receive already-validated config values)

### Builds On

- Chunk 1's Config model provides the typed config values these components consume (template, field_format, output_schema, etc.)
- Inter-component data contracts from `data.md` Section 4: PromptRequest (4.2), RawLLMResponse (4.3), ParsedResult (4.4)

### Reference

- Prompt template mechanism: `architecture.md` Section 2.6
- Schema validator: `architecture.md` Section 2.3
- Output schema YAML syntax: `data.md` Section 2.6
- Inter-component contracts: `data.md` Section 4.2–4.4

---

## Chunk 03 Scope: Database Layer

### What Gets Built

Two MongoDB client modules plus a config validation addition, all built TDD with a real local MongoDB instance.

**Config validation addition (`custom_analyser/config.py`):**
- Add a Pydantic model validator: `random_sample: true` with `limit: 0` is a validation error. Random sampling requires specifying how many documents to sample. This is a small addition to the existing config model from chunk 1.

**Document Client (`custom_analyser/document_client.py`):**

A class that manages all interactions with the source document collection. Constructor: `DocumentClient(db: pymongo.database.Database, collection_name: str)`.

Methods:
- `count_documents(query) -> int` — Count documents matching the selection query. Used for pre-flight summary.
- `check_field_coverage(fields, query) -> list[FieldCoverage]` — Single aggregation pipeline (`$match` → `$group` with per-field conditional counts using `$type != "missing"`). Returns per-field existence stats across all matched documents. Dot-notation fields work natively in MongoDB aggregation.
- `sample_documents(query, fields, limit=100) -> list[dict]` — Fetch up to 100 documents with projection limited to the configured fields. Used for two pre-flight purposes: array-in-path detection and cost estimation token counting. Single sample serves both.
- `detect_existing_results(analysis_key, query) -> ExistingResultsInfo | None` — Aggregation pipeline using `$objectToArray` on `_analysis.{key}` to find the highest `run_N` and its `config_hash`. Queries source documents (not the audit log). Returns `None` if no results exist.
- `get_resume_statuses(analysis_key, run_key, query) -> dict[str, str | None]` — `find()` with projection on `_analysis.{key}.{run_key}.status`. Returns mapping of `doc_id → status` (`"success"`, `"error"`, or `None` for unprocessed). Called during pre-flight for resume partitioning.
- `fetch_documents(query, fields, limit=0, random_sample=False, skip_doc_ids=None) -> list[Document]` — Fetches documents for processing. Normal mode: `find(query)` with projection and optional limit. Random mode: `aggregate([$match, $sample])`. `skip_doc_ids` excludes already-successful documents on resume. Extracts configured fields using dot-notation traversal.
- `write_result(doc_id, analysis_key, run_key, result, runs_to_unset=None) -> None` — Single `update_one` with `$set` for the new result at `_analysis.{key}.{run_key}` and `$unset` for old runs. The orchestrator calculates `runs_to_unset` during pre-flight and passes it in — the client doesn't determine version cap logic.

Private helpers:
- `_extract_field(document, field_path) -> any` — Dot-notation traversal. Splits on `.`, walks the dict. Returns the value at the end of the path, or `None` if any key is missing. If an array is encountered mid-path, returns `None` (extraction-time fallback for the rare case the pre-flight 100-doc sample missed an inconsistent document).
- `_build_field_coverage_pipeline(fields, query) -> list[dict]` — Builds the aggregation pipeline for `check_field_coverage`.
- `_build_existing_results_pipeline(analysis_key, query) -> list[dict]` — Builds the aggregation pipeline for `detect_existing_results`.

**Audit Client (`custom_analyser/audit_client.py`):**

A class that manages the `_analysis_runs` collection. Constructor: `AuditClient(db: pymongo.database.Database)`. Hardcodes collection name `_analysis_runs` internally.

Methods:
- `ensure_index() -> None` — Creates index `{ analysis_key: 1, run_number: -1 }` if it doesn't exist. Called once during run setup.
- `create_run_record(record) -> None` — `insert_one`. Called at run start with status `"running"`, config snapshot, started_at, cli_flags.
- `update_run_record(analysis_key, run_number, updates) -> None` — `update_one`. Called at completion/interruption with status, counts, tokens, cost, duration, completed_at.
- `get_config_snapshot(analysis_key, run_number) -> dict | None` — `find_one` returning the full `config_snapshot`. Used for resume mismatch diff display when the config hash doesn't match.
- `get_run_metadata(analysis_key, run_number) -> dict | None` — `find_one` returning run number, doc count, timestamp, status. Used for overwrite confirmation display.

**Test infrastructure (`tests/conftest.py` additions):**
- Session-scoped `mongo_client` fixture — connects to local MongoDB once per test session
- Function-scoped `test_db` fixture — creates a uniquely-named database for each test, drops it after. Returns a `pymongo.database.Database` object. Both `DocumentClient` and `AuditClient` tests use this same fixture pattern.

### What's NOT in Scope

- Orchestrator logic (chunk 6 — it calls these methods, but the coordination, worker loop, and decision-making are not built here)
- Result writer / disk output (chunk 5)
- LLM communication (chunk 4)
- CLI / user interaction (chunk 7)
- Cost estimation logic itself (chunk 6 — the document client just provides the sample, the orchestrator does the token counting)
- Array-in-path detection logic (the document client provides the sample and the extraction fallback; the pre-flight validation check that inspects the sample is orchestrator-level logic in chunk 6)

### Builds On

- Chunk 1's Config model provides typed config values (database settings, selection criteria, fields list, analysis_key)
- Inter-component data contracts from `data.md`: Document (4.1), FieldCoverage (4.5.1), VersionStatus (4.5.3)
- Per-document result schema from `data.md` Section 1
- Audit log record schema from `data.md` Section 5

### Reference

- Per-document result schema: `data.md` Section 1
- Config model (selection, database): `data.md` Sections 2.2–2.3
- Audit log record schema + index: `data.md` Section 5
- Connection management: `architecture.md` Section 5 (External Dependencies)
- Source-of-truth principle: `design.md` Section 13, `architecture.md` Section 6
- Version cap behaviour: `design.md` Section 4
- Resume workflow: `design.md` Section 7
- Field coverage: `design.md` Section 6 (step 2)
- Dot-notation array handling: `design.md` Section 3 (Field Extraction)
- Cost estimation sample: `design.md` Section 9

---

## Chunk 04 Scope: LLM Communication Layer

### What Gets Built

Two modules that handle all communication with LLM APIs, plus exception types for error handling. All built TDD. No real API calls in tests — httpx `MockTransport` provides canned HTTP responses.

**LLM Client (`custom_analyser/llm_client.py`):**

Exception classes:
- `LLMError` — per-document failure. Attributes: `error_type: str` (one of `timeout`, `rate_limit`, `api_error`, `context_length_exceeded`), `retriable: bool`, `message: str`. Raised by `send()` when an API call fails. The worker catches this for retry/record decisions.
- `FatalProviderError` — immediately fatal condition (HTTP 401/403). Attributes: `message: str`. Not caught by the worker — propagates to the orchestrator to stop the run.

Protocol:
- `LLMProvider` — `typing.Protocol` with a single method `send(prompt: str) -> RawLLMResponse`. Defines the contract that any provider implementation must satisfy.

Note on `RawLLMResponse`: The `send()` method returns the LLM-specific fields (content, finish_reason, input_tokens, output_tokens, model). It does NOT include `doc_id` — the provider is document-agnostic. The worker attaches `doc_id` to form the full `RawLLMResponse` contract from `data.md` Section 4.3. Within the LLM client module, `send()` can return a plain dataclass or NamedTuple with just the LLM fields — the Implementer decides the exact representation.

Implementation:
- `OpenAICompatibleProvider` — implements `LLMProvider`. Constructor takes: `api_key: str`, `base_url: str`, `timeout_seconds: int`, `model_id: str`, `temperature: float`, `max_tokens: int | None`, `reasoning_effort: str | None`, `provider: str`. Creates an `httpx.Client` with `Timeout(connect=5.0, read=timeout_seconds)`. Accepts an optional `http_client: httpx.Client` parameter for test injection — if provided, uses it instead of creating one.
  - `send(prompt: str) -> RawLLMResponse` — calls `_build_request_body()`, POSTs to `{base_url}/chat/completions`, classifies errors from HTTP response, extracts LLM fields from success response.
  - `close() -> None` — closes the `httpx.Client`.
  - `_build_request_body(prompt: str) -> dict` — builds the provider-specific request payload. Always includes: `model`, `messages: [{"role": "user", "content": prompt}]`, `response_format: {"type": "json_object"}`. Conditionally adds temperature (omitted for reasoning models), max_tokens/max_completion_tokens (provider-dependent for reasoning), and reasoning effort params (provider-dependent format). Branches on `self.provider` for the few fields that differ between OpenAI and OpenRouter.
  - `_parse_http_response(response: httpx.Response) -> RawLLMResponse` — extracts content, finish_reason, token usage, and model from the OpenAI-format JSON response body.
  - `_classify_error(error) -> LLMError | FatalProviderError` — maps HTTP status codes and response body content to error types. Timeout → `timeout`. 429 → `rate_limit`. 500/502/503 → `api_error`. 400 + context length indicators in body → `context_length_exceeded` (not retriable). 401/403 → `FatalProviderError`. Other 400-level → `api_error`. Context length detection is substring-based: checks for "maximum context length", "context_length_exceeded" in the error response body.

Factory:
- `create_provider(config: Config) -> LLMProvider` — reads `config.api.provider`, resolves API key from `os.environ[config.api.api_key_env_var]`, applies provider default base URLs when `config.api.base_url` is null (`openrouter` → `https://openrouter.ai/api/v1`, `openai` → `https://api.openai.com/v1`), creates `OpenAICompatibleProvider` with all settings.

**Rate Limiter (`custom_analyser/rate_limiter.py`):**

- `RateLimiter` — token bucket implementation. Constructor: `RateLimiter(requests_per_minute: int)`. RPM of 0 disables limiting.
  - `acquire() -> None` — blocks until a token is available, then consumes one. Thread-safe via `threading.Lock`. When RPM is 0, returns immediately (no-op). Uses lazy refill: on each call, calculates elapsed time since last refill, adds proportional tokens to the bucket (capped at max), then either consumes one or sleeps briefly and retries.
  - No background refill thread — refill is computed on access.

**Test infrastructure (`tests/conftest.py` additions):**
- A `mock_provider` or similar fixture that creates an `OpenAICompatibleProvider` with an injected `httpx.Client` using `httpx.MockTransport`. The fixture or helper makes it easy to set up canned HTTP responses (success, timeout, various error status codes) for different test scenarios. Exact fixture design is left to the Implementer.

### What's NOT in Scope

- Worker loop, retry logic, concurrency coordination (chunk 6 — orchestrator)
- Response parsing of LLM content (chunk 2 — response_parser already done)
- Prompt building (chunk 2 — prompt_builder already done)
- Failure detection / systemic error tracking (chunk 5 — failure_detector)
- Config loading or validation (chunk 1 — done)
- Real API calls in tests (too expensive, non-deterministic)

### Builds On

- Chunk 1's Config model provides typed `api.*` and `llm.*` settings
- Inter-component data contracts from `data.md`: RawLLMResponse (4.3) — LLM-specific fields returned by `send()`, `doc_id` attached by worker
- Error types from `data.md` Section 1.2 and retriability table from `design.md` Section 10

### Reference

- LLM provider abstraction: `architecture.md` Section 2.1
- Rate limiter: `architecture.md` Section 2.2
- httpx client: `architecture.md` Section 2.7
- Error classification and retriability: `architecture.md` Section 2.1, `design.md` Section 10
- Provider parameter mapping table: `architecture.md` Section 2.1
- API config fields: `data.md` Section 2.8
- LLM config fields: `data.md` Section 2.7
- Processing config (RPM): `data.md` Section 2.9

---

## Chunk 05 Scope: Output & Monitoring

### What Gets Built

Three leaf components with no dependencies on each other. All built TDD. No external services needed — FailureDetector and ResultAggregator are pure logic, ResultWriter only touches the filesystem.

**Failure Detector (`custom_analyser/failure_detector.py`):**

A class that monitors document completion events and detects systemic failure patterns. Constructor: `FailureDetector(consecutive_failure_limit: int, error_rate_window: int, error_rate_threshold: float)`.

Methods:
- `record(status: str, error_type: str | None = None) -> FatalCondition | None` — Record a completion event. Returns `None` to continue or a `FatalCondition` (dataclass with `reason: str` and `error_type: str`) when a threshold is breached.

Internal state:
- **Consecutive streak:** Tracks current count + current error type. Reset on any success or different error type. Triggers when streak reaches `consecutive_failure_limit`.
- **Error rate sliding window:** `collections.deque(maxlen=error_rate_window)` paired with a `collections.Counter` for O(1) per-type counts. Before appending to a full deque, decrement the evicted item's count; then append and increment. Only evaluates the threshold once the window has `error_rate_window` completions — not before.

Either mechanism triggering is sufficient to escalate to fatal.

Not thread-safe — called from the orchestrator's main coordination thread after receiving each worker's completion event, not from within worker threads.

**Result Writer (`custom_analyser/result_writer.py`):**

A class that handles all disk output. Constructor: `ResultWriter(analysis_key: str, run_number: int, base_dir: Path = Path.cwd())`. Computes and stores the run path internally: `base_dir / "output" / analysis_key / f"run_{run_number}"`.

Methods:
- `setup_run_directory(config_yaml: str) -> Path` — Creates `output/{key}/run_{N}/results/` directory tree. Writes `config.yaml` as a verbatim copy of the raw YAML config string. Returns the run directory path (needed by the orchestrator to configure the file-based log handler).
- `write_result(doc_id: str, result: dict) -> None` — Atomic write: serialize to JSON → write to `results/{doc_id}.json.tmp` → `fsync` file descriptor → `os.rename()` to `results/{doc_id}.json`. The result dict contains all fields from `data.md` Section 3.1 (doc_id, status, result, error, processed_at, config_hash, model, tokens, duration_ms, retries, source_fields, full_prompt) — the writer serializes whatever dict it receives.
- `write_aggregation(aggregation: dict) -> None` — Writes `aggregation.json` to the run directory. Plain write (not atomic — this is a one-shot post-processing step, not crash-recovery critical).

No logging setup — the writer creates the directory, the orchestrator configures Python's `logging.FileHandler` pointing at `{run_dir}/run.log`.

**Result Aggregator (`custom_analyser/result_aggregator.py`):**

A stateless function — no class needed (no state to manage).

- `aggregate(results: list[dict], run_number: int, total_count: int, error_count: int, custom_aggregations: list[dict] | None = None) -> dict` — Takes the list of successful result dicts (the `result` field from each successful document) and run metadata. Returns the complete `AggregationSummary` shape per `data.md` Section 4.8.

Auto-aggregation (single pass over results):
- **Field discovery:** Count presence of each field across results. Report count and percentage (over `success_count`).
- **Value counts:** For fields with ≤20 unique values, report `{value: count}`. Fields above the threshold are reported in field_discovery only (with unique count noted).
- **Numeric stats:** For numeric fields, compute min/max/mean.

Custom aggregations (one function per type):
- `_cross_tab(results, row_field, column_field) -> dict` — Cross-tabulate two fields into a matrix of counts.
- `_flatten_count(results, field) -> dict` — Flatten array values across all results and count occurrences.
- `_group_stats(results, group_by, stat_field) -> dict` — Min/max/mean of a numeric field grouped by a categorical field.

### What's NOT in Scope

- Orchestrator logic, worker loop, retry decisions (chunk 6)
- LLM communication (chunk 4)
- MongoDB interaction (chunks 1, 3)
- CLI / user interaction (chunk 7)
- Log file handler setup (orchestrator configures this using the path returned by `setup_run_directory`)
- Overwrite archive rename (orchestrator does `os.rename()` on old directory before calling `setup_run_directory`)

### Builds On

- Chunk 1's Config model provides typed config values (processing settings for FailureDetector, aggregation config for ResultAggregator)
- Per-document disk result schema: `data.md` Section 3.1
- AggregationSummary schema: `data.md` Section 4.8
- Custom aggregation config syntax: `data.md` Section 2.12
- FailureDetector spec: `architecture.md` Section 2.11

### Reference

- Atomic disk writes: `architecture.md` Section 6 (Key Constraints)
- Failure detection: `architecture.md` Section 2.11, `design.md` Section 10
- Aggregation behaviour: `design.md` Section 3 (Aggregations)
- Output directory structure: `design.md` Section 4
- Disk output schemas: `data.md` Section 3
- AggregationSummary contract: `data.md` Section 4.8
- Custom aggregation config: `data.md` Section 2.12
- Processing config (failure thresholds): `data.md` Section 2.9
- Logging setup: `architecture.md` Section 2.10

---

## Chunk 06 Scope: Orchestrator

### What Gets Built

The orchestrator module (`custom_analyser/orchestrator.py`) — the integration hub that wires all leaf components from chunks 1–5 into a pipeline. A single class with two main phases: pre-flight data gathering and document processing. Built TDD with real local MongoDB for integration tests and mocked LLM calls (via httpx MockTransport).

**Pre-requisite fix (already applied):** HTTP 402 → `FatalProviderError` added to `llm_client.py` error classification. OpenRouter returns 402 when credits are exhausted — previously fell through to retriable `api_error`. Architecture.md error table updated.

**Data contracts (defined in `custom_analyser/orchestrator.py`):**

Orchestrator-level data types that don't exist yet. These are produced by the orchestrator and consumed by the CLI. Defined as dataclasses in `orchestrator.py`, following the existing pattern where types live in the module that produces them (e.g., `Document` in `document_client.py`, `LLMResponse` in `llm_client.py`).

- `CostEstimate` — `data.md` Section 4.5.2. Fields: `sample_size: int`, `avg_input_tokens: int`, `estimated_output_tokens: int`, `total_estimated_tokens: int`, `estimated_cost: float`.
- `VersionStatus` — `data.md` Section 4.5.3. Fields: `has_existing_results: bool`, `latest_run_number: int | None`, `config_changed: bool`, `next_run_number: int`.
- `PreflightResult` — `data.md` Section 4.5. Fields: `document_count: int`, `field_coverage: dict[str, FieldCoverage]`, `cost_estimate: CostEstimate`, `version_status: VersionStatus`. Note: `DocumentClient.check_field_coverage()` returns `list[FieldCoverage]` — the orchestrator converts to a dict keyed by field name.
- `ProgressEvent` — `data.md` Section 4.6. Fields: `doc_id: str`, `status: str`, `duration_ms: int`, `error_message: str | None`, `tokens: dict`, `sequence_number: int`.
- `RunResult` — `data.md` Section 4.7. Fields: `run_number: int`, `success_count: int`, `error_count: int`, `skipped_count: int`, `total_duration_seconds: float`, `total_tokens: dict`, `total_cost: float`.

`PromptRequest` (`data.md` 4.2) is not built as a type — the worker has `doc_id` and builds `full_prompt` separately, so wrapping them adds no value. `AggregationSummary` (`data.md` 4.8) remains a plain dict returned by `aggregate()` — the consumer (ResultWriter) just serializes it to JSON, so a typed class adds no value over the documented dict shape.

**Orchestrator class (`custom_analyser/orchestrator.py`):**

Constructor: `Orchestrator(config: Config, config_yaml: str)`. Creates a `pymongo.MongoClient` from `os.environ[config.database.connection_env_var]`, resolves the database, creates `DocumentClient(db, config.database.collection)` and `AuditClient(db)`. Calls `audit_client.ensure_index()`. Stores config, raw YAML string, and precomputed `config.analysis_hash()`.

Public methods:

- `preflight() -> PreflightResult` — Gathers all data the CLI needs for the pre-flight summary. Steps: count documents (return early if 0), check field coverage (server-side aggregation), sample up to 100 documents, validate array-in-path on sample (raise if found), build prompts for sample and count tokens via tiktoken for cost estimation, detect existing results and build VersionStatus. Returns `PreflightResult` per `data.md` Section 4.5.

- `get_resume_statuses(run_key: str) -> dict[str, str | None]` — Thin wrapper around `document_client.get_resume_statuses()`. Called by the CLI only in resume mode to compute skip/retry/new counts for display. Separate from `preflight()` because it involves a per-document projection query that's unnecessary for non-resume runs.

- `get_config_snapshot(run_number: int) -> dict | None` — Thin wrapper around `audit_client.get_config_snapshot()`. Used by the CLI to display a config diff when resuming with a config mismatch.

- `get_run_metadata(run_number: int) -> dict | None` — Thin wrapper around `audit_client.get_run_metadata()`. Used by the CLI to display run details for overwrite confirmation.

- `run(run_number, *, skip_doc_ids=None, overwrite=False, cli_flags=None, resumed_from_run_number=None, on_progress=None) -> tuple[RunResult, AggregationSummary | None]` — The main processing method. All run-mode decisions are resolved by the CLI before calling this. Parameters:
  - `run_number: int` — which run this is (from PreflightResult.version_status)
  - `skip_doc_ids: set[str] | None` — doc IDs to skip on resume (already successful)
  - `overwrite: bool` — if True, archives old run directory before setup
  - `cli_flags: dict | None` — for the audit record
  - `resumed_from_run_number: int | None` — for the audit record
  - `on_progress: Callable[[ProgressEvent], None] | None` — callback for live progress updates, called from main thread after each document completes

  Returns `RunResult` + `AggregationSummary` (or None if no successful results). These are separate data contracts per `data.md` — the CLI renders them in different parts of the display.

  Internal flow:
  1. **Setup:** Create LLM provider (`create_provider(config)`), rate limiter, failure detector, result writer. If overwrite, archive old directory (`os.rename` to `run_N_archived_YYYYMMDDTHHMMSSZ/`). Call `result_writer.setup_run_directory(config_yaml)`. Configure `logging.FileHandler` at `{run_dir}/run.log` + `RichHandler` for console. Build JSON schema if `output_schema` configured. Create audit record (status `"running"`). Compute `runs_to_unset` for version cap.
  2. **Fetch:** `document_client.fetch_documents(query, fields, limit, random_sample, skip_doc_ids)`.
  3. **Process:** Iterative dispatch to `ThreadPoolExecutor` (see design decision below). Main thread collects completed futures, assigns sequence numbers, calls `on_progress` callback, feeds `failure_detector.record()`, checks for fatal conditions and shutdown flag.
  4. **Finalise:** Close LLM provider, aggregate results (if any successes), write aggregation.json, update audit record with final counts/status/duration, clean up logging handlers. Return `(RunResult, AggregationSummary | None)`.

- `close() -> None` — Closes the `MongoClient`. The LLM provider is created and closed within `run()`, not held across the orchestrator's lifetime.

**Worker function (closure inside `run()`):**

Defined as a closure capturing shared run context (provider, rate limiter, json schema, config, etc.). Takes a single `Document` argument. Returns a `ProgressEvent`.

Per-document flow:
1. `build_prompt(template, source_fields, field_format, schema_str)` — from chunk 2
2. Retry loop (up to `max_retries + 1` attempts):
   a. `rate_limiter.acquire()` — blocks until token available
   b. `provider.send(prompt)` → `LLMResponse`
   c. `parse_response(raw)` → `ParsedResult` (checks finish_reason, parses JSON)
   d. `validate_response(parsed.data, json_schema)` — if output_schema configured
   e. On success: break loop
   f. On `LLMError`: if not retriable or last attempt, record as error and break. Otherwise `time.sleep(backoff[attempt])` and retry.
   g. On `FatalProviderError`: re-raise (propagates through future to main thread)
3. Build result dict — all fields from `data.md` Section 1.1 + disk extras (doc_id, source_fields, full_prompt)
4. `document_client.write_result(doc_id, analysis_key, run_key, mongo_result, runs_to_unset)` — immediate MongoDB write
5. `result_writer.write_result(doc_id, disk_result)` — immediate atomic disk write
6. Return `ProgressEvent`

**Graceful shutdown (Ctrl+C):**

`run()` installs a SIGINT handler at the start and restores the original at the end.
- **First Ctrl+C:** Sets `threading.Event` shutdown flag. Main thread stops dispatching new documents. In-flight workers (at most `max_concurrent`) finish naturally. Audit record updated to `"interrupted"`. Returns partial `RunResult`.
- **Second Ctrl+C:** `sys.exit(1)`. Previously-written results are safe (immediate per-document writes).

**Iterative dispatch pattern (not bulk submit):**

The main thread dispatches documents to the thread pool one at a time as workers become available, rather than submitting all documents to the executor queue at once. At most `max_concurrent` tasks are in-flight at any moment. When one completes, the next document is submitted — unless the shutdown flag is set, in which case dispatch stops. This gives precise control over the in-flight count and clean Ctrl+C behaviour with no queue to drain or futures to cancel.

**Cost estimation internals:**

`preflight()` builds the full prompt for each sample document using `build_prompt()`, then counts tokens using `tiktoken.get_encoding("cl100k_base")`. Average input tokens extrapolated across `document_count`. Estimated output tokens = `config.llm.max_tokens` or 500 (default when `max_tokens` is None — conservative estimate for JSON classification responses). Cost calculated from pricing config.

**Array-in-path detection:**

Walk each configured field path through each sample document. If an array is encountered mid-path (not at the terminal value), raise a pre-flight validation error. This is the first tier of the two-tier detection — the second tier (extraction-time fallback returning None) is already built in `DocumentClient._extract_field()`.

**Logging setup:**

`run()` configures Python's logging after the run directory is created:
- `RichHandler` for console at `config.logging.console_level`
- `FileHandler` at `{run_dir}/run.log` at `config.logging.file_level`

Added to the root `custom_analyser` logger. Removed in the finalise step so they don't leak across runs.

**Version cap calculation:**

When writing `run_N` with cap 3, compute `runs_to_unset = [f"run_{i}" for i in range(1, run_number - 2)]` — any run key where `i <= run_number - 3`. MongoDB `$unset` on non-existent paths is a no-op, so this works even if some runs were already overwritten. No extra query needed.

**Sequence numbers:**

The main thread assigns `sequence_number` to each `ProgressEvent` as futures complete (1-indexed, incrementing). Tracks processing completion order, not submission order.

**Result dict assembly:**

Each worker builds one result dict that serves both MongoDB and disk. The disk version (`data.md` 3.1) is a superset — adds `doc_id`, `source_fields`, and `full_prompt`. The worker writes the full dict to disk via `result_writer.write_result()` and passes the subset (without those three fields) to `document_client.write_result()`.

**Test infrastructure (`tests/conftest.py` additions):**

- Reuses existing `mongo_client` (session-scoped) and `test_db` (function-scoped) fixtures from chunk 3 for integration tests.
- New fixture or helper for creating an `Orchestrator` with a mock LLM provider — injects a `MockTransport`-based httpx client via the provider's `http_client` parameter. Exact fixture design left to the Implementer.

**Test approach:**

The orchestrator is an integration component — tests verify that the leaf components are wired together correctly, not that they individually work (that's covered in chunks 1–5). Three test categories:

1. **Preflight tests** (real MongoDB): Config → preflight() → verify PreflightResult fields (document count, field coverage, cost estimate, version status). Test existing results detection, resume statuses, array-in-path validation failure.

2. **Run tests** (real MongoDB + mock LLM): Submit a small batch of documents, verify per-document results written to both MongoDB and disk, verify progress callback called, verify RunResult totals. Test retry logic (mock returns errors then success), non-retriable errors (mock returns context_length), fatal provider error (mock returns 401).

3. **Coordination tests**: Shutdown flag stops dispatch, failure detector triggers fatal stop, overwrite archives old directory, version cap unsets old runs.

### What's NOT in Scope

- CLI argument parsing, console rendering, user prompts (chunk 7)
- Config loading or validation (chunk 1 — orchestrator receives validated Config)
- Individual component logic (chunks 2–5 — orchestrator calls their public APIs)
- Real LLM API calls in tests (mock via MockTransport)

### Builds On

All previous chunks:
- Chunk 1: Config model provides all typed settings
- Chunk 2: `build_prompt()`, `parse_response()`, `build_json_schema()`, `validate_response()`
- Chunk 3: DocumentClient (queries, writes), AuditClient (run records)
- Chunk 4: `create_provider()`, `LLMProvider.send()`, `RateLimiter`, `LLMError`, `FatalProviderError`
- Chunk 5: `ResultWriter`, `FailureDetector`, `aggregate()`

Inter-component data contracts from `data.md` Section 4: Document (4.1), PromptRequest (4.2), RawLLMResponse (4.3), ParsedResult (4.4), PreflightResult (4.5), ProgressEvent (4.6), RunResult (4.7), AggregationSummary (4.8)

### Reference

- CLI/Orchestrator separation: `architecture.md` Section 2.5
- Concurrency model: `architecture.md` Section 3
- Data flow: `architecture.md` Section 4
- Core workflow: `design.md` Section 6
- Repeat run behaviours: `design.md` Section 7
- Dry run: `design.md` Section 8
- Cost estimation: `design.md` Section 9
- Error handling + fatal detection: `design.md` Section 10
- Graceful shutdown: `design.md` Section 10 (Ctrl+C)
- Console output contracts: `design.md` Section 11
- Audit log: `design.md` Section 13, `data.md` Section 5
- Logging: `architecture.md` Section 2.10
- Token counting: `architecture.md` Section 2.8
- Version cap: `design.md` Section 4

## Chunk 07 Scope: CLI & Console Interface

### What Gets Built

The thin interactive layer that sits on top of the orchestrator. Parses CLI arguments, sequences orchestrator phase methods, handles all user interaction (prompts, confirmations, config diff display), and renders all console output via `rich`. Built with TDD.

**`__main__.py` (rewrite):**
- Replace the stub with a minimal entry point that imports and calls `cli.main()`. Nothing else.

**`cli.py` — Functions:**

- **`main()`** — Top-level sequence. Parse args → load config → apply CLI overrides → construct orchestrator → preflight → resolve run mode → display preflight → confirm (unless dry-run exits) → run with progress display → display final summary → close. All top-level exceptions caught here and printed as clean single-line messages (no tracebacks). `orchestrator.close()` always called in a `finally` block.

- **`_parse_args() -> argparse.Namespace`** — All CLI flags from `design.md` Section 2:
  - `--config <path>` (default: `analysis_config.yaml` in CWD)
  - `--database <name>`, `--collection <name>` (config overrides)
  - `--dry-run`
  - `--resume` and `--overwrite` in a mutually exclusive group
  - `--run <N>` (validated: error if used without `--resume` or `--overwrite`)

- **`_resolve_run_mode(version_status, args, orchestrator, config) -> RunMode`** — Applies the full behaviour matrix from `design.md` Section 7. Handles user prompts for confirmations within the function. Returns a structured `RunMode` decision, or prints an error and calls `sys.exit(1)` when the user declines or the combination is invalid. Specific paths:
  - **First run** (`!has_existing_results`): returns `RunMode(run_number=1)`
  - **Config changed, no flag**: shows what changed (calls `_display_config_diff`), prompts "Create run N+1?". Confirmed → returns `RunMode(run_number=next)`. Declined → exit
  - **Config unchanged, no flag**: prints error "Results already exist... Use --resume or change config", exits
  - **`--resume`, config match**: calls `orchestrator.get_resume_statuses()`, partitions into skip/retry/new. Returns `RunMode(run_number=latest, skip_doc_ids=successful_ids, resumed_from=latest)`
  - **`--resume`, config mismatch**: calls `orchestrator.get_config_snapshot()`, shows diff, requires confirmation. Then same as above
  - **`--overwrite`**: calls `orchestrator.get_run_metadata()`, displays run details (number, doc count, timestamp), prompts "Archive and replace run N?". Confirmed → returns `RunMode(run_number=target, overwrite=True)`. Declined → exit
  - **`--run N` modifier**: validates target run exists via `get_run_metadata(N)`, errors if not found. Then applies to resume or overwrite as above

- **`_display_config_diff(old_snapshot, current_config)`** — Compares two config dicts, filtered to analysis-affecting fields only (same fields as the config hash — `design.md` Section 3). Displays changed keys as before/after pairs via `rich`.

- **`_display_preflight(config, preflight, run_mode)`** — Renders the pre-flight summary panel (`design.md` Section 11):
  - Bordered header: `ANALYSIS: {key} (run {N})`
  - Source: `{database.name}.{collection}`
  - Documents: `{count} matched (limit: {limit})` or `{count} matched` if no limit
  - Model: `{model_id}`
  - Est. cost: `~${cost} ({tokens} tokens)` — or omit cost line if pricing is zero
  - Field coverage table if any field is below 100%
  - Resume stats if applicable: `resumed — {skipped} already complete, {errors} to retry, {new} new`
  - Dry-run extras: sample of 2-3 documents (extracted fields, truncated if large values), one fully rendered prompt
  - `Proceed? [y/N]` prompt (not shown in dry-run mode — dry-run exits after display)

- **`_display_final_summary(config, run_result, aggregation)`** — Renders the final summary (`design.md` Section 11):
  - Bordered header: `COMPLETE: {key} (run {N})` (or `INTERRUPTED:` if status is interrupted)
  - Results: `{success} successful | {error} error | {skipped} skipped`
  - Duration: `{time} ({rate} docs/min)`
  - Tokens: `{total} (~${cost})` — or just tokens if no pricing
  - Aggregation section (only if aggregation is not None):
    - Header: `AGGREGATION ({success} successful documents, {error} error)`
    - Per-field from `field_discovery`: if field is in `value_counts` → show value distribution with counts and percentages. If field is in `numeric_stats` → show min/avg/max. Otherwise → `"{field} ({N} unique values — see output file)"`
    - Custom aggregation output if present
  - Output path: `Output: output/{key}/run_{N}/`
  - If interrupted: `Use --resume to continue.`

- **`_confirm(message) -> bool`** — Simple `[y/N]` prompt. Returns True on `y`/`Y`, False otherwise.

**`RunMode` dataclass:**

| Field | Type | Description |
|-------|------|-------------|
| `run_number` | `int` | Which run number to use |
| `skip_doc_ids` | `set[str] \| None` | Doc IDs to skip (resume — already successful) |
| `overwrite` | `bool` | Whether this is an overwrite run |
| `resumed_from_run_number` | `int \| None` | Original run being resumed, if any |
| `cli_flags` | `dict` | Flag snapshot for the audit record |
| `dry_run` | `bool` | Whether to stop after preflight display |
| `resume_stats` | `dict \| None` | `{"skip": N, "retry": N, "new": N}` for preflight display in resume mode |

**`ProgressDisplay` class (stateful — manages `rich.Live` context):**

| Method | Description |
|--------|-------------|
| `__init__(total, skipped, config)` | Initialize with total doc count, pre-filled skip count for resume, and config (for pricing rates in running cost) |
| `update(event: ProgressEvent)` | Callback passed as `on_progress` to `orchestrator.run()`. Advances the progress bar, appends event to recent deque, recalculates rates and running cost, refreshes the live display |
| `__enter__` / `__exit__` | Context manager — starts/stops `rich.Live` |

Internal layout (rendered by `rich`):
- `rich.Progress` bar at top — for resume, starts pre-filled at `skipped/(skipped+total)` with a note "resumed — {skipped} already complete"
- `rich.Panel` with recent events deque (last 5): `[{seq}] {doc_id}... {checkmark} {duration}` or `[{seq}] {doc_id}... {cross} {error_type}`
- Stats line: `{success} ok | {error} err | {rate} docs/s | ~{remaining}s left`
- Cost line: `{tokens} tokens | ~${cost} so far`

**Changes to existing code (minimal additions):**

1. `orchestrator.py` — `PreflightResult`: add `sample_documents: list[dict]` (2-3 extracted doc samples) and `sample_prompt: str` (one fully rendered prompt). These come from the sampling preflight already does for cost estimation.

2. `orchestrator.py` — `preflight()`: populate the new sample fields. Pick first 3 samples (or fewer), extract fields, render one prompt. Trivial — the data is already computed in the token counting loop.

3. `orchestrator.py` — `RunResult`: add `status: str` field. Values: `"completed"` or `"interrupted"`. The CLI checks this to decide header text and whether to show the `--resume` hint.

4. `orchestrator.py` — `run()`: set `RunResult.status = run_status` (the `run_status` variable already exists and tracks this).

5. `__main__.py`: rewrite to import and call `cli.main()`.

**CLI override for `--database`/`--collection`:**

The CLI reads the raw YAML, applies overrides to the dict, then validates:
```
raw_yaml = Path(config_path).read_text()
data = yaml.safe_load(raw_yaml)
if args.database:
    data["database"]["name"] = args.database
if args.collection:
    data["database"]["collection"] = args.collection
config = Config.model_validate(data)
```
The raw YAML string (unmodified) is passed to the orchestrator for the verbatim config snapshot on disk. The Config object reflects overrides, so config hash and audit record are correct.

**Error handling strategy (CLI is the exception boundary):**

| Exception Source | Caught Where | User Sees |
|-----------------|-------------|-----------|
| `FileNotFoundError` (config) | `main()` | `"Error: Config file not found: {path}"` |
| `ValueError` (empty YAML, not a mapping) | `main()` | `"Error: {message}"` |
| `pydantic.ValidationError` (bad config) | `main()` | `"Config error: {formatted errors}"` |
| `KeyError` (missing env var) | `main()` | `"Error: Environment variable '{name}' not set"` |
| `ValueError` from `preflight()` (0 docs, array-in-path) | `main()` | `"Error: {message}"` |
| `pymongo.errors.ConnectionFailure` | `main()` | `"Error: Could not connect to MongoDB: {message}"` |
| Run interrupted (fatal/Ctrl+C) | `run()` returns normally | Final summary shows partial results + "Use --resume to continue." |

No tracebacks for expected errors. Unexpected exceptions propagate naturally (user sees traceback — that's a bug to fix).

**Test approach:**

The CLI is the integration boundary — it wires config loading, orchestrator construction, and console rendering. Tests verify the CLI's logic, not the orchestrator's (that's chunk 6). Three categories:

1. **Argument parsing tests**: Flag validation, mutual exclusion, `--run` requires modifier, default config path
2. **Run mode resolution tests**: Each path through the behaviour matrix — mock the orchestrator methods (`get_resume_statuses`, `get_config_snapshot`, `get_run_metadata`) and verify the correct `RunMode` is produced. Mock `input()` for confirmation prompts.
3. **Display/rendering tests**: Verify the display functions produce expected `rich` output for various inputs (normal run, resume, dry-run, interrupted). Use `rich.Console(file=StringIO())` to capture rendered output.
4. **`main()` integration tests**: End-to-end with a mock orchestrator — verify the sequence of calls and that errors produce clean messages instead of tracebacks.

No real MongoDB or LLM calls. The CLI only talks to the orchestrator interface — mock that.

### What's NOT in Scope

- Orchestrator logic (chunk 6 — CLI calls its public API)
- Config loading/validation beyond calling `load_config()` and applying CLI overrides (chunk 1)
- Any direct interaction with DocumentClient, AuditClient, LLM providers, or other leaf components — CLI only talks to the orchestrator
- Persistent logging setup (orchestrator handles file/console log handlers in `run()`)
- New design doc sections or features not in the existing design

### Builds On

- Chunk 1: `load_config()`, `Config` model (Pydantic)
- Chunk 6: `Orchestrator` (all phase methods), `PreflightResult`, `ProgressEvent`, `RunResult`, `CostEstimate`, `VersionStatus`
- `design.md` Sections 2, 6-8, 10-11 — CLI behaviour specification
- `architecture.md` Section 2.5 — CLI/Orchestrator separation

### Reference

- CLI flags and interactions: `design.md` Section 2
- Core workflow sequence: `design.md` Section 6
- Repeat run behaviour matrix: `design.md` Section 7
- Dry run: `design.md` Section 8
- Error handling: `design.md` Section 10
- Console output mockups: `design.md` Section 11
- CLI/Orchestrator separation: `architecture.md` Section 2.5

---

## Chunk A Scope: End-to-End Tests

### What Gets Built

End-to-end tests that exercise the full tool pipeline with real OpenAI API calls and real MongoDB. These validate that every component works together in production conditions — from CLI entry point through LLM API call to verified results on disk and in the database.

**`tests/test_e2e.py`** — single test file, 4 test scenarios.

**Infrastructure:**

- **Pytest marker:** `@pytest.mark.e2e` registered in `pyproject.toml`. Excluded from default `pytest` runs via `addopts = "-m 'not e2e'"` (so `pytest` skips them, `pytest -m e2e` runs them explicitly).
- **Skip condition:** All tests decorated with `@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")`. Tests are skippable when the key isn't available — CI and casual `pytest` runs are unaffected.
- **API provider:** `openai` (direct, not OpenRouter). Model: `gpt-4o-mini`. Cost per full test suite run: well under $0.01.
- **MongoDB:** Reuses the existing session-scoped `mongo_client` and function-scoped `test_db` fixtures from `tests/conftest.py` (established in chunk 3).
- **Output directory:** Uses `tmp_path` for all disk output (via `base_dir` parameter on Orchestrator, same pattern as orchestrator tests).
- **Config:** Written as YAML to `tmp_path` per test. Each test builds its own config dict and writes it.

**Test documents (shared fixture):**

Small, deterministic documents inserted into MongoDB per test. Tiny content to minimise tokens and cost:

```python
DOCS = [
    {"title": "Environmental Protection Act 1990", "category": "legislation",
     "content": "An act to define waste management and pollution control duties."},
    {"title": "REST API Design Guidelines v2", "category": "technical",
     "content": "Best practices for versioning, pagination, and error responses."},
    {"title": "Q1 Planning Meeting Notes", "category": "general",
     "content": "Discussed product roadmap priorities and hiring timeline."},
]
```

**Prompt:**

```
Classify the following document.

{document}

Respond with JSON matching this schema:
{schema}
```

**Output schema:**

```yaml
output_schema:
  doc_type:
    type: string
    enum: [legal, technical, general]
  confidence:
    type: number
```

This exercises schema validation end-to-end — the LLM must return JSON conforming to the schema.

### Scenario 1: Happy Path (full run)

Insert 3 documents. Run the analysis with no flags.

**Verify:**
- Exit code 0
- MongoDB: each document has `_analysis.{key}.run_1` with `status: "success"`, `result` containing `doc_type` and `confidence`, `config_hash` present, `tokens.input > 0`, `tokens.output > 0`
- Disk: `output/{key}/run_1/` exists with `config.yaml`, `run.log`, `results/` containing 3 JSON files, `aggregation.json`
- Per-doc JSON files: `status: "success"`, `source_fields` present, `full_prompt` present, `result` matches schema
- `aggregation.json`: `success_count: 3`, `error_count: 0`, `field_discovery` has `doc_type` and `confidence`, `value_counts` has `doc_type` distribution

**How to invoke:** Call `cli.main()` with `sys.argv` patched (via `monkeypatch.setattr`), or use `subprocess.run(["python", "-m", "custom_analyser", "--config", str(config_path)])` for true process-level E2E. The subprocess approach is more honest (tests the real entry point), but `sys.argv` patching is simpler and sufficient — the entry point is trivial (`__main__.py` calls `cli.main()`). Use `sys.argv` patching. The test pre-answers the confirmation prompt by patching `input()` to return `"y"`.

### Scenario 2: Dry Run

Same 3 documents. Run with `--dry-run`.

**Verify:**
- Exit code 0
- MongoDB: no `_analysis` field on any document
- Disk: no `output/` directory created
- No API calls made (token cost = 0 — verify by checking no `_analysis` writes, which wouldn't exist without API responses)

### Scenario 3: Resume

Two-phase test:

**Phase 1:** Insert 3 documents. Run the analysis (completes fully — 3 successes).

**Phase 2:** Insert 2 more documents into the same collection. Run with `--resume` and the same config.

**Verify after phase 2:**
- The 3 original documents still have their `run_1` results unchanged (not re-processed — `processed_at` timestamps haven't changed)
- The 2 new documents now have `run_1` results with `status: "success"`
- Disk: `results/` directory has 5 JSON files total (3 from phase 1 + 2 from phase 2)
- `aggregation.json`: `success_count: 5` (re-aggregated over all results)

**Confirmation prompts:** Both phases patch `input()` to return `"y"`.

### Scenario 4: Context Length Exceeded

Insert 3 normal documents plus 1 document with a `content` field containing a massive string (e.g., `"x " * 500_000` — ~1M characters, well beyond gpt-4o-mini's 128k context window).

Run the analysis.

**Verify:**
- The 3 normal documents have `status: "success"` with valid results
- The oversized document has `status: "error"` with `error.type: "context_length_exceeded"` and `error.retriable: false` and `error.attempts: 1` (no retries wasted)
- The run completes normally (not a fatal error — only one doc affected)
- `aggregation.json`: `success_count: 3`, `error_count: 1`

This validates the non-retriable error path end-to-end with a real API — something mock tests can only simulate.

### Config Template (shared across tests)

Each test builds from a common base, adjusting as needed:

```python
def _base_config(collection_name, output_key, tmp_path):
    return {
        "analysis_key": output_key,
        "database": {
            "connection_env_var": "MONGODB_URI",  # or whatever the test fixture uses
            "name": "<test_db_name>",
            "collection": collection_name,
        },
        "fields": ["title", "category", "content"],
        "field_format": "key_value",
        "prompt": "Classify the following document.\n\n{document}\n\nRespond with JSON matching this schema:\n{schema}",
        "output_schema": {
            "doc_type": {"type": "string", "enum": ["legal", "technical", "general"]},
            "confidence": {"type": "number"},
        },
        "llm": {"model_id": "gpt-4o-mini"},
        "api": {
            "provider": "openai",
            "api_key_env_var": "OPENAI_API_KEY",
        },
        "processing": {
            "max_concurrent": 2,  # Low concurrency for test stability
            "max_retries": 1,     # Don't waste money on retries in tests
        },
    }
```

### What's NOT in Scope

- Testing every CLI flag combination (chunk 7 covers that with mocks)
- Testing error recovery scenarios beyond context_length_exceeded (retry/backoff logic tested exhaustively in chunks 4 and 6)
- Performance or load testing
- Testing with OpenRouter (same code path as OpenAI — `OpenAICompatibleProvider` is shared)
- Overwrite or version iteration scenarios (well-tested at orchestrator level in chunk 6)

### Builds On

- All chunks 1–7 (the complete tool)
- Existing test infrastructure: `mongo_client` and `test_db` fixtures from `conftest.py`
- `Orchestrator` and `cli.main()` as the integration points

---

## Resolved Details

- **Build strategy:** Bottom-up. Components built and tested in isolation before integration.
- **Test infrastructure:** Folded into chunk 1 rather than a separate chunk. Config loader serves as proof that TDD workflow works.
- **Chunk granularity:** 7 chunks. Orchestrator and CLI are separate because both are substantial. Small leaf components (prompt builder, failure detector, etc.) are grouped by function rather than given individual chunks.
- **Chunk dependencies:** Chunks 2-5 depend only on chunk 1 (config/scaffolding) and can be built in any order. Chunk 6 (orchestrator) needs all of 2-5. Chunk 7 (CLI) needs 6.
- **All dependencies declared upfront:** pyproject.toml includes the full project dependency list from chunk 1, not incrementally per chunk.
- **Config validation via Pydantic v2:** Typed nested models with defaults, validation, and clear error messages. Added to project tech stack.
- **Config hash as method:** `Config.analysis_hash()` — only the Config model computes hashes, all other components consume the string value.
- **Example config included in chunk 1:** Written alongside the Pydantic model to ensure they stay in sync. Serves as a test artifact (must validate cleanly).
- **Env var validation deferred to consumers:** Config loader validates the config file is well-formed. Runtime checks (env vars exist, services reachable) are handled by the components that use those values.
- **Test data inline:** No shared fixture files. Test data lives in the test functions that use it. Only shared infrastructure is the `write_config` conftest fixture for temp file boilerplate.
- **Schema/prompt placeholder consistency is enforced symmetrically:** `{schema}` in prompt without `output_schema` → error. `output_schema` defined without `{schema}` in prompt → error. Both or neither → fine. Rationale: if someone defined a schema, they almost certainly want the LLM to see it. Silently validating against a schema the model never saw leads to confusing validation failures.
- **Component renames:** `db_client.py` → `document_client.py` (says what data it manages), `audit_logger.py` → `audit_client.py` (it's a client, not a logger), `aggregator.py` → `result_aggregator.py` (matches `{what}_{role}` naming pattern). All context files updated.
- **Documents are the source of truth:** Existing results detection, version detection (config_hash), latest run number, and resume skip/retry all come from querying source documents. Audit log is supplementary — provides full config snapshots for diffs and convenience metadata for display. Design docs updated to reflect this.
- **Connection management:** Orchestrator creates a single `pymongo.MongoClient`, resolves database name (config or CLI override), passes `pymongo.database.Database` object to both `DocumentClient` and `AuditClient`. Neither client manages its own connection.
- **Testing against real local MongoDB:** Session-scoped client, function-scoped database per test for full isolation. No mocks, no mongomock, no testcontainers.
- **Field coverage via single aggregation pipeline:** `$match` → `$group` with per-field conditional counts. One round trip, one pass over data. Dynamic pipeline built from configured fields list.
- **Random sample validation:** `random_sample: true` with `limit: 0` is a config validation error. Added to Pydantic model in config.py and documented in design.md + data.md.
- **Dot-notation array detection is two-tier:** Pre-flight samples 100 documents and checks for array-in-path. Extraction-time fallback returns `None` if an array is hit mid-path on a document the sample missed.
- **Shared pre-flight sample:** Same 100-document sample serves both array-in-path validation and cost estimation token counting.
- **Version cap calculated by orchestrator:** Orchestrator determines `runs_to_unset` during pre-flight, passes the list to `DocumentClient.write_result()`. Client does a single atomic `update_one` with `$set` + `$unset`. No per-document reads during processing.
- **Existing results detection via `$objectToArray`:** Aggregation on source documents to extract run keys, find the highest run number, and read its config_hash. Single query, no client-side scanning.
- **Resume statuses queried in pre-flight:** `DocumentClient.get_resume_statuses()` returns `doc_id → status` mapping. Orchestrator partitions into skip/retry/process before fetching documents.
- **Audit client included in chunk 3:** Originally in chunk 5, moved here because both clients share MongoDB infrastructure and test fixtures. Keeps all MongoDB interaction in one chunk.
- **LLM provider protocol — single `send()` method:** Architecture doc originally specified `send_request()` + `parse_response()` as two protocol methods. Collapsed to single `send(prompt) -> RawLLMResponse` because the caller never needs the intermediate HTTP response. HTTP-to-RawLLMResponse parsing is an internal concern of the provider implementation. Architecture doc updated.
- **Two exception classes for LLM errors:** `LLMError` (per-document, has error_type + retriable) and `FatalProviderError` (401/403, immediately fatal). Two classes rather than one with flags because the worker's try/except naturally separates the handling — it catches `LLMError` for retry decisions and lets `FatalProviderError` propagate.
- **Provider is document-agnostic:** `send()` returns LLM-specific fields only (content, finish_reason, tokens, model). The worker attaches `doc_id` to form the full `RawLLMResponse` contract. Data.md updated with assembly note.
- **HTTP mocking via httpx MockTransport:** No real API calls in tests. `OpenAICompatibleProvider` accepts an optional `http_client` parameter for test injection. Tests create an `httpx.Client` with `MockTransport` to return canned responses.
- **Rate limiter uses lazy refill:** No background thread. Token count is recalculated from elapsed time on each `acquire()` call. Simpler, no thread lifecycle to manage.

- **FailureDetector sliding window: deque + counter:** `collections.deque(maxlen=W)` paired with `collections.Counter` for O(1) per-type counts. Before appending to a full deque, decrement the evicted item's count, then append and increment. Simpler alternative (iterate deque each time) rejected — counter approach is easier to reason about since counts are always available.
- **ResultWriter takes explicit `base_dir`:** Constructor defaults to `Path.cwd()` but accepts any path. Makes tests trivial (point at tmp_path). The tool always runs from one directory so CWD is the production default.
- **Config snapshot is raw YAML string:** `setup_run_directory(config_yaml: str)` receives the verbatim YAML content, not a serialized Config object. Matches `data.md` Section 3.3 — "verbatim copy of the YAML config file."
- **ResultAggregator is a function, not a class:** Stateless — takes results in, returns summary out. Follows project constraint "functions for stateless logic, classes for stateful."
- **Aggregate takes run metadata as parameters:** `aggregate(results, run_number, total_count, error_count, ...)` produces the complete AggregationSummary shape in one place. Orchestrator passes metadata it already knows rather than the aggregator trying to derive it.
- **Overwrite archive rename is orchestrator responsibility:** `os.rename()` of old `run_N/` to `run_N_archived_YYYYMMDDTHHMMSSZ/` happens before `setup_run_directory()` is called. ResultWriter only writes fresh output.
- **ResultWriter doesn't manage log files:** It creates the directory; the orchestrator configures `logging.FileHandler` pointing at `{run_dir}/run.log` using the path returned by `setup_run_directory()`.
- **No context file updates needed for chunk 5:** All decisions align with existing design.md, architecture.md, and data.md. No contradictions found during cross-check.
- **Transport errors classified as retriable `api_error`:** `send()` catches `httpx.TransportError` (DNS failure, connection reset, TLS errors) in addition to `TimeoutException`. Timeouts get `error_type="timeout"`, other transport errors get `error_type="api_error"`. Both retriable. Architecture.md error classification table updated.
- **Malformed 200 body classified as retriable `api_error`:** `_parse_http_response` wraps JSON extraction in try/except for KeyError/IndexError/TypeError. Providers occasionally return 200 with unexpected body structure. Without this, unclassified exceptions would bypass the worker retry loop. Architecture.md table updated.
- **Context length check not gated to 400:** The substring check runs on all non-handled statuses, not just 400. This is intentionally more defensive — some providers return 422 or other codes for context length errors. Architecture.md note updated.
- **`_PROVIDER_BASE_URLS` empty-string fallback is dead code:** Config validates `provider: Literal["openrouter", "openai"]`, so unknown providers are rejected at config load. The `.get(..., "")` fallback can never be reached. Left as-is — not worth adding a runtime check for an unreachable path.
- **httpx.Timeout requires all four params:** Installed httpx version requires `connect`, `read`, `write`, `pool`. Plan only specified `connect` and `read`. Junior added `write=5.0, pool=5.0`. No behavioral change.

- **HTTP 402 → FatalProviderError:** OpenRouter returns 402 when credits are exhausted. Added to the fatal tuple in `_classify_error()` alongside 401/403. Architecture.md error table updated. Test expanded. Applied as a pre-chunk-6 fix since the orchestrator relies on `FatalProviderError` for "out of credits" detection.
- **Config passed at constructor, not per-method:** `Orchestrator(config, config_yaml)` receives config once. Methods like `preflight()` and `run()` operate on stored config and take only run-specific parameters. This matches the project's "classes for stateful" convention — the orchestrator holds the connection, config, and shared resources. Architecture.md Section 2.5 updated.
- **Callback for progress events, not generator:** `run()` accepts an `on_progress: Callable[[ProgressEvent], None]` callback instead of yielding. Generators in Python have an awkward return value mechanism (trapped in `StopIteration`). Callbacks let `run()` return `RunResult` normally while still providing per-document progress events. The callback runs on the main thread (safe for rich).
- **Iterative dispatch, not bulk submit:** Documents are submitted to the ThreadPoolExecutor one at a time as workers become available, not all at once. At most `max_concurrent` tasks are in-flight. Gives precise control over dispatch and clean Ctrl+C behaviour — when shutdown flag is set, stop dispatching and let in-flight workers finish. No internal executor queue to drain.
- **`get_resume_statuses()` is a separate method:** Not folded into `preflight()` because resume statuses require a per-document projection query that's unnecessary for non-resume runs. The CLI calls it only when in resume mode.
- **Audit data exposed via thin wrappers:** `get_config_snapshot(run_number)` and `get_run_metadata(run_number)` on the orchestrator delegate to `AuditClient`. Keeps the audit client encapsulated — the CLI never reaches through to internal components.
- **Default estimated output tokens = 500:** When `config.llm.max_tokens` is None, the cost estimate uses 500 as a conservative default for JSON classification responses. Only affects the pre-flight estimate.
- **Version cap uses range-based unset:** `runs_to_unset` = all `run_N` where N ≤ `run_number - 3`. MongoDB `$unset` on non-existent paths is a no-op, so no extra query needed to discover which runs actually exist.
- **`run()` returns `tuple[RunResult, AggregationSummary | None]`:** Both returned together but kept as separate data contracts per `data.md`. AggregationSummary is None when there are no successful results. The CLI renders them in different parts of the final display.

- **CLI is functions, not a class:** No state persists beyond a single invocation — the orchestrator holds all state. Follows the project constraint "functions for stateless logic, classes for stateful." Exception: `ProgressDisplay` is a class because it's genuinely stateful (recent events deque, running counters, rich.Live context).
- **`_resolve_run_mode` encapsulates the behaviour matrix:** Single function that handles the full decision tree from `design.md` Section 7, including user prompts and confirmations. Keeps `main()` as a clean linear sequence. Returns `RunMode` dataclass or exits on decline/error.
- **`RunResult.status` added:** `"completed"` or `"interrupted"`. The orchestrator already tracks this in the `run_status` variable — just surface it in the return value. CLI uses it for header text (`COMPLETE:` vs `INTERRUPTED:`) and to show the `--resume` hint.
- **`PreflightResult` extended with sample data:** `sample_documents: list[dict]` (2-3 extracted doc samples) and `sample_prompt: str` (one rendered prompt). Always populated from the existing cost estimation sampling loop. Only displayed by CLI in dry-run mode.
- **CLI overrides applied to raw dict before Pydantic validation:** `--database`/`--collection` patch the YAML dict before `Config.model_validate()`. The raw YAML string (unmodified) goes to the orchestrator for the verbatim disk snapshot. Config object reflects overrides for hash and audit.
- **Config diff compares analysis-affecting fields only:** Same field set as the config hash (`design.md` Section 3). Previous config from `get_config_snapshot()`, current from `config.model_dump()`. Simple before/after display for changed keys.
- **ProgressDisplay for resume starts pre-filled:** Total = skipped + to_process. Bar starts at `skipped/total`. Resume note displayed. The user sees whole-job progress, not just remaining-work progress.
- **No tracebacks for expected errors:** CLI catches config errors, missing env vars, preflight failures, and MongoDB connection failures. Prints clean single-line messages. Unexpected exceptions propagate naturally (those are bugs).
- **CLI tests mock the orchestrator, not leaf components:** The CLI only talks to the orchestrator interface. Tests verify argument parsing, run mode resolution, display rendering (via `rich.Console(file=StringIO())`), and `main()` integration with mock orchestrator. No real MongoDB or LLM calls.

- **E2E tests use real OpenAI API (gpt-4o-mini):** Cheapest available model. Cost per full suite run well under $0.01. Real API validates the full HTTP → parse → validate path in production conditions.
- **E2E tests excluded from default pytest runs:** `@pytest.mark.e2e` marker with `addopts = "-m 'not e2e'"` in pyproject.toml. Run explicitly with `pytest -m e2e`. Skipped entirely when `OPENAI_API_KEY` not set.
- **sys.argv patching over subprocess:** Tests patch `sys.argv` and call `cli.main()` directly rather than spawning a subprocess. Simpler, faster, and the entry point is trivial. Confirmation prompts patched via `monkeypatch` on `builtins.input`.
- **4 E2E scenarios cover the major paths:** Happy path (full run), dry run (no side effects), resume (skip + new docs), context length exceeded (non-retriable error with real API). Together these exercise: config loading, MongoDB queries, real LLM calls, response parsing, schema validation, per-document writes (MongoDB + disk), aggregation, and error handling.
- **Context length test uses oversized content field:** ~1M characters ensures the document genuinely exceeds gpt-4o-mini's 128k context window. Validates the non-retriable error classification works with real API error responses (not just mocked status codes).

## Open Questions

- None currently. Design docs have 0 open questions. Detailed implementation questions will surface during chunk scoping.
