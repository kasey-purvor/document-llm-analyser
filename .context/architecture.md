# Custom Analyser - Architecture

**Created:** 2026-02-24
**Companion to:** `design.md` (behaviour and workflows), `data.md` (schemas and data contracts)

---

## 1. System Overview

A CLI batch processing pipeline. Takes a YAML config, queries documents from MongoDB, sends each to an LLM with a templated prompt, and writes results back to MongoDB immediately per-document. Processing is concurrent (ThreadPoolExecutor) and the entire codebase is synchronous — no async.

**Python:** 3.11 (minimum). Packaged as a standard Python project with `pyproject.toml` for dependency management. Installed via `pip install -e .` for local development. Entry point: `python -m custom_analyser`.

**Development environment:** Conda environment `document_llm_analyser` with Python 3.11. Created via `conda create -n document_llm_analyser python=3.11`. All `pip install` commands run inside this environment.

```
Config (YAML) ──→ MongoDB Query ──→ Documents
                                        │
                                        ▼
                               Prompt Building
                                        │
                                        ▼
                              LLM API (concurrent)
                                        │
                                        ▼
                              Response Parsing
                                        │
                              ┌─────────┼─────────┐
                              ▼         ▼         │
                     MongoDB Write  Disk Write    │
                      (per-doc,    (per-doc,      │
                       immediate)   immediate)    │
                                                  ▼
                                            Aggregation
                                                  │
                                                  ▼
                                          aggregation.json
```

## 2. Component Map

| Component | Responsibility |
|-----------|---------------|
| **CLI** | Argument parsing, user interaction, console output (via `rich` — see Section 2.4). Thin layer on top of the orchestrator — see Section 2.5 |
| **Config Loader** | YAML loading, validation, defaults, env var resolution |
| **Document Client** | MongoDB connection, queries, field extraction, result write-back |
| **LLM Client** | HTTP communication with API providers via `LLMProvider` protocol, using `httpx`. Always sends `response_format: { type: "json_object" }`. Handles provider-specific parameter mapping for reasoning models (see Sections 2.1, 2.7). Classifies API errors and marks retriability (see Section 2.1) |
| **Rate Limiter** | Token bucket RPM throttling — sits between orchestrator and LLM client (see Section 2.2) |
| **Orchestrator** | Coordinates the pipeline: pre-flight → fetch → process → aggregate → output. Exposes phases as methods, never interacts with user directly (see Section 2.5) |
| **Prompt Builder** | Assembles prompts from template + formatted document fields |
| **Response Parser** | Checks `finish_reason` (truncation detection), parses JSON from LLM responses |
| **Schema Validator** | Validates LLM responses against user-defined output schema using `jsonschema` |
| **Result Aggregator** | Post-processing stats across all results (value counts, numeric stats) |
| **Result Writer** | Output file generation (disk output at `output/{analysis_key}/run_{N}/`) including run log file |
| **Audit Client** | Writes run metadata to `_analysis_runs` collection; read during pre-flight for config snapshot diffs and overwrite confirmation display |
| **Failure Detector** | Tracks document completion stream and detects systemic failure patterns. Two mechanisms: consecutive same-type failures and error rate threshold over a sliding window. See Section 2.11 |

**Dependency direction:**

```
CLI
 └── Orchestrator
      ├── Document Client
      ├── LLM Client (via LLMProvider protocol)
      │    └── Rate Limiter
      ├── Prompt Builder
      ├── Response Parser
      ├── Schema Validator
      ├── Result Aggregator
      ├── Result Writer
      ├── Audit Client
      └── Failure Detector
```

Components at the bottom layer have no internal dependencies. The orchestrator coordinates them.

### 2.1 LLM Provider Abstraction

Strategy pattern: a `LLMProvider` protocol defines a single method — `send(prompt: str) -> RawLLMResponse`. A single implementation — `OpenAICompatibleProvider` — covers both OpenRouter and OpenAI, since both use the OpenAI chat completions format. A `create_provider(config)` factory function resolves the API key from the environment variable and creates the right implementation with provider-specific defaults (base URL, timeout).

Adding a non-OpenAI-compatible provider (e.g., Anthropic's native Messages API) means adding a new implementation class, not modifying existing code.

**Error communication — two exception classes:**

- **`LLMError`** — per-document failure. Carries `error_type: str` (from the classification table below) and `retriable: bool`. The worker catches this, checks retriability, retries or records the error.
- **`FatalProviderError`** — immediately fatal (401/403). The worker does not catch this — it propagates up to the orchestrator, which stops the run.

**Provider default base URLs** (applied by `create_provider` when `api.base_url` is null):
- `openrouter` → `https://openrouter.ai/api/v1`
- `openai` → `https://api.openai.com/v1`

**Provider-specific parameter mapping** (handled inside `OpenAICompatibleProvider`):

| Parameter | Non-reasoning models | Reasoning models (OpenAI direct) | Reasoning models (OpenRouter) |
|-----------|---------------------|----------------------------------|-------------------------------|
| Temperature | `temperature: N` | Omitted (not supported) | Omitted |
| Max tokens | `max_tokens: N` | `max_completion_tokens: N` | `max_tokens: N` (OpenRouter maps internally) |
| Reasoning effort | N/A | `reasoning_effort: "medium"` | `reasoning: { effort: "medium" }` |
| Response format | `response_format: { type: "json_object" }` | Same | Same |

Whether a model is "reasoning" is determined by whether `llm.reasoning_effort` is set in config — the tool does not maintain a list of reasoning-capable models. If the user sets `reasoning_effort` for a non-reasoning model, the API will error.

**Error classification and retriability** (handled inside `OpenAICompatibleProvider`):

When an API call fails, the LLM client classifies the error by inspecting the HTTP status code and error message body. Each error is tagged with a type and a retriability flag. The worker's retry loop checks retriability before retrying — non-retriable errors skip retries entirely and are recorded immediately.

| HTTP Signal | Error Type | Retriable? |
|-------------|-----------|-----------|
| Timeout (no response) | `timeout` | Yes |
| Transport error (DNS failure, connection reset) | `api_error` | Yes |
| 429 | `rate_limit` | Yes |
| 500/502/503 | `api_error` | Yes |
| 400 + message contains "context length" / "context_length_exceeded" | `context_length_exceeded` | No |
| 401/402/403 | Immediately fatal (not per-document) | N/A |
| Other 400-level | `api_error` | Yes |
| 200 with malformed body (missing keys, empty choices) | `api_error` | Yes |

The `context_length_exceeded` detection parses the error response body for known indicators. Provider error message formats vary, so the check is substring-based (e.g., "maximum context length", "context_length_exceeded"). The context length check runs on all non-handled status codes, not just 400 — some providers return 422 or other statuses for context length errors. See `design.md` Section 10 for the full retriability table and fatal error escalation.

Transport errors (`httpx.TransportError` subclasses other than `TimeoutException`) cover network-level failures like DNS resolution, connection resets, and TLS errors. These are classified separately from timeouts but are equally retriable. Malformed 200 responses (missing expected JSON keys, empty choices array) are caught during response parsing and treated as retriable `api_error` — providers occasionally return 200 with error-like content.

`send()` returns the LLM-specific response fields (content, finish_reason, tokens, model). The `doc_id` is not part of the provider's concern — the worker already knows which document it's processing and attaches `doc_id` to form the full `RawLLMResponse` contract (see `data.md` Section 4.3).

### 2.2 Rate Limiter

Separate module implementing a token bucket algorithm. Thread-safe (shared across ThreadPoolExecutor workers). Configurable RPM via `processing.requests_per_minute`. Each worker acquires a token before making an API call — if the bucket is empty, the worker blocks until a token is available.

The rate limiter has no knowledge of LLM specifics — it's a generic request throttle. Any 429 responses that still occur are handled by the existing retry/backoff logic in the LLM client.

### 2.3 Schema Validator

Translates the user's YAML output schema definition (see `data.md` Section 2.6 for the YAML syntax) to JSON Schema. Used for two purposes: injection into the prompt template (at the `{schema}` placeholder) and validation of LLM responses via the `jsonschema` library. Failed validation is treated as a per-document error (retriable).

**Why not use OpenAI's Structured Outputs (`response_format: { type: "json_schema" }`)?** Structured Outputs enforces schema compliance at the token generation level, but has significant limitations: model support varies (not available on all models via Chat Completions API), schema restrictions are painful (no optional properties, `additionalProperties` must be `false`, no min/max constraints), and behaviour differs across OpenRouter providers. By using `json_object` mode (guaranteed valid JSON) plus our own `jsonschema` validation, we get full JSON Schema support and consistent behaviour across all providers.

### 2.4 Console Output (`rich`)

All console output — progress bars, formatted tables, pre-flight summaries, final reports — is rendered via the `rich` library. `rich` auto-detects non-TTY environments (piped output, redirected to file) and degrades gracefully by stripping colours and escape codes. This means the persistent run log (see `design.md` Section 5) captures clean, readable output without terminal artefacts.

### 2.5 CLI / Orchestrator Separation

The orchestrator is a **programmatic core** — it exposes pipeline phases as methods and never interacts with the user. The CLI is a **thin interactive layer** that sequences orchestrator phases and handles all user I/O between them.

**Orchestrator class:** `Orchestrator(config: Config, config_yaml: str)` — receives validated config at construction, creates MongoDB connection and internal clients. Methods operate on stored config and take only run-specific parameters.

**Orchestrator exposes:**
- `preflight()` → returns `PreflightResult` (doc count, cost estimate, version status, field coverage)
- `get_resume_statuses(run_key)` → resume breakdown (called by CLI only in resume mode)
- `get_config_snapshot(run_number)` → previous config for resume diff display
- `get_run_metadata(run_number)` → run details for overwrite confirmation display
- `run(run_number, *, skip_doc_ids, overwrite, cli_flags, resumed_from_run_number, on_progress)` → `(RunResult, AggregationSummary | None)`. Accepts an `on_progress` callback for per-document progress events (called from main thread). All run-mode decisions resolved by CLI before calling.
- `close()` → cleanup MongoClient
- Decision points (proceed? create new version? overwrite?) are resolved by the CLI before calling orchestrator methods

**Why:** The core logic is testable without mocking stdin/stdout, scriptable from other Python code, and the interactive layer is additive. See `design.md` Section 2.1 for the user-facing description.

### 2.6 Prompt Template Mechanism

Prompt placeholders (`{document}`, `{schema}`) are substituted using `str.replace()`, not `str.format()`. This avoids `KeyError` crashes when document content contains curly braces (common in legal text, code snippets, JSON). The set of placeholders is small and fixed, so a full template engine is unnecessary.

**JSON instruction auto-append:** Since JSON mode is always on, the API requires the word "JSON" to appear somewhere in the prompt. If the user's prompt template doesn't contain it, the prompt builder appends `"\n\nRespond with valid JSON."` automatically. This is invisible to the user — no config needed.

### 2.7 HTTP Client (`httpx`)

LLM API communication uses `httpx` with a shared `httpx.Client` instance (connection pooling, thread-safe). Chosen over `requests` for its explicit timeout model: `Timeout(connect=5.0, read=120.0)` — LLM calls need short connect timeouts (fail fast if unreachable) but long read timeouts (models can take 30-120s to respond). `httpx` is also what the OpenAI Python SDK uses internally.

### 2.8 Cost Estimation Tokenizer (`tiktoken`)

Token counting for cost estimates uses `tiktoken` (OpenAI's tokenizer). This is accurate for OpenAI models and approximate for non-OpenAI models routed through OpenRouter. Since cost estimation is an approximation by nature (extrapolated from a sample), this is acceptable.

### 2.9 Config Hash Mechanism

SHA-256 hash of analysis-affecting config fields. See `design.md` Section 3 (Config Hash) for which fields are included vs excluded.

**Canonical serialization:** Extract the hashed fields into a dict, serialize to JSON with `sort_keys=True` and no extra whitespace (`separators=(",", ":")`), then SHA-256 hash. The full 64-char hex digest is stored — no truncation.

**Why sorted keys + deterministic JSON:** The same config must always produce the same hash regardless of YAML key ordering or Python dict iteration order. `json.dumps(data, sort_keys=True, separators=(",", ":"))` guarantees this.

### 2.10 Logging Architecture

Python's standard `logging` module with two handlers:

- **Console:** `rich.logging.RichHandler` — level controlled by `logging.console_level` config. Renders clean, formatted output to the terminal.
- **File:** `logging.FileHandler` — level controlled by `logging.file_level` config. Writes to `output/{analysis_key}/run_{N}/run.log`.

Each component uses a named logger (e.g., `logging.getLogger("custom_analyser.llm_client")`). The logger name becomes the component tag in log output:

```
2026-02-25 14:32:01 [DEBUG] [llm_client] POST /chat/completions 200 1.2s
2026-02-25 14:32:01 [DEBUG] [document_client] write doc_abc123 _analysis.classification_v1.run_1
2026-02-25 14:32:02 [INFO]  [orchestrator] doc_abc123 complete (1.4s, 1520 tokens)
2026-02-25 14:32:03 [WARN]  [rate_limiter] bucket empty, queuing request (3 waiting)
```

**Logging is separate from the CLI display layer.** The `rich` progress bars, pre-flight summaries, and final reports are direct console rendering by the CLI (Section 2.5) — they are not log messages. Logging captures diagnostic events; the CLI renders the user-facing experience. Both write to the console, but through different channels.

See `design.md` Section 5 for what gets logged at each level.

### 2.11 Failure Detector

Separate stateful component that monitors the stream of document completions and detects systemic failure patterns. The orchestrator feeds it each completion event (success or error with type); it returns a decision: continue processing or escalate to fatal with a reason.

**Why a separate component:** The failure detection logic is stateful (sliding window, per-type counters, consecutive streak) and benefits from isolated unit testing. With TDD, tests like "given 16 of the last 30 completions are `context_length_exceeded`, trigger fatal" can run without standing up the orchestrator, thread pool, or any external services.

**Two detection mechanisms:**

1. **Consecutive streak:** Tracks the current run of same-type failures. Reset on any success or different error type. Triggers when streak reaches `processing.consecutive_failure_limit`.

2. **Error rate window:** Maintains a sliding window of the last W completions (`processing.error_rate_window`). Counts occurrences of each error type within the window. Triggers when any single error type exceeds `processing.error_rate_threshold` fraction of the window. The window only starts evaluating once it has W completions — not before.

**Thread safety:** The orchestrator calls the failure detector from the main coordination thread after receiving each worker's completion event, not from within worker threads. No concurrent access.

**Interface:** Single method — `record(status, error_type=None)` → returns `FatalCondition | None`. The orchestrator checks the return value after each document completion.

See `design.md` Section 10 for the behavioural specification and config keys.

## 3. Concurrency Model

- **ThreadPoolExecutor** with configurable worker count (default 20)
- All code is synchronous — no async/await anywhere
- The only parallelised operation is waiting for LLM API responses (I/O-bound)
- `pymongo` is thread-safe; the DB client is shared across workers
- The HTTP client maintains a connection pool and is reused across requests
- Each worker: build prompt → call LLM → parse response → write to MongoDB → write to disk
- The GIL is released during I/O waits, so threads run freely during HTTP calls

## 4. Data Flow (Component Interactions)

For the user-facing workflow, see `design.md` Section 6. This section traces how data moves between components. See `data.md` Section 4 for the shape of data at each boundary (field schemas).

```
Config Loader
  → produces: validated Config object (Pydantic model)
  → consumed by: Orchestrator, Document Client, LLM Client, Prompt Builder

Document Client
  → receives: Config (connection, collection, query, fields)
  → produces: list of extracted Document dicts
  → also: writes per-document results back to source documents

Prompt Builder
  → receives: Document dict + Config (template, schema)
  → produces: PromptRequest

Rate Limiter
  → receives: acquire() call from worker thread
  → produces: blocks until token available, then releases

LLM Client (via LLMProvider protocol)
  → receives: PromptRequest + Config (model, temperature, reasoning_effort)
  → produces: RawLLMResponse (on success) or classified error (type + retriable flag)

Response Parser
  → receives: RawLLMResponse
  → produces: ParsedResult

Schema Validator (optional, when output_schema configured)
  → receives: ParsedResult + JSON Schema (translated from config)
  → produces: validated result or ValidationError

Result Aggregator
  → receives: all per-document results for this run
  → produces: AggregationSummary

Result Writer
  → receives: individual per-document results (immediate) + AggregationSummary (post-processing)
  → produces: per-doc JSON files during processing; aggregation.json + config snapshot at end of run

Audit Client
  → receives: run metadata (config, timing, counts, status)
  → produces: audit record in _analysis_runs collection

Failure Detector
  → receives: completion events (success or error with type) from orchestrator
  → produces: continue or fatal condition with reason
```

Each worker thread executes: Prompt Builder → Rate Limiter → LLM Client → (retry loop if retriable error) → Response Parser → Schema Validator → Document Client (write-back) → Result Writer (per-doc JSON). After each worker reports completion, the Orchestrator feeds the result to the Failure Detector, which may trigger a fatal stop. The Orchestrator coordinates the pipeline and dispatches workers via ThreadPoolExecutor.

## 5. External Dependencies

| Dependency | Usage | Connection Management |
|------------|-------|----------------------|
| **MongoDB** | Document source and result storage | Orchestrator creates a single `pymongo.MongoClient`, resolves the database name (from config or `--database` CLI override), and passes the `pymongo.database.Database` object to both `DocumentClient` and `AuditClient`. Connection pool managed by pymongo, shared across threads. Connection string via environment variable (configured in YAML as `database.connection_env_var`). |
| **LLM API** | Document analysis | Single `httpx.Client` instance with connection pooling (see Section 2.7). Supports OpenRouter and OpenAI via `OpenAICompatibleProvider`. Rate limited by token bucket module. |
| **Filesystem** | Config input, output files, logs | CWD-relative paths. Output at `output/{analysis_key}/run_{N}/`. No package-relative paths. |

## 6. Key Constraints

**Structural constraints (how the code is organized):**
- **Python 3.11, `pyproject.toml` packaging:** Standard Python project layout. Dependencies declared in `pyproject.toml`. Installed locally via `pip install -e .`. No PyPI publishing — this is an internal tool.
- **Synchronous throughout:** No async. Threading for concurrency only (ThreadPoolExecutor).
- **Flat module structure:** All modules at the package root. No single-file subdirectory packages. Reconsider if module count exceeds ~15.
- **Functions for stateless logic, classes for stateful:** Only use classes when there is state to manage (DB connection, HTTP client, rate limiter).
- **No batched writes:** Each document result is written to both MongoDB and disk individually and immediately — this enforces the crash-safety principle from `design.md` Section 1.
- **Atomic disk writes:** Per-document JSON files use write-to-temp-then-rename (`write to {doc_id}.json.tmp` → `fsync` → `os.rename` to `{doc_id}.json`). `os.rename()` is atomic on POSIX — the file either exists with complete content or doesn't exist. This prevents corrupt half-written files on crash.

**Behavioral constraints (what the code must enforce — see `design.md` for full specifications):**
- Documents are the source of truth for all processing decisions — existing results detection, version detection (config_hash), resume skip/retry (per-document status). The audit log is supplementary (config snapshots for diffs, display metadata)
- Old results are never destroyed — see `design.md` Section 4 for the output and storage policy

## 7. Resolved Architectural Questions

| Question | Decision |
|----------|----------|
| **API provider abstraction** | `LLMProvider` protocol + `OpenAICompatibleProvider` implementation. Factory selects from config. See Section 2.1. |
| **Schema validation mechanism** | JSON Schema via `jsonschema` library. YAML schema → JSON Schema translation. See Section 2.3. |
| **Rate limiting approach** | Token bucket algorithm, RPM-based, thread-safe. See Section 2.2. |
| **Console output library** | `rich` for progress bars, formatted tables, and console output. Auto-degrades in non-TTY environments. See Section 2.4. |
| **Packaging** | `pyproject.toml` with `pip install -e .` for local development. `python -m custom_analyser` entry point. No PyPI publishing. |
| **Python version** | 3.11 minimum. |
| **HTTP client** | `httpx` for explicit timeout model (connect vs read) and connection pooling. See Section 2.7. |
| **Cost estimation tokenizer** | `tiktoken` — accurate for OpenAI models, approximate for others. See Section 2.8. |
| **Prompt templating** | `str.replace()` for fixed placeholders. Avoids curly brace issues with `str.format()`. See Section 2.6. |
| **CLI / core separation** | Orchestrator exposes phases as methods, CLI sequences them with user I/O between. See Section 2.5. |
| **Logging** | Python `logging` module, two handlers (`RichHandler` for console, `FileHandler` for run.log). Component-tagged log lines. See Section 2.10. |
| **Config hash** | SHA-256, full 64-char hex digest. Canonical JSON serialization with sorted keys. See Section 2.9. |
| **Response format** | JSON mode always on (`response_format: { type: "json_object" }`). Structured Outputs (`json_schema`) not used — model support varies, schema restrictions are limiting, own `jsonschema` validation is more flexible. See Section 2.3. |
| **Reasoning effort** | Config key `llm.reasoning_effort` mapped to provider-specific parameters by `OpenAICompatibleProvider`. See Section 2.1. |
| **Fatal error detection** | Dedicated `FailureDetector` component. Two mechanisms: consecutive streak + error rate sliding window. Configurable thresholds. See Section 2.11. |
| **Error retriability** | LLM client classifies errors and marks retriable/non-retriable. `context_length_exceeded` is non-retriable. Worker retry loop respects the flag. See Section 2.1. |

For design-level decisions (storage policy, output structure, cost estimation, etc.) see `design.md`. Deferred items are tracked in `design.md` Section 15.

---

## Decision Log

Rationale for key decisions is preserved in the original design review documents:
- `Cloud_assist/Compliance_app/docs/projects/2026-01-12-custom-analyser/architecture-decisions.md`
- `Cloud_assist/Compliance_app/docs/projects/2026-01-12-custom-analyser/open-questions.md`

These capture the full reasoning behind the decisions summarised above. The original `design.md` in that directory is superseded by `.context/design.md` in this project for workflow and behaviour.
