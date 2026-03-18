# Custom Analyser - Design Document

**Created:** 2026-02-24
**Companion to:** `architecture.md` (code structure), `data.md` (schemas and data contracts)

## Design Status
- **Last updated:** 2026-03-02
- **Open questions:** 0
- **Deferred items:** 2 (see Section 15)
- **Sprint ready:** Yes — all blocking design questions resolved
- **Recent changes:** Expanded fatal error detection with error rate threshold and non-retriable error classification; added `context_length_exceeded` error type; added empty query pre-flight check; new config keys for error rate window/threshold

---

## 1. Purpose & Scope

A flexible CLI tool for batch document analysis. It queries documents from MongoDB, extracts configurable fields, sends them to an LLM with a custom prompt, and stores the results back in MongoDB.

**Key use cases:**
- Document classification (type, jurisdiction, category)
- Content analysis (cross-references, definitions, structure)
- Field extraction with custom schemas
- Ad-hoc exploratory analysis

**Core principles:**
- All configuration in YAML (zero hardcoded values)
- Prompt is required (no default behaviour)
- Each analysis is identified by a unique key, with versioned runs underneath
- Immediate per-document write-back to both MongoDB and disk (crash-safe)
- Concurrent processing (default 20 workers)
- Programmatic core with interactive CLI on top (see Section 2.1)

**Out of scope for this document:**
- Data models, schemas, and storage structures → `data.md`
- Code architecture and module layout → `architecture.md`
- Multi-database source support (future capability, noted in Section 12)

---

## 2. CLI Interface

**Entry point:** `python -m custom_analyser`

**Config discovery:** Looks for `analysis_config.yaml` in the current working directory by default. Output directory is also relative to CWD.

### Flags

| Flag | Description |
|------|-------------|
| `--config <path>` | Path to config file (overrides CWD default) |
| `--database <name>` | Override database name from config |
| `--collection <name>` | Override collection name from config |
| `--dry-run` | Preview what would be processed — no LLM calls, no writes (see Section 8) |
| `--resume` | Continue an interrupted run (see Resume Behaviour below) |
| `--overwrite` | Delete and redo a run (see Overwrite Behaviour below) |
| `--run <N>` | Target a specific run number (modifier for `--resume` or `--overwrite`; error when used alone) |

### 2.1 Architecture: Programmatic Core + Interactive CLI

The tool is structured as a **programmatic core with a thin interactive CLI on top**. The orchestrator never prompts the user or writes to the console — it exposes phases that return data. The CLI layer sequences these phases, handles user interaction between them, and renders output.

This means:
- The orchestrator's `preflight()` returns a PreflightResult (doc count, cost estimate, version status, field validation). The CLI displays it and prompts for confirmation.
- The orchestrator's `run()` processes documents and yields progress events. The CLI renders the progress display.
- Decision points (proceed? create new version? overwrite?) are resolved by the CLI before calling the orchestrator, not inside it.

**Why this matters:** The core logic is testable without mocking stdin/stdout, scriptable from other Python code, and the interactive layer is additive rather than baked in. See `architecture.md` Section 2.5 for the implementation approach.

### Flag Interactions

| Combination | Behaviour |
|-------------|-----------|
| `--resume` + `--overwrite` | **Error.** Mutually exclusive. |
| `--dry-run` + `--resume` | Allowed. Shows what would be processed under resume logic. |
| `--dry-run` + `--overwrite` | Allowed. Shows what would be processed if results were deleted. |
| `--run N` alone | **Error.** Must be used with `--resume` or `--overwrite`. |
| `--run N` + `--resume` | Resume a specific run instead of the latest. Validates run N exists. |
| `--run N` + `--overwrite` | Overwrite a specific run instead of the latest. Validates run N exists. |

### Resume Behaviour (`--resume`)

Targets the **latest run** for the analysis key by default.

1. Identify the most recent run for this analysis key
2. Compare current config against that run's config hash
   - **Match:** Skip successful docs, retry errors, process new docs
   - **Mismatch:** Warn the user, showing what has changed between configs. If they confirm, proceed — the run will contain mixed results (some from original config, some from current). This is logged clearly.
3. Resume processing

**Targeting a specific run** (e.g., `--resume --run 3`) may be desirable for completeness. Whether this is feasible depends on storage design decisions — keep as a stretch goal and evaluate during implementation.

### Overwrite Behaviour (`--overwrite`)

Targets the **latest run** for the analysis key by default.

1. Show which run will be overwritten (run number, doc count, timestamp)
2. Ask for confirmation
3. Archive the existing results (mechanism TBD — see storage design)
4. Run fresh with current config

**Targeting a specific run** (e.g., `--overwrite --run 3`) is desirable for completeness. Same caveat as resume — feasibility depends on storage design.

**Note:** With automatic versioning (Section 7), overwrite is a cleanup tool for known-bad runs, not a primary workflow. Most iteration is simply: change config, run again, get a new version.

---

## 3. Configuration

All behaviour is driven by a single YAML config file. The tool ships an `example_config.yaml` as a starting template. Config is discovered in the current working directory by default, or specified via `--config`.

See `data.md` Section 2 for the complete config model schema (types, defaults, constraints). This section describes the behavioural effect of each config key.

### Analysis Identity

- **`analysis_key`** (required): Unique name for this analysis (e.g., `"classification_v1"`). Must match `^[a-z0-9_-]+$` (lowercase alphanumeric, underscores, hyphens only) — used in directory paths and MongoDB field paths, so restricted characters prevent path conflicts. All runs and results are grouped under this key. If the config has changed since the last run, the tool detects this and prompts the user to confirm creating a new versioned run. Versioning is never silent — the user always knows what is happening.

### Database Connection

- **`database.connection_env_var`**: Name of the environment variable containing the MongoDB connection string
- **`database.name`**: Database name (overridable via `--database`)
- **`database.collection`**: Collection name (overridable via `--collection`)
- Pre-flight validation connects and checks field coverage across **all matched documents** using server-side aggregation (see Section 6, step 2). The user sees per-field coverage stats and decides whether to proceed if any fields are missing.

### Document Selection

- **`selection.query`**: MongoDB query filter (default: all documents)
- **`selection.limit`**: Max documents to process (0 = no limit)
- **`selection.random_sample`**: Whether to randomly sample instead of taking the first N. **Config validation error** if `true` when `limit` is `0` — random sampling requires specifying how many documents to sample

### Field Extraction

- **`fields`**: List of document fields to extract from each MongoDB document and make available to the prompt template. Supports nested fields with dot notation (e.g., `"metadata.jurisdiction"`). Extraction traverses the path and takes whatever value is at the end — string, number, object, array, or `null` if missing. The prompt builder serializes whatever it finds using the configured `field_format`.
- **Dot notation through arrays is not supported.** Two-tier detection: (1) During pre-flight, a sample of up to 100 documents is checked — if any field path passes through an array (e.g., `sections.title` where `sections` is an array), this is a **pre-flight validation error** and the user is told the path doesn't resolve and must fix their config. (2) At extraction time, if the extractor encounters an array mid-path on a document the sample missed, it returns `null` for that field on that document (same as a missing field — no crash). The user can extract the array field itself (e.g., `sections`) to get the whole array serialized. Array-aware path traversal (mapping over array elements) is a potential future enhancement.
- **`field_format`**: Controls how extracted fields are presented in the prompt's `{document}` placeholder. Two options:
  - `"key_value"` (default): `title: Environmental Protection Act 1990\njurisdiction: UK\ncontent: ...`
  - `"json"`: `{"title": "Environmental Protection Act 1990", "jurisdiction": "UK", ...}`

### Prompt

- **`prompt`** (required): The prompt template. `{document}` is replaced with the formatted extracted fields. Can also use `{schema}` if an output schema is defined. See `architecture.md` Section 2.6 for the substitution mechanism.

### Output Schema (Optional)

- **`output_schema`**: Defines expected result fields (types, enums) in a simplified YAML format. Used for two purposes: injected into the prompt at the `{schema}` placeholder so the LLM knows the expected format, and translated to JSON Schema for response validation via the `jsonschema` library. Failed validation is treated as a `validation_error` — retried up to `max_retries`, then recorded as a per-document error with validation details. See `architecture.md` Section 2.3 for the validation mechanism; see `data.md` Section 2.6 for the YAML syntax.

### LLM Settings

- **`llm.model_id`**: Model identifier (e.g., `"openai/gpt-5-pro"`, `"anthropic/claude-sonnet-4"`)
- **`llm.temperature`**: Temperature (0 = deterministic). **Ignored when `reasoning_effort` is set** — reasoning models do not support temperature. The LLM client omits it from the API request automatically.
- **`llm.max_tokens`**: Max output tokens (null = model default). For reasoning models, the LLM client sends this as `max_completion_tokens` instead of `max_tokens` (OpenAI API requirement). See `architecture.md` Section 2.1 for provider-specific parameter mapping.
- **`llm.reasoning_effort`** (optional): Controls reasoning depth for models that support it (OpenAI o-series, GPT-5 series). Values: `"low"`, `"medium"`, `"high"`. Default: `null` (not a reasoning model). When set, `temperature` is omitted from the API call. The LLM client maps this to the provider-specific parameter — see `architecture.md` Section 2.1.

**JSON mode is always on.** Every API request includes `response_format: { type: "json_object" }`. This guarantees syntactically valid JSON responses (when not truncated). The prompt builder automatically appends a JSON instruction if the user's prompt doesn't contain the word "JSON" (required by the API). Schema validation of the response structure is handled separately by the Schema Validator when `output_schema` is configured — see `architecture.md` Section 2.3.

### API Provider

- **`api.provider`**: Which API backend to use. Currently supports OpenRouter and OpenAI — both use the OpenAI-compatible chat completions format.
- **`api.api_key_env_var`**: Environment variable name containing the API key
- **`api.base_url`**: API base URL (provider-specific defaults where possible)
- **`api.timeout_seconds`**: Request timeout

**Extensibility:** Currently supports OpenRouter and OpenAI. Designed to support additional providers without modifying existing code — see `architecture.md` Section 2.1 for the implementation approach.

### Config Hash (Version Detection)

The config hash determines whether the config has "changed" for version detection and resume logic. Only **analysis-affecting** fields are hashed — fields that could change what the LLM produces for a given document. Operational fields (infrastructure, performance tuning, logging) are excluded so that tweaking them doesn't trigger unnecessary version bumps.

**Hashed (affects LLM output):**
- `analysis_key`
- `prompt`, `fields`, `field_format`, `output_schema`
- `llm.*` (model_id, temperature, max_tokens, reasoning_effort)
- `selection.*` (query, limit, random_sample)
- `database.name`, `database.collection`
- `api.provider`

**Not hashed (operational):**
- `database.connection_env_var`
- `api.api_key_env_var`, `api.base_url`, `api.timeout_seconds`
- `processing.*` (max_concurrent, max_retries, backoff_seconds, requests_per_minute)
- `logging.*`
- Cost/pricing config

**Mental model:** If it changes what goes into the LLM or how the LLM behaves, it's hashed. Everything else is infrastructure.

### Processing

- **`processing.max_concurrent`**: Number of concurrent workers
- **`processing.max_retries`**: Max retries per document on failure
- **`processing.backoff_seconds`**: Backoff intervals between retries
- **`processing.requests_per_minute`**: Rate limit — max requests per minute (0 = no limit). Requests exceeding the limit are queued, not dropped. This is proactive throttling to stay within provider limits. Any 429 responses that still occur are handled by the existing retry/backoff mechanism. See `architecture.md` Section 2.2 for the implementation approach. Adaptive rate limiting (reading provider response headers to dynamically adjust) is a future enhancement if needed.
- **`processing.consecutive_failure_limit`**: Number of consecutive same-type failures before escalating to fatal error. See Section 10 (Fatal Error Detection).
- **`processing.error_rate_window`**: Number of recent document completions to evaluate for error rate threshold (default 30). See Section 10 (Fatal Error Detection).
- **`processing.error_rate_threshold`**: Fatal error if a single error type exceeds this fraction of the error rate window (default 0.5 = 50%). See Section 10 (Fatal Error Detection).

### Aggregations (Optional)

Aggregations are a post-processing step that runs after all documents have been analysed. They summarise patterns across the full result set.

**Auto-aggregation** (always runs, over **successful documents only**):
- **Field discovery:** Scans all successful results and reports what fields the LLM returned (e.g., "doc_type appeared in 89/89 successful documents, 100%"). Percentages are calculated over successful documents, not total documents — errored documents have no result to aggregate. Error count is reported separately.
- **Value counts:** For fields with 20 or fewer unique values, counts occurrences of each value (e.g., regulation: 45, statute: 25, guidance: 14). Fields above this threshold are reported as "high cardinality" with just the unique count
- **Numeric stats:** Min/max/mean for numeric fields (e.g., confidence: min 0.65, avg 0.87, max 0.98)

This powers the console summary at the end of a run — the user sees what the LLM actually returned across all documents without having to inspect results manually.

**Custom aggregations** (user-defined in config): For when you know the result structure and want specific breakdowns. Three aggregation types:

- **`cross_tab`**: Cross-tabulate two fields (e.g., `doc_type` by `jurisdiction`). Produces a matrix of counts.
- **`flatten_count`**: Flatten arrays and count values (e.g., count all `cross_references` across documents).
- **`group_stats`**: Min/max/mean of a numeric field grouped by a categorical field (e.g., `confidence` grouped by `doc_type`).

See `data.md` Section 2.12 for the config syntax.

---

## 4. Output

Results are stored in **two places**: embedded on the source MongoDB document and written to disk. Both happen — disk output is always produced.

**MongoDB storage:** Results are embedded on each source document at `_analysis.{analysis_key}.run_{N}` (see `data.md` Section 1 for the per-document result schema). Capped at 3 versions per analysis key on each document — the orchestrator determines which existing runs to keep (2 most recent) and which to unset during pre-flight, then passes this to the document client. Each per-document write is a single atomic `update_one` with `$set` (new result) and `$unset` (old runs) in the same operation. Old versions are never lost because disk has everything.

**Disk storage:** CWD-relative at `output/{analysis_key}/run_{N}/`. See `data.md` Section 3 for the schema of each output file.

```
output/
  {analysis_key}/
    run_1/
      config.yaml              # frozen config snapshot for this run
      run.log                  # persistent log for this run
      results/
        {doc_id}.json          # LLM result + extracted source fields
      aggregation.json         # auto + custom aggregation output
    run_2/
      ...
```

- **`config.yaml`** — frozen snapshot so you can always see exactly what produced these results
- **`run.log`** — persistent log for the run (see Section 5 for logging details)
- **`{doc_id}.json`** — contains the LLM response, the extracted source fields, AND the full rendered prompt (the actual text sent to the LLM). This makes each result completely self-contained and reproducible without DB access — you can see exactly what the model received and what it returned.
- **`aggregation.json`** — summary stats for that run
- **No version cap on disk** — all runs preserved indefinitely. Disk is the complete archive; MongoDB holds the recent working set.

---

## 5. Logging

- **`logging.console_level`**: Console log level (default `"INFO"`)
- **`logging.file_level`**: File log level (default `"DEBUG"`)
- **Single log file per run** at `output/{analysis_key}/run_{N}/run.log`. No user configuration needed for the file path. This keeps the log co-located with the run's results, making each run directory fully self-contained for post-mortem debugging.
- **Every log line includes a component tag** for easy filtering — e.g., `[orchestrator]`, `[llm_client]`, `[document_client]`, `[rate_limiter]`. This gives component-level filtering via grep without the complexity of separate log files per component.

**What gets logged:**
- Per-document processing events (started, completed, retried, errored — with timing)
- Retry details (which attempt, what error, backoff duration)
- Rate limiter activity (requests queued, wait times)
- Fatal error detection (consecutive failure counts)
- Cost tracking milestones
- MongoDB connection events

See `architecture.md` Section 2.10 for the logging implementation approach.

---

## 6. Core Workflow (Happy Path)

This is the standard flow for a first-time run with no existing results.

```
1. STARTUP
   ├── Parse CLI flags
   ├── Locate and load config YAML
   ├── Validate config (required fields, valid values)
   └── Hand off to orchestrator

2. PRE-FLIGHT CHECKS  [orchestrator.preflight()]
   ├── Connect to MongoDB
   ├── Verify collection exists
   ├── Validate field coverage across ALL matched documents (server-side aggregation)
   │   └── Report per-field: "title: 10,000/10,000 (100%), metadata.jurisdiction: 9,450/10,000 (94.5%)"
   │   └── User decides whether to proceed if any fields have incomplete coverage
   ├── Sample up to 100 documents for validation + cost estimation
   │   ├── Check for array-in-path issues on configured fields
   │   └── Build prompts and count tokens for cost estimate
   ├── Check for existing results under this analysis_key (from source documents)
   │   └── No existing results → proceed (this is the happy path)
   ├── Count matching documents (apply selection query + limit)
   │   └── If 0 documents matched → report clearly ("No documents match the selection query") and exit. No output directory created, no further processing.
   └── Calculate cost estimate from sample token counts
   → CLI displays summary + field coverage, prompts user for confirmation

3. SETUP OUTPUT DIRECTORY
   └── Create output/{analysis_key}/run_{N}/ and write frozen config snapshot

4. FETCH DOCUMENTS
   ├── Execute MongoDB query with selection criteria
   ├── Apply limit / random sample if configured
   ├── Extract configured fields from each document
   └── Return list of documents ready for processing

5. PROCESS DOCUMENTS
   ├── For each document (up to max_concurrent workers):
   │   ├── Format extracted fields according to config
   │   ├── Build prompt from template + formatted fields
   │   ├── Call LLM via configured API provider
   │   ├── Parse response
   │   ├── Write result to MongoDB IMMEDIATELY (crash-safe)
   │   ├── Write per-document JSON to disk IMMEDIATELY (crash-safe)
   │   └── Update progress display
   └── Track: successes, errors, tokens, timing

6. AGGREGATE + FINALISE
   ├── Auto-discovery: scan all results for field names, value distributions, numeric stats
   ├── Custom aggregations: run any user-defined aggregations from config
   ├── Write aggregation.json to disk
   └── Finalise run log

7. CONSOLE SUMMARY
   └── Display: success/error counts, duration, tokens, cost, discovered field summary
```

**Crash safety:** Both MongoDB and disk writes happen per-document inside the worker (step 5). If the tool crashes mid-run, all completed documents have both their MongoDB result and their disk JSON file. Only the aggregation (step 6) is post-processing — this can be regenerated from the per-document files.

---

## 7. Repeat Run Behaviours

When a user runs the tool and results already exist for the given `analysis_key`, the tool must determine what to do. Versioning behaviour is **never silent** — the user is always informed and must confirm before proceeding.

### Behaviour Matrix

| Existing results? | Config changed? | Flag | Behaviour |
|---|---|---|---|
| No | - | (none) | First run. Proceed normally (Section 6). |
| Yes | Yes | (none) | Prompt user: "Config has changed since run N. Create new version (run N+1)?" If confirmed, run all documents fresh as a new versioned run. |
| Yes | No | (none) | Error: "Results already exist for this analysis key. Use `--resume` to continue or change your config to create a new version." |
| Yes | No | `--resume` | Resume interrupted run. Skip successful docs, retry errors, process new docs. |
| Yes | Yes | `--resume` | Warn: show exactly what changed in config. If user confirms, resume with mixed config. Both configs are recorded in the run's audit record. |
| Yes | - | `--overwrite` | Show run details (run number, doc count, timestamp). Confirm. Archive old results, then run fresh. |

### Per-Document Result and Resume Logic

Each document's analysis result is stored at `_analysis.{analysis_key}.run_{N}` — see `data.md` Section 1 for the full schema. The key fields that drive resume behaviour:

- **`status`**: Resume logic's primary filter — skip `success`, retry `error`, process unprocessed documents
- **`config_hash`**: Which config produced this result — critical for resume with config mismatch. Each per-document result is individually stamped, so it is always traceable which config generated which result.

Per-document status is the single source of truth for what to skip.

### Version History

MongoDB is capped at 3 versions per analysis key on each document; disk preserves all versions indefinitely (see Section 4).

### Version Iteration (Config Changed, No Flag)

This is the primary workflow for iterating on an analysis — change the prompt, tweak the model, adjust fields, then run again.

```
1. Detect existing results for analysis_key
2. Compare config hash against most recent run
3. Config differs → display what changed
4. Prompt: "This will create run N+1 with the new config. Proceed?"
5. If confirmed → create new versioned run, process all documents
6. If declined → exit
```

The non-negotiable constraint: old results are never destroyed when a new version is created (they persist on disk even when dropped from the MongoDB document — see Section 4).

### Resume (Interrupted Run)

For when a run was interrupted (crash, Ctrl+C, network failure). The tool picks up where it left off.

```
1. Identify the most recent run for this analysis_key
2. Compare config hash
   ├── Match → proceed silently
   └── Mismatch → warn, show exactly what changed, require confirmation
3. Scan per-document results for this run:
   ├── Status: success → skip
   ├── Status: error → retry
   └── Not yet processed → process
4. Resume processing with the remaining documents
```

**Mixed config runs:** When a resume proceeds with a different config, the run's audit record stores both the original config and the resumed config.

**Resume progress display:** The progress bar shows overall completion including already-successful documents. Total = all documents for the run. The bar starts pre-filled with the skip count, so a 50%-complete resumed run shows the bar at 50% immediately and fills from there. This gives the user an accurate sense of whole-job progress rather than just remaining-work progress. A note indicates this is a resumed run (e.g., "resumed — 45 already complete").

### Overwrite (Cleanup Tool)

For when a run was a mistake — e.g., wrong prompt noticed 300 documents in, results are useless.

```
1. Identify target run (latest by default, or --run N)
2. Display: run number, document count, timestamp, config summary
3. Prompt: "This will archive and replace run N. Proceed?"
4. Archive existing disk results: rename run_N/ → run_N_archived_YYYYMMDDTHHMMSSZ/
   (compact UTC timestamp, no punctuation — safe for all filesystems)
5. MongoDB results are simply $set over (no archive needed — disk has everything)
6. Run fresh with current config
```

Multiple overwrites of the same run number get different timestamps. Archived directories are never read by the tool — they're purely for the user's reference.

This is a rare operational tool, not a primary workflow. Most iteration uses version iteration instead.

---

## 8. Dry Run

`--dry-run` executes everything except LLM calls and database writes. It is a preview tool for validating config and understanding what a run will do before spending money.

```
1. Load and validate config
2. Connect to MongoDB
3. Verify collection exists and configured fields are present
4. Count matching documents (with selection criteria applied)
5. Show sample of 2-3 documents (extracted fields, truncated if large)
6. Show the prompt template with one sample document filled in
7. Show cost estimate (see Section 9)
8. If --resume: show breakdown of skip/retry/new counts
9. Exit — no LLM calls, no MongoDB writes, no output files
```

This is particularly useful when:
- Testing a new config before committing to a large run
- Verifying field extraction works as expected on real documents
- Checking that the prompt template looks right with real data injected
- Estimating cost before proceeding

---

## 9. Cost Estimation

Before processing begins, the tool estimates the cost of the run and displays it to the user as part of the pre-flight summary.

### How It Works

1. Sample up to 100 documents from the matched set (this sample is shared with pre-flight field validation — array-in-path detection uses the same documents)
2. Build the full prompt for each sample (template + formatted fields)
3. Count tokens using a local tokeniser
4. Extrapolate: `estimated_docs x avg_tokens_per_doc x price_per_token`
5. Display the estimate as part of the pre-flight confirmation prompt

The estimate includes both input tokens (prompt + document) and an estimate for output tokens (based on `max_tokens` config or a reasonable default).

### During Processing

Running cost is tracked and displayed in the progress output — tokens used so far and running cost estimate.

### In the Final Summary

Actual token usage and cost are reported at the end of the run.

Per-model pricing rates are user-defined in the YAML config. The user looks up their provider's pricing and enters the rates. See `data.md` Section 2.11 for the config syntax.

---

## 10. Error Handling

Errors fall into four categories based on when they occur and how they are handled.

| Category | Examples | Handling |
|----------|----------|----------|
| **Config errors** | Missing prompt, invalid YAML, unknown fields | Fail fast at startup with a clear message. No connections opened, no work done. |
| **Pre-flight errors** | DB connection failure, collection doesn't exist, configured fields missing from documents, 0 documents match selection query | Fail before processing. User fixes config or environment and retries. |
| **Per-document errors** | LLM timeout, truncated response, malformed response, rate limit hit, context length exceeded | Log the error, save error status to MongoDB for this document, continue processing remaining documents. Retriable errors are retried up to `max_retries` with backoff; non-retriable errors (e.g., `context_length_exceeded`) are recorded immediately without retries. |
| **Fatal errors** | API key revoked, out of credits, sustained network failure | Stop processing, save progress for all completed documents, exit with clear message. Run is resumable via `--resume`. |

### Per-Document Error Behaviour

- Each failed document gets an error status written to MongoDB (see `data.md` Section 1.2 for error types)
- The run continues — one document failing does not stop the batch
- **Retriable errors** are retried according to `processing.max_retries` and `processing.backoff_seconds`
- **Non-retriable errors** skip retries entirely — the document is immediately recorded as errored. This avoids wasting API calls on errors that cannot resolve by retrying (e.g., a document that exceeds the model's context window will exceed it every time).
- After exhausting retries (retriable) or on first failure (non-retriable), the document is marked as errored and skipped
- `--resume` will retry errored documents on the next run

**Error type retriability:**

| Error Type | Retriable? | Rationale |
|------------|-----------|-----------|
| `timeout` | Yes | Transient network/provider issue |
| `rate_limit` | Yes | Wait and retry |
| `api_error` | Yes | Transient server errors (500/502/503) |
| `context_length_exceeded` | **No** | Document + prompt exceeds model's context window — retrying won't help |
| `truncated_response` | Yes | Model might generate shorter output on retry |
| `malformed_response` | Yes | Model might produce valid JSON on retry |
| `validation_error` | Yes | Model might match schema on retry |

The LLM client classifies errors and marks retriability — see `architecture.md` Section 2.1. The `context_length_exceeded` type is detected from HTTP 400 responses with error messages indicating the context window was exceeded (e.g., "maximum context length" / "context_length_exceeded"). This is distinct from `api_error`, which is the catch-all for other API failures.

### Fatal Error Detection

Not all fatal conditions are immediately obvious. An API key revocation looks like individual API errors until you notice every document is failing. The tool uses two detection mechanisms, implemented by a dedicated FailureDetector component (see `architecture.md` Section 2.11):

**1. Consecutive failure threshold:** If **N consecutive document completions** fail with the same error type (e.g., 10 consecutive `api_error`), escalate to fatal. Configurable via `processing.consecutive_failure_limit`. This catches total systemic failures fast — when every request fails, the streak builds immediately.

**2. Error rate threshold:** Track the last **W document completions** (configurable via `processing.error_rate_window`, default 30). If a single error type accounts for more than **T%** of that window (configurable via `processing.error_rate_threshold`, default 50%), escalate to fatal. This catches gradual systemic issues that consecutive detection misses — e.g., with 20 concurrent workers, a few small documents might succeed between failures, breaking the consecutive streak even though 80% of documents are failing with the same error.

Both mechanisms run on every document completion. Either one triggering is sufficient to escalate.

**Immediately fatal** (no threshold needed): HTTP 401/403 (authentication failure), explicit "out of credits" responses.

### Fatal Error Behaviour

- Processing stops as soon as the fatal condition is detected
- All already-completed document results are safe (written immediately per core principles)
- The run can be resumed with `--resume` once the issue is resolved
- The console displays what was completed before the failure

### Graceful Shutdown (Ctrl+C)

When the user interrupts a run with Ctrl+C, the tool shuts down cleanly rather than killing immediately. No partially-completed documents are ever written — a document either completes its full cycle (LLM call → parse → write to MongoDB) or its work is abandoned entirely.

```
First Ctrl+C:
  1. Set "shutting down" flag
  2. Stop dispatching new documents to workers
  3. Let in-flight workers finish naturally (they're mid-API-call, typically 1-5s)
  4. Each finishing worker writes its result to MongoDB as normal
  5. Update audit log status to "interrupted"
  6. Display: "Shutdown: N completed, M remaining. Use --resume to continue."
  7. Exit cleanly

Second Ctrl+C:
  1. Force exit immediately
  2. In-flight work is abandoned (but all previously-written results are safe)
```

This ensures that after any interruption (graceful or forced), `--resume` can pick up cleanly — there are no half-written results to worry about.

---

## 11. Console Output

### Pre-Flight Summary

Displayed after pre-flight checks, before the user confirms.

```
═══════════════════════════════════════════════════════════════
 ANALYSIS: classification_v1 (run 1)
═══════════════════════════════════════════════════════════════

 Source:     legislation_uk.contexts_80k_unlimited
 Documents:  100 matched (limit: 100)
 Model:      anthropic/claude-sonnet-4
 Est. cost:  ~$0.45 (143,500 tokens)

 Proceed? [y/N]
```

### During Processing

Live progress display with recent activity and running stats.

```
 Progress │██████████████░░░░░░░░░░░░░░░░│ 45/90 (50%)

 ┌────────────────────────────────────────────────────────────┐
 │ Recent:                                                    │
 │   [43] doc_f8a2b1c... ✓ 1.1s                              │
 │   [44] doc_e7d3c9a... ✓ 0.9s                              │
 │   [45] doc_b2e4f1d... ✗ timeout                           │
 └────────────────────────────────────────────────────────────┘

 Stats │ ✓ 44 ok │ ✗ 1 err │ 1.8 docs/s │ ~25s left
 Cost  │ 62,400 tokens │ ~$0.22 so far
```

### Final Summary

Displays run stats followed by auto-aggregation results.

```
═══════════════════════════════════════════════════════════════
 COMPLETE: classification_v1 (run 1)
═══════════════════════════════════════════════════════════════

 Results:  89 successful │ 1 error │ 10 skipped
 Duration: 2m 45s (32.4 docs/min)
 Tokens:   143,500 (~$0.45)

 AGGREGATION (89 successful documents, 1 error):
 ─────────────────────────────────────────────────────────────

 doc_type (4 unique values, 89/89 — 100%):
   regulation  45 (51%)
   statute     25 (28%)
   guidance    14 (16%)
   other        5 (6%)

 confidence (numeric, 89/89 — 100%):
   min=0.65 │ avg=0.87 │ max=0.98

 reasoning (89 unique values, 89/89 — 100%):
   [high cardinality - see output file]

 ─────────────────────────────────────────────────────────────

 Output: output/classification_v1/run_1/
═══════════════════════════════════════════════════════════════
```

The aggregation section displays whatever the auto-aggregation step produced (value counts for low-cardinality fields, numeric stats for number fields). If custom aggregations are configured, those are included too.

---

## 12. Multi-Database Sources (Future)

The current design targets a single database and collection per run. A future enhancement could support multiple sources in a single analysis — e.g., running the same analysis across `legislation_uk`, `legislation_usa`, and `legislation_denmark` collections in one invocation.

This would require:
- Config support for a `sources` array instead of a single `database`/`collection`
- Pre-flight validation across all sources (all must have the required fields)
- Result attribution (tracking which source each document came from)
- Aggregation across and per-source

This is scoped out of the initial build but the design should not preclude it. The single-source implementation should be structured so that multi-source can be added later without major rework.

---

## 13. Audit Log (`_analysis_runs`)

Every run creates a record in a dedicated `_analysis_runs` collection. **Documents are the source of truth** for all processing decisions — existing results detection, version detection, resume skip/retry logic. The audit log is supplementary: it provides data that documents don't carry (full config snapshots for diffs, convenience metadata for display).

**What comes from documents (source of truth):**
- **Existing results detection:** Query source documents for `_analysis.{key}` presence
- **Latest run number:** Derived from the highest `run_N` key found on documents under `_analysis.{key}`
- **Config hash for version detection:** Read from any document's `_analysis.{key}.run_N.config_hash`
- **Resume skip/retry:** Per-document `status` field (skip `success`, retry `error`, process unprocessed)

**What comes from the audit log (supplementary):**
- **Resume with config mismatch:** The previous run's full `config_snapshot` is read to diff and show the user exactly what changed (per-document results only store a `config_hash`, not the full config)
- **Overwrite confirmation:** Run metadata (doc count, timestamp, run number) is read to display what's about to be replaced

**Purpose:**
- Human visibility: "What analyses have been done on this collection?"
- Reproducibility: Full config snapshot for every run (prompt, model, temperature, fields, selection — everything)
- Config comparison: Full config needed for resume mismatch diffs
- Reporting: Duration, cost, success/error counts
- Audit trail: Complete history of all runs for an analysis key

See `data.md` Section 5 for the complete audit log record schema and MongoDB index.

---

## 14. Open Questions

None.

---

## 15. Deferred Items

Items confirmed as non-blocking for implementation. To be resolved when relevant.

| # | Item | Reason Deferred | Blocking? |
|---|------|----------------|-----------|
| 2 | **Adaptive rate limit header reading** | Optimisation for later. Proactive RPM throttling + retry/backoff handles rate limiting for the initial build. Provider headers differ in format, so parsing adds provider-specific complexity. | No |
| 4 | **TPM (tokens per minute) rate limiting** | More complex than RPM — requires estimating input tokens before sending. RPM is the primary constraint and is sufficient for the initial build. | No |

### Resolved (previously deferred)

| # | Item | Resolution |
|---|------|-----------|
| 1 | Audit log document structure | Fully specified — see `data.md` Section 5 |
| 3 | Field formatting config syntax | Two options: `key_value` (default) and `json` — see Section 3 (Field Extraction) and `data.md` Section 2.4 |
| 5 | Custom aggregation config syntax | Three types: `cross_tab`, `flatten_count`, `group_stats` — see Section 3 (Aggregations) and `data.md` Section 2.12 |
| 6 | `--run N` targeting | Modifier for `--resume`/`--overwrite`, error when used alone — see Section 2 (Flags) |
| 7 | Response parsing robustness | JSON mode is always on (`response_format: { type: "json_object" }`). API guarantees valid JSON. `finish_reason` check catches truncation. No non-JSON path needed — see Section 3 (LLM Settings) |
| 8 | Extended thinking parameter mapping | `llm.reasoning_effort` with `low`/`medium`/`high`. Provider-mapped by LLM client (OpenAI: `reasoning_effort`, OpenRouter: `reasoning.effort`). Temperature omitted for reasoning models, `max_completion_tokens` used instead of `max_tokens` — see Section 3 (LLM Settings) and `architecture.md` Section 2.1 |
| 9 | Output schema YAML syntax | Simplified YAML format — see `data.md` Section 2.6 |
| 10 | Cost/pricing config syntax | `pricing.input_per_million` and `pricing.output_per_million` — see `data.md` Section 2.11 |
| 11 | Overwrite disk archive mechanism | Rename to `run_N_archived_YYYYMMDDTHHMMSSZ/` — see Section 7 (Overwrite) |
