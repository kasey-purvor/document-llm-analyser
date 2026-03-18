# Custom Analyser

A CLI tool for batch document analysis using LLMs. It queries documents from MongoDB, sends each to an LLM with a custom prompt, and stores structured results back to MongoDB and disk.

Built for repeatable, configurable analysis runs — change your prompt or model, run again, and get a new versioned result set. Every document result is written immediately as it completes, so interrupted runs can be resumed without re-processing.

![Processing Flow](docs/flow.png)

## What It Does

- Queries documents from a MongoDB collection using configurable filters
- Extracts specified fields (supports nested dot notation) from each document
- Builds a prompt from a user-defined template and the extracted fields
- Sends each document to an LLM via OpenRouter or OpenAI's API
- Optionally validates responses against a user-defined schema
- Writes results back to MongoDB (embedded on source documents) and to disk as individual JSON files
- Produces aggregation summaries — field distributions, value counts, numeric stats
- Tracks versions automatically when config changes between runs

## Key Properties

- **Crash-safe**: every document result is written to both MongoDB and disk the moment it completes
- **Resumable**: interrupted runs pick up where they left off with `--resume`
- **Concurrent**: up to 20 parallel workers (configurable), rate-limited to stay within provider limits
- **Versioned**: config changes automatically create new run versions; old results are never destroyed
- **Self-contained output**: each result file includes the source fields and the exact prompt sent, so results are reproducible without database access

## Quick Start

**Requirements:** Python 3.11+, MongoDB

```bash
# Install
pip install -e .

# Copy and edit the example config
cp example_config.yaml my_analysis.yaml
# Set your MongoDB URI and API key as environment variables

# Run
python -m custom_analyser --config my_analysis.yaml

# Preview without making any LLM calls
python -m custom_analyser --config my_analysis.yaml --dry-run

# Resume an interrupted run
python -m custom_analyser --config my_analysis.yaml --resume
```

## Configuration

All behaviour is driven by a single YAML config file. See `example_config.yaml` for the full template with comments.

The config covers: MongoDB connection, document selection (query filters, limits, random sampling), field extraction, prompt template, LLM settings (model, temperature, reasoning effort), API provider, processing controls (concurrency, retries, rate limiting), optional output schema validation, cost estimation, and custom aggregations.

## Output

Results are written to `output/{analysis_key}/run_{N}/`:

```
output/
  my_analysis/
    run_1/
      config.yaml           # frozen config snapshot
      run.log               # full debug log
      results/
        {doc_id}.json       # per-document result + source fields + prompt
      aggregation.json      # field distributions, value counts, stats
```
