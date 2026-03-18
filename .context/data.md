# Custom Analyser - Data Models & Contracts

**Created:** 2026-02-26
**Companion to:** `design.md` (behaviour and workflows), `architecture.md` (code structure)

---

## 1. Per-Document Result

Stored on each source document at `_analysis.{analysis_key}.run_{N}`. See `design.md` Section 7 for resume/versioning behaviour that uses these fields.

**Timestamp convention:** All `processed_at` and datetime fields across all schemas use ISO 8601 format in UTC with `Z` suffix (e.g., `2026-02-24T14:32:01Z`). No timezone offsets — UTC only.

### 1.1 Schema

| Field | Type | Description |
|-------|------|-------------|
| `status` | string, enum: `"success"`, `"error"` | Outcome of processing this document |
| `result` | object \| null | LLM output. Present on success, `null` on error. Shape depends on the analysis — unconstrained unless `output_schema` is configured |
| `error` | object \| null | Error details. Present on error, `null` on success. See Section 1.2 |
| `processed_at` | string (ISO 8601 datetime) | When this result was written |
| `config_hash` | string | SHA-256 hex digest (64 chars). See `design.md` Section 3 for which fields are hashed, `architecture.md` Section 2.9 for the hashing mechanism |
| `model` | string | Model identifier used (e.g., `"anthropic/claude-sonnet-4"`) |
| `tokens` | object | `{ "input": int, "output": int }` — per-document token usage |
| `duration_ms` | int | Processing time in milliseconds |
| `retries` | int | Number of retry attempts (0 = first attempt succeeded) |

### 1.2 Error Object

Present when `status` is `"error"`.

| Field | Type | Description |
|-------|------|-------------|
| `type` | string, enum: `"timeout"`, `"rate_limit"`, `"validation_error"`, `"truncated_response"`, `"malformed_response"`, `"api_error"`, `"context_length_exceeded"` | Error category. `truncated_response`: API returned `finish_reason: "length"` — JSON is incomplete. `malformed_response`: response content isn't valid JSON despite json_mode (should be rare). `context_length_exceeded`: prompt + document exceeds model's context window (HTTP 400 with context length indicator). |
| `message` | string | Human-readable error description |
| `retriable` | bool | Whether this error type was eligible for retries. Non-retriable errors (e.g., `context_length_exceeded`) skip retries entirely. See `design.md` Section 10 for the retriability table |
| `attempts` | int | Total attempts made (including retries). For non-retriable errors, this is always `1` |

### 1.3 Examples

**Success:**

```json
{
  "status": "success",
  "result": { "doc_type": "regulation", "confidence": 0.92 },
  "error": null,
  "processed_at": "2026-02-24T14:32:01Z",
  "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
  "model": "anthropic/claude-sonnet-4",
  "tokens": { "input": 1520, "output": 185 },
  "duration_ms": 1100,
  "retries": 0
}
```

**Error (retriable):**

```json
{
  "status": "error",
  "result": null,
  "error": {
    "type": "validation_error",
    "message": "Missing required field 'doc_type' in response",
    "retriable": true,
    "attempts": 4
  },
  "processed_at": "2026-02-24T14:32:05Z",
  "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
  "model": "anthropic/claude-sonnet-4",
  "tokens": { "input": 4560, "output": 340 },
  "duration_ms": 3400,
  "retries": 3
}
```

**Error (non-retriable):**

```json
{
  "status": "error",
  "result": null,
  "error": {
    "type": "context_length_exceeded",
    "message": "Prompt (145,000 tokens) exceeds model context window (128,000 tokens)",
    "retriable": false,
    "attempts": 1
  },
  "processed_at": "2026-02-24T14:32:02Z",
  "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
  "model": "anthropic/claude-sonnet-4",
  "tokens": { "input": 0, "output": 0 },
  "duration_ms": 200,
  "retries": 0
}
```

### 1.4 Source Document Example (MongoDB)

Shows a source document after two runs of a `classification` analysis. The `_analysis` subtree is managed by the tool — the rest of the document is untouched.

```json
{
  "_id": ObjectId("507f1f77bcf86cd799439011"),
  "title": "Environmental Protection Act 1990",
  "metadata": { "jurisdiction": "UK" },
  "content": "...",

  "_analysis": {
    "classification": {
      "run_1": {
        "status": "success",
        "result": { "doc_type": "regulation", "confidence": 0.85 },
        "error": null,
        "processed_at": "2026-02-24T14:32:01Z",
        "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
        "model": "anthropic/claude-sonnet-4",
        "tokens": { "input": 1520, "output": 185 },
        "duration_ms": 1100,
        "retries": 0
      },
      "run_2": {
        "status": "success",
        "result": { "doc_type": "regulation", "confidence": 0.92 },
        "error": null,
        "processed_at": "2026-02-25T10:15:30Z",
        "config_hash": "b7d1e4f2a8c3901746eb23d0e9c5b4a82f7463d9e0b2a1c3d5e4f6071829503a",
        "model": "anthropic/claude-sonnet-4",
        "tokens": { "input": 1520, "output": 190 },
        "duration_ms": 950,
        "retries": 0
      }
    }
  }
}
```

**Nesting structure:** `_analysis` → `{analysis_key}` → `run_{N}` → result fields. Multiple analysis keys can coexist on the same document (e.g., `_analysis.classification` and `_analysis.cross_references`). The 3-version cap applies per analysis key — when writing `run_N`, scan existing `run_*` keys under `_analysis.{key}`, keep the 2 most recent, and `$unset` any older ones in the same write operation. See `design.md` Section 4 for the storage policy.

---

## 2. Config Model

The complete configuration schema. Loaded from YAML. See `design.md` Section 3 for behavioural effects of each key and Section 3 (Config Hash) for which fields affect version detection.

### 2.1 Analysis Identity

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `analysis_key` | string | yes | — | Unique name for this analysis. Must match `^[a-z0-9_-]+$`. Used in directory paths and MongoDB field paths — see `design.md` Section 3 for behavioural details |

### 2.2 Database Connection

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `database.connection_env_var` | string | yes | — | Name of env var containing MongoDB connection string |
| `database.name` | string | yes | — | Database name. Overridable via `--database` CLI flag |
| `database.collection` | string | yes | — | Collection name. Overridable via `--collection` CLI flag |

### 2.3 Document Selection

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `selection.query` | object | no | `{}` | MongoDB query filter |
| `selection.limit` | int | no | `0` | Max documents to process. `0` = no limit |
| `selection.random_sample` | bool | no | `false` | Randomly sample instead of taking first N. Validation error if `true` when `limit` is `0` |

### 2.4 Field Extraction

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `fields` | list[string] | yes | — | Document fields to extract. Supports dot notation for nested fields (e.g., `"metadata.jurisdiction"`). Dot notation through arrays is a pre-flight error — see `design.md` Section 3 |
| `field_format` | string | no | `"key_value"` | How extracted fields are formatted in the `{document}` placeholder. Options: `"key_value"` (one field per line as `name: value`), `"json"` (JSON object) |

### 2.5 Prompt

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `prompt` | string | yes | — | Prompt template. `{document}` is replaced with formatted fields, `{schema}` with the output schema if defined. If the prompt doesn't contain the word "JSON", the prompt builder appends a standard JSON instruction (required by the API). See `architecture.md` Section 2.6 for substitution mechanism |

### 2.6 Output Schema

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `output_schema` | object \| null | no | `null` | Expected result structure — injected into prompt at `{schema}` and used for response validation via `jsonschema`. See `architecture.md` Section 2.3 for validation mechanism |

**YAML syntax:** Simplified field definitions translated to JSON Schema by the Schema Validator.

```yaml
output_schema:
  doc_type:
    type: string
    enum: [regulation, statute, guidance, other]
  confidence:
    type: number
  reasoning:
    type: string
```

Supported types: `string`, `number`, `integer`, `boolean`, `array`, `object`. Supported constraints: `enum` (for strings), nested `properties` (for objects), `items` (for arrays). This covers the common use cases without exposing full JSON Schema complexity.

### 2.7 LLM Settings

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `llm.model_id` | string | yes | — | Model identifier (e.g., `"openai/gpt-5-pro"`, `"anthropic/claude-sonnet-4"`) |
| `llm.temperature` | float | no | `0` | Sampling temperature. `0` = deterministic. **Ignored when `reasoning_effort` is set** — omitted from API request |
| `llm.max_tokens` | int \| null | no | `null` | Max output tokens. `null` = model default. Sent as `max_completion_tokens` for reasoning models (see `architecture.md` Section 2.1) |
| `llm.reasoning_effort` | string \| null | no | `null` | Reasoning depth for models that support it (OpenAI o-series, GPT-5 series). Values: `"low"`, `"medium"`, `"high"`. When set, temperature is omitted and max_tokens is sent as max_completion_tokens. See `design.md` Section 3 for behavioural details |

> **Note:** JSON mode (`response_format: { type: "json_object" }`) is always on — not a config option. See `design.md` Section 3 (LLM Settings).

### 2.8 API Provider

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `api.provider` | string | yes | — | API backend. Currently: `"openrouter"`, `"openai"` |
| `api.api_key_env_var` | string | yes | — | Name of env var containing the API key |
| `api.base_url` | string \| null | no | provider-specific | API base URL. Provider defaults used when not specified |
| `api.timeout_seconds` | int | no | `120` | Request timeout in seconds. LLM responses can take 30-120s; connect timeout is separate (see `architecture.md` Section 2.7) |

### 2.9 Processing

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `processing.max_concurrent` | int | no | `20` | Number of concurrent workers |
| `processing.max_retries` | int | no | `3` | Max retries per document on failure |
| `processing.backoff_seconds` | list[number] | no | `[1, 3, 8]` | Backoff intervals between retries. Length should match `max_retries`. If fewer entries than retries, last value is reused |
| `processing.requests_per_minute` | int | no | `0` | RPM rate limit. `0` = no limit |
| `processing.consecutive_failure_limit` | int | no | `10` | Consecutive same-type failures before fatal error. See `design.md` Section 10 |
| `processing.error_rate_window` | int | no | `30` | Number of recent completions to evaluate for error rate threshold. See `design.md` Section 10 |
| `processing.error_rate_threshold` | float | no | `0.5` | Fatal if a single error type exceeds this fraction of the error rate window (0.0–1.0). See `design.md` Section 10 |

### 2.10 Logging

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `logging.console_level` | string | no | `"INFO"` | Console log level. Standard Python levels: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `logging.file_level` | string | no | `"DEBUG"` | File log level |

### 2.11 Cost / Pricing

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `pricing.input_per_million` | float | no | `0` | Cost per million input tokens in USD. User looks up from provider pricing page |
| `pricing.output_per_million` | float | no | `0` | Cost per million output tokens in USD |

If both are `0`, cost estimation is skipped (tokens are still tracked and reported, just no dollar amounts).

### 2.12 Custom Aggregations

| Field | Type | Required | Default | Constraints |
|-------|------|----------|---------|-------------|
| `aggregations` | list[object] \| null | no | `null` | User-defined aggregation definitions. Each entry has `name`, `type`, and type-specific fields |

**Aggregation types:**

```yaml
aggregations:
  # Cross-tabulate two fields
  - name: "type_by_jurisdiction"
    type: "cross_tab"
    row_field: "doc_type"
    column_field: "jurisdiction"

  # Flatten arrays and count values
  - name: "all_cross_references"
    type: "flatten_count"
    field: "cross_references"

  # Numeric stats grouped by a categorical field
  - name: "confidence_by_type"
    type: "group_stats"
    group_by: "doc_type"
    stat_field: "confidence"
```

All aggregation fields reference keys within the `result` object from successful documents. See `design.md` Section 3 (Aggregations) for behaviour.

---

## 3. Disk Output Schemas

Output is written to `output/{analysis_key}/run_{N}/`. See `design.md` Section 4 for the directory structure and storage policy.

### 3.1 Per-Document Result File (`results/{doc_id}.json`)

Self-contained per-document result file. Includes source fields and rendered prompt so results are reproducible without database access.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Source document's MongoDB `ObjectId` as 24-char hex string. Used as the filename (`{doc_id}.json`) |
| `status` | string | Same as Section 1.1 (`"success"` or `"error"`) |
| `result` | object \| null | LLM output. Same as Section 1.1 |
| `error` | object \| null | Error details. Same as Section 1.2 |
| `processed_at` | string (ISO 8601) | When this result was written |
| `config_hash` | string | Config hash that produced this result |
| `model` | string | Model identifier used |
| `tokens` | object | `{ "input": int, "output": int }` |
| `duration_ms` | int | Processing time in milliseconds |
| `retries` | int | Retry attempts (0 = first attempt succeeded) |
| `source_fields` | object | The extracted fields from the source document (as configured in `fields`) |
| `full_prompt` | string | The complete prompt text sent to the LLM (template with fields substituted) |

> The disk file includes `doc_id` (the source document's `_id`) plus the 8 fields from the MongoDB per-document result (Section 1.1), then adds `source_fields` and `full_prompt` to make each result fully self-contained.

**Example:**

```json
{
  "doc_id": "507f1f77bcf86cd799439011",
  "status": "success",
  "result": { "doc_type": "regulation", "confidence": 0.92 },
  "error": null,
  "processed_at": "2026-02-24T14:32:01Z",
  "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
  "model": "anthropic/claude-sonnet-4",
  "tokens": { "input": 1520, "output": 185 },
  "duration_ms": 1100,
  "retries": 0,
  "source_fields": {
    "title": "Environmental Protection Act 1990",
    "metadata.jurisdiction": "UK"
  },
  "full_prompt": "Classify the following document...\n\nDocument:\ntitle: Environmental Protection Act 1990\njurisdiction: UK\n\nRespond with JSON..."
}
```

### 3.2 Aggregation File (`aggregation.json`)

Written once after all documents are processed. Contains auto-aggregation results and any custom aggregation output.

| Field | Type | Description |
|-------|------|-------------|
| `run_number` | int | Which run produced this aggregation |
| `document_count` | int | Total documents in this run |
| `success_count` | int | Documents with status `"success"` |
| `error_count` | int | Documents with status `"error"` |
| `field_discovery` | object | Keys = field names found in results, values = occurrence count and percentage. Percentages are calculated over successful documents (`success_count`) — errored documents have no result to aggregate |
| `value_counts` | object | Keys = field names with ≤ 20 unique values, values = `{ value: count }` mappings. See `design.md` Section 3 (Aggregations) for the cardinality threshold |
| `numeric_stats` | object | Keys = numeric field names, values = `{ "min": number, "max": number, "mean": number }` |
| `custom` | object \| null | Output from user-defined custom aggregations. `null` if none configured |

**Example:**

```json
{
  "run_number": 1,
  "document_count": 90,
  "success_count": 89,
  "error_count": 1,
  "field_discovery": {
    "doc_type": { "count": 89, "percentage": 100.0 },
    "confidence": { "count": 89, "percentage": 100.0 },
    "reasoning": { "count": 89, "percentage": 100.0 }
  },
  "value_counts": {
    "doc_type": {
      "regulation": 45,
      "statute": 25,
      "guidance": 14,
      "other": 5
    }
  },
  "numeric_stats": {
    "confidence": { "min": 0.65, "max": 0.98, "mean": 0.87 }
  },
  "custom": null
}
```

### 3.3 Frozen Config Snapshot (`config.yaml`)

Verbatim copy of the YAML config file used for this run. Not transformed or filtered.

---

## 4. Inter-Component Data Contracts

Internal data shapes that flow between components. See `architecture.md` Section 4 for flow direction (who produces, who consumes).

### 4.1 Document (extracted)

One per matched source document. Contains the extracted fields configured for this analysis.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Source document's MongoDB `ObjectId` as a 24-char hex string (e.g., `"507f1f77bcf86cd799439011"`). Non-ObjectId `_id` values are not supported |
| `source_fields` | dict[string, any] | Extracted field values from the source document, keyed by field path as configured (e.g., `{"title": "...", "metadata.jurisdiction": "UK"}`) |

### 4.2 PromptRequest

The fully assembled prompt ready to send to the LLM.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Which document this prompt is for (carried through for result attribution) |
| `full_prompt` | string | The complete prompt text sent to the LLM (template with `{document}` and `{schema}` substituted) |

### 4.3 RawLLMResponse

The raw API response before any parsing. **Assembly note:** The LLM provider's `send()` method returns the LLM-specific fields (content, finish_reason, tokens, model). The worker attaches `doc_id` — the provider is document-agnostic. See `architecture.md` Section 2.1.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Which document this response is for (attached by the worker, not the provider) |
| `content` | string | The raw text content from the LLM response |
| `finish_reason` | string | API's finish reason — `"stop"` (normal completion) or `"length"` (truncated). The Response Parser checks this before attempting JSON parsing; `"length"` is a `truncated_response` error |
| `input_tokens` | int | Input token count (from API response) |
| `output_tokens` | int | Output token count (from API response). For reasoning models, this includes reasoning tokens (billed as output) |
| `model` | string | Model that actually responded (may differ from requested if provider routes) |

### 4.4 ParsedResult

Structured data extracted from a raw LLM response.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Which document this result is for |
| `data` | object | The parsed structured output (JSON extracted from the raw response content) |

> Subject to schema validation when `output_schema` is configured. See `architecture.md` Section 2.3 for the validation mechanism.

### 4.5 PreflightResult

Summary data for the CLI's pre-flight display and user confirmation. See `design.md` Section 6 (step 2) and Section 2.1.

| Field | Type | Description |
|-------|------|-------------|
| `document_count` | int | Number of documents matching selection criteria |
| `field_coverage` | dict[string, FieldCoverage] | Per-field coverage stats across matched documents. See Section 4.5.1 |
| `cost_estimate` | CostEstimate | Estimated tokens and cost. See Section 4.5.2 |
| `version_status` | VersionStatus | Whether results exist, config changed, which run number. See Section 4.5.3 |

#### 4.5.1 FieldCoverage

| Field | Type | Description |
|-------|------|-------------|
| `field` | string | Field path (e.g., `"metadata.jurisdiction"`) |
| `total_docs` | int | Total matched documents |
| `docs_with_field` | int | Documents that have this field |
| `percentage` | float | Coverage percentage |

#### 4.5.2 CostEstimate

| Field | Type | Description |
|-------|------|-------------|
| `sample_size` | int | Number of documents sampled for estimation |
| `avg_input_tokens` | int | Average input tokens per document (from sample) |
| `estimated_output_tokens` | int | Estimated output tokens per document (from `max_tokens` or default) |
| `total_estimated_tokens` | int | Extrapolated total across all documents |
| `estimated_cost` | float | Estimated cost in USD |

#### 4.5.3 VersionStatus

| Field | Type | Description |
|-------|------|-------------|
| `has_existing_results` | bool | Whether any runs exist for this `analysis_key` |
| `latest_run_number` | int \| null | Most recent run number, if any |
| `config_changed` | bool | Whether current config hash differs from latest run's hash |
| `next_run_number` | int | The run number that will be used (1 if first run, N+1 if new version) |

### 4.6 ProgressEvent

Per-document completion event for the live progress display. See `design.md` Section 11.

| Field | Type | Description |
|-------|------|-------------|
| `doc_id` | string | Which document completed |
| `status` | string | `"success"` or `"error"` |
| `duration_ms` | int | Processing time for this document |
| `error_message` | string \| null | Error description if failed, `null` on success |
| `tokens` | object | `{ "input": int, "output": int }` for this document |
| `sequence_number` | int | 1-indexed position in the processing order (e.g., 45th document processed) |

### 4.7 RunResult

Final run summary. See `design.md` Section 11 for how this is displayed.

| Field | Type | Description |
|-------|------|-------------|
| `run_number` | int | Which run this was |
| `success_count` | int | Documents completed successfully |
| `error_count` | int | Documents that errored after all retries |
| `skipped_count` | int | Documents skipped (resume mode — already successful) |
| `total_duration_seconds` | float | Wall-clock time for the entire run |
| `total_tokens` | object | `{ "input": int, "output": int }` across all documents |
| `total_cost` | float | Actual cost based on token usage and pricing config |

### 4.8 AggregationSummary

The canonical aggregation shape produced by the Aggregator component.

| Field | Type | Description |
|-------|------|-------------|
| `run_number` | int | Which run produced this aggregation |
| `document_count` | int | Total documents in this run |
| `success_count` | int | Documents with status `"success"` |
| `error_count` | int | Documents with status `"error"` |
| `field_discovery` | object | Keys = field names found in results, values = occurrence count and percentage. Percentages are calculated over successful documents (`success_count`) — errored documents have no result to aggregate |
| `value_counts` | object | Keys = field names with ≤ 20 unique values, values = `{ value: count }` mappings. See `design.md` Section 3 (Aggregations) for the cardinality threshold |
| `numeric_stats` | object | Keys = numeric field names, values = `{ "min": number, "max": number, "mean": number }` |
| `custom` | object \| null | Output from user-defined custom aggregations. `null` if none configured |

> **Note:** This is the canonical aggregation shape. The Result Writer writes it directly to disk as `aggregation.json` (Section 3.2). The CLI receives it separately from `RunResult` — it is not embedded inside `RunResult`.

---

## 5. Audit Log Record (`_analysis_runs` collection)

One record per run. See `design.md` Section 13 for the purpose of the audit log and which pre-flight operations read from it.

### 5.1 Schema

| Field | Type | Description |
|-------|------|-------------|
| `_id` | ObjectId | MongoDB auto-generated |
| `analysis_key` | string | Which analysis this run belongs to |
| `run_number` | int | Sequential run number within this analysis key |
| `config_hash` | string | SHA-256 hex digest of analysis-affecting config fields |
| `config_snapshot` | object | Full config as-is — everything needed to reproduce this run |
| `status` | string, enum: `"running"`, `"completed"`, `"interrupted"` | Current run state |
| `started_at` | string (ISO 8601) | When the run began |
| `completed_at` | string (ISO 8601) \| null | When the run finished. `null` if still running or interrupted |
| `cli_flags` | object | CLI flags used (e.g., `{"resume": false, "overwrite": false, "dry_run": false, "run": null}`) |
| `counts` | object | `{ "total": int, "success": int, "error": int, "skipped": int }` |
| `tokens` | object | `{ "input": int, "output": int }` |
| `estimated_cost` | float | Cost based on token usage and pricing config |
| `duration_seconds` | float | Wall-clock time for the run |
| `resumed_from_run_number` | int \| null | Run number being resumed, if this is a resume. `null` otherwise |
| `original_config_snapshot` | object \| null | The original run's config, if resumed with a config mismatch. `null` otherwise |

### 5.2 Index

```
{ analysis_key: 1, run_number: -1 }
```

Covers all pre-flight queries: "find latest run for this key" (sort by run_number desc, limit 1), "find specific run N" (equality on both fields), "list all runs for a key" (range on analysis_key).

### 5.3 Example

```json
{
  "_id": ObjectId("..."),
  "analysis_key": "classification_v1",
  "run_number": 1,
  "config_hash": "a3f8c2d1e4b7906835fa12c9d0e8b4a71f6352c8d9e0a1b2c3d4e5f607182940",
  "config_snapshot": { "analysis_key": "classification_v1", "prompt": "...", "..." : "..." },
  "status": "completed",
  "started_at": "2026-02-24T14:30:00Z",
  "completed_at": "2026-02-24T14:35:00Z",
  "cli_flags": { "resume": false, "overwrite": false, "dry_run": false, "run": null },
  "counts": { "total": 100, "success": 89, "error": 1, "skipped": 10 },
  "tokens": { "input": 143500, "output": 18500 },
  "estimated_cost": 0.45,
  "duration_seconds": 300,
  "resumed_from_run_number": null,
  "original_config_snapshot": null
}
```
