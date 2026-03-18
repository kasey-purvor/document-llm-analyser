# Project Setup & Configuration Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Set up project scaffolding, test infrastructure, and config loader — the foundation everything else builds on.

**Architecture:** Flat Python package (`custom_analyser/`) with `pyproject.toml` for dependency management. Config loading uses Pydantic v2 for typed nested models with validation. All tests use pytest with a shared `write_config` fixture for YAML temp file creation.

**Tech Stack:** Python 3.11, Pydantic v2, PyYAML, pytest

**Prerequisites:**
- Conda environment `document_llm_analyser` activated (Task 1 verifies/creates it)
- Git repo initialized (Task 1 handles this if needed)

---

### Task 1: Project Scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `custom_analyser/__init__.py`
- Create: `custom_analyser/__main__.py`
- Create: `.gitignore`

- [x] **1.1: Verify conda environment exists and activate**

Run:
```bash
conda env list | grep document_llm_analyser
```

If the environment exists, activate it:
```bash
conda activate document_llm_analyser
```

If it does NOT exist, create and activate:
```bash
conda create -n document_llm_analyser python=3.11 -y
conda activate document_llm_analyser
```

Verify: `python --version` should show Python 3.11.x

- [x] **1.2: Create `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[project]
name = "custom-analyser"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "pymongo>=4.6",
    "httpx>=0.27",
    "rich>=13.7",
    "jsonschema>=4.21",
    "tiktoken>=0.6",
    "pyyaml>=6.0",
    "pydantic>=2.6",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
]

[tool.setuptools.packages.find]
include = ["custom_analyser*"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [x] **1.3: Create package directory and files**

Create `custom_analyser/__init__.py`:
```python
"""Custom Analyser - batch document analysis with LLMs."""
```

Create `custom_analyser/__main__.py`:
```python
"""Entry point for python -m custom_analyser."""


def main():
    print("custom_analyser - not yet implemented")


if __name__ == "__main__":
    main()
```

Create empty `tests/` directory (files added in Task 2).

- [x] **1.4: Install package and verify**

Run:
```bash
pip install -e ".[dev]"
```
Expected: Installs successfully with all dependencies.

Verify entry point:
```bash
python -m custom_analyser
```
Expected output: `custom_analyser - not yet implemented`

Verify pytest:
```bash
pytest
```
Expected: `no tests ran` or exit code 5 (no tests collected). No errors.

- [x] **1.5: Initialize git repo and create .gitignore**

Run:
```bash
git init
```

Create `.gitignore`:
```
# Python
__pycache__/
*.pyc
*.egg-info/
dist/
build/

# Environment
.env

# Output
output/

# IDE
.vscode/
.idea/
```

- [x] **1.6: Commit**

```bash
git add pyproject.toml custom_analyser/__init__.py custom_analyser/__main__.py .gitignore
git commit -m "feat: project scaffolding with pyproject.toml and package structure"
```

  ✓ Done — 1.1 env did not exist, created fresh. Python 3.11.14 confirmed.

---

### Task 2: Test Infrastructure

**Files:**
- Create: `tests/__init__.py`
- Create: `tests/conftest.py`
- Create: `tests/test_smoke.py` (temporary — deleted at end of task)

- [x] **2.1: Create test directory files**

Create `tests/__init__.py` (empty file).

Create `tests/conftest.py`:
```python
"""Shared test fixtures."""

from pathlib import Path

import pytest
import yaml


@pytest.fixture
def write_config(tmp_path):
    """Write a config dict as YAML to a temp file and return the path.

    Can be called multiple times within a single test - each call
    creates a uniquely-named file.
    """
    counter = [0]

    def _write(config_dict: dict) -> Path:
        counter[0] += 1
        path = tmp_path / f"config_{counter[0]}.yaml"
        with open(path, "w") as f:
            yaml.dump(config_dict, f)
        return path

    return _write
```

- [x] **2.2: Write smoke test to verify fixture works**

Create `tests/test_smoke.py`:
```python
"""Smoke test - verifies test infrastructure works. Delete after Task 2."""

import yaml


def test_write_config_creates_yaml_file(write_config):
    """write_config fixture creates a valid YAML file from a dict."""
    data = {"key": "value", "nested": {"inner": 42}}
    path = write_config(data)

    assert path.exists()
    with open(path) as f:
        loaded = yaml.safe_load(f)
    assert loaded == data


def test_write_config_creates_unique_files(write_config):
    """Multiple calls within one test create separate files."""
    path_a = write_config({"a": 1})
    path_b = write_config({"b": 2})

    assert path_a != path_b
    assert path_a.exists()
    assert path_b.exists()
```

- [x] **2.3: Run tests and verify**

Run: `pytest tests/test_smoke.py -v`

Expected:
```
tests/test_smoke.py::test_write_config_creates_yaml_file PASSED
tests/test_smoke.py::test_write_config_creates_unique_files PASSED
```

- [x] **2.4: Delete smoke test and commit**

Delete `tests/test_smoke.py` — it was only for verifying the fixture.

```bash
git add tests/__init__.py tests/conftest.py
git commit -m "feat: test infrastructure with write_config fixture"
```

  ✓ Done as specified

---

### Task 3: Config Model - Happy Path (TDD)

**Files:**
- Create: `tests/test_config.py`
- Create: `custom_analyser/config.py`

**Reference:**
- Config field definitions: `.context/data.md` Section 2 (types, defaults, constraints)
- Hash mechanism: `.context/architecture.md` Section 2.9

- [x] **3.1: Write happy-path tests**

Create `tests/test_config.py`:
```python
"""Tests for config loading and validation."""

from custom_analyser.config import load_config


def _minimal_config():
    """Minimal valid config - only required fields."""
    return {
        "analysis_key": "test_analysis",
        "database": {
            "connection_env_var": "MONGO_URI",
            "name": "test_db",
            "collection": "test_collection",
        },
        "fields": ["title", "content"],
        "prompt": "Analyse this: {document}",
        "llm": {
            "model_id": "openai/gpt-4o-mini",
        },
        "api": {
            "provider": "openrouter",
            "api_key_env_var": "API_KEY",
        },
    }


def test_load_full_config(write_config):
    """Loading a config with all fields specified preserves every value."""
    config_dict = {
        "analysis_key": "classification-v1",
        "database": {
            "connection_env_var": "MONGO_URI",
            "name": "legislation_db",
            "collection": "documents",
        },
        "selection": {
            "query": {"status": "active"},
            "limit": 100,
            "random_sample": True,
        },
        "fields": ["title", "metadata.jurisdiction", "content"],
        "field_format": "json",
        "prompt": "Classify this document:\n{document}\n{schema}",
        "output_schema": {
            "doc_type": {"type": "string", "enum": ["regulation", "statute"]},
            "confidence": {"type": "number"},
        },
        "llm": {
            "model_id": "anthropic/claude-sonnet-4",
            "temperature": 0.5,
            "max_tokens": 500,
            "reasoning_effort": "medium",
        },
        "api": {
            "provider": "openai",
            "api_key_env_var": "OPENAI_KEY",
            "base_url": "https://custom.api.com",
            "timeout_seconds": 60,
        },
        "processing": {
            "max_concurrent": 10,
            "max_retries": 5,
            "backoff_seconds": [2, 5, 10, 20, 40],
            "requests_per_minute": 100,
            "consecutive_failure_limit": 5,
            "error_rate_window": 50,
            "error_rate_threshold": 0.3,
        },
        "logging": {
            "console_level": "WARNING",
            "file_level": "INFO",
        },
        "pricing": {
            "input_per_million": 3.0,
            "output_per_million": 15.0,
        },
        "aggregations": [
            {
                "name": "type_by_jurisdiction",
                "type": "cross_tab",
                "row_field": "doc_type",
                "column_field": "jurisdiction",
            },
        ],
    }

    config = load_config(write_config(config_dict))

    # Top-level fields
    assert config.analysis_key == "classification-v1"
    assert config.fields == ["title", "metadata.jurisdiction", "content"]
    assert config.field_format == "json"
    assert "Classify this document" in config.prompt
    assert config.output_schema["doc_type"]["type"] == "string"

    # Database
    assert config.database.connection_env_var == "MONGO_URI"
    assert config.database.name == "legislation_db"
    assert config.database.collection == "documents"

    # Selection
    assert config.selection.query == {"status": "active"}
    assert config.selection.limit == 100
    assert config.selection.random_sample is True

    # LLM
    assert config.llm.model_id == "anthropic/claude-sonnet-4"
    assert config.llm.temperature == 0.5
    assert config.llm.max_tokens == 500
    assert config.llm.reasoning_effort == "medium"

    # API
    assert config.api.provider == "openai"
    assert config.api.api_key_env_var == "OPENAI_KEY"
    assert config.api.base_url == "https://custom.api.com"
    assert config.api.timeout_seconds == 60

    # Processing
    assert config.processing.max_concurrent == 10
    assert config.processing.max_retries == 5
    assert config.processing.backoff_seconds == [2.0, 5.0, 10.0, 20.0, 40.0]
    assert config.processing.requests_per_minute == 100
    assert config.processing.consecutive_failure_limit == 5
    assert config.processing.error_rate_window == 50
    assert config.processing.error_rate_threshold == 0.3

    # Logging
    assert config.logging.console_level == "WARNING"
    assert config.logging.file_level == "INFO"

    # Pricing
    assert config.pricing.input_per_million == 3.0
    assert config.pricing.output_per_million == 15.0

    # Aggregations
    assert len(config.aggregations) == 1
    assert config.aggregations[0]["name"] == "type_by_jurisdiction"


def test_load_minimal_config_defaults(write_config):
    """Loading config with only required fields populates all defaults."""
    config = load_config(write_config(_minimal_config()))

    # Required fields are set
    assert config.analysis_key == "test_analysis"
    assert config.database.name == "test_db"
    assert config.fields == ["title", "content"]
    assert config.prompt == "Analyse this: {document}"
    assert config.llm.model_id == "openai/gpt-4o-mini"
    assert config.api.provider == "openrouter"

    # Optional top-level fields
    assert config.field_format == "key_value"
    assert config.output_schema is None
    assert config.aggregations is None

    # Selection defaults
    assert config.selection.query == {}
    assert config.selection.limit == 0
    assert config.selection.random_sample is False

    # LLM defaults
    assert config.llm.temperature == 0.0
    assert config.llm.max_tokens is None
    assert config.llm.reasoning_effort is None

    # API defaults
    assert config.api.base_url is None
    assert config.api.timeout_seconds == 120

    # Processing defaults
    assert config.processing.max_concurrent == 20
    assert config.processing.max_retries == 3
    assert config.processing.backoff_seconds == [1.0, 3.0, 8.0]
    assert config.processing.requests_per_minute == 0
    assert config.processing.consecutive_failure_limit == 10
    assert config.processing.error_rate_window == 30
    assert config.processing.error_rate_threshold == 0.5

    # Logging defaults
    assert config.logging.console_level == "INFO"
    assert config.logging.file_level == "DEBUG"

    # Pricing defaults
    assert config.pricing.input_per_million == 0.0
    assert config.pricing.output_per_million == 0.0
```

- [x] **3.2: Run tests, verify they fail**

Run: `pytest tests/test_config.py -v`

Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.config'`

- [x] **3.3: Implement `custom_analyser/config.py`**

Note: This first version uses loose types (`str` instead of `Literal`, no `Field(pattern=...)`) — validation constraints are added in Task 4 via TDD.

```python
"""Configuration loading and validation for the custom analyser."""

from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field


class DatabaseConfig(BaseModel):
    connection_env_var: str
    name: str
    collection: str


class SelectionConfig(BaseModel):
    query: dict[str, Any] = Field(default_factory=dict)
    limit: int = 0
    random_sample: bool = False


class LLMConfig(BaseModel):
    model_id: str
    temperature: float = 0.0
    max_tokens: Optional[int] = None
    reasoning_effort: Optional[str] = None


class APIConfig(BaseModel):
    provider: str
    api_key_env_var: str
    base_url: Optional[str] = None
    timeout_seconds: int = 120


class ProcessingConfig(BaseModel):
    max_concurrent: int = 20
    max_retries: int = 3
    backoff_seconds: list[float] = Field(default_factory=lambda: [1.0, 3.0, 8.0])
    requests_per_minute: int = 0
    consecutive_failure_limit: int = 10
    error_rate_window: int = 30
    error_rate_threshold: float = 0.5


class LoggingConfig(BaseModel):
    console_level: str = "INFO"
    file_level: str = "DEBUG"


class PricingConfig(BaseModel):
    input_per_million: float = 0.0
    output_per_million: float = 0.0


class Config(BaseModel):
    analysis_key: str
    database: DatabaseConfig
    selection: SelectionConfig = Field(default_factory=SelectionConfig)
    fields: list[str]
    field_format: str = "key_value"
    prompt: str
    output_schema: Optional[dict[str, Any]] = None
    llm: LLMConfig
    api: APIConfig
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    pricing: PricingConfig = Field(default_factory=PricingConfig)
    aggregations: Optional[list[dict[str, Any]]] = None


def load_config(path: Path | str) -> Config:
    """Load and validate a YAML config file.

    Raises:
        FileNotFoundError: If the config file doesn't exist.
        ValueError: If the file is empty or not a YAML mapping.
        pydantic.ValidationError: If config values fail validation.
    """
    path = Path(path)
    with open(path) as f:
        data = yaml.safe_load(f)
    if data is None:
        raise ValueError(f"Config file is empty: {path}")
    if not isinstance(data, dict):
        raise ValueError(
            f"Config file must contain a YAML mapping, got {type(data).__name__}: {path}"
        )
    return Config.model_validate(data)
```

- [x] **3.4: Run tests, verify they pass**

Run: `pytest tests/test_config.py -v`

Expected:
```
tests/test_config.py::test_load_full_config PASSED
tests/test_config.py::test_load_minimal_config_defaults PASSED
```

- [x] **3.5: Commit**

```bash
git add custom_analyser/config.py tests/test_config.py
git commit -m "feat: config model with Pydantic v2 and load_config"
```

  ✓ Done as specified

---

### Task 4: Config Validation (TDD)

**Files:**
- Modify: `tests/test_config.py`
- Modify: `custom_analyser/config.py`

This task adds validation constraints to the Config model. The happy-path tests from Task 3 continue to pass. New tests drive adding `Literal` types, `Field(pattern=...)`, range constraints, and `extra="forbid"`.

- [x] **4.1: Write validation tests**

Add these imports at the top of `tests/test_config.py` (below existing imports):
```python
import pytest
from pydantic import ValidationError
```

Add these test functions at the end of `tests/test_config.py`:
```python
def test_invalid_analysis_key_format(write_config):
    """analysis_key with uppercase or special chars is rejected."""
    config_dict = _minimal_config()
    config_dict["analysis_key"] = "Invalid Key!"
    with pytest.raises(ValidationError, match="analysis_key"):
        load_config(write_config(config_dict))


def test_invalid_field_format(write_config):
    """field_format must be 'key_value' or 'json'."""
    config_dict = _minimal_config()
    config_dict["field_format"] = "xml"
    with pytest.raises(ValidationError, match="field_format"):
        load_config(write_config(config_dict))


def test_invalid_api_provider(write_config):
    """api.provider must be 'openrouter' or 'openai'."""
    config_dict = _minimal_config()
    config_dict["api"]["provider"] = "anthropic"
    with pytest.raises(ValidationError, match="provider"):
        load_config(write_config(config_dict))


def test_invalid_reasoning_effort(write_config):
    """llm.reasoning_effort must be low, medium, or high."""
    config_dict = _minimal_config()
    config_dict["llm"]["reasoning_effort"] = "extreme"
    with pytest.raises(ValidationError, match="reasoning_effort"):
        load_config(write_config(config_dict))


def test_invalid_log_level(write_config):
    """Logging levels must be DEBUG, INFO, WARNING, or ERROR."""
    config_dict = _minimal_config()
    config_dict["logging"] = {"console_level": "TRACE"}
    with pytest.raises(ValidationError, match="console_level"):
        load_config(write_config(config_dict))


def test_missing_required_field(write_config):
    """Missing a required top-level field raises ValidationError."""
    config_dict = _minimal_config()
    del config_dict["prompt"]
    with pytest.raises(ValidationError, match="prompt"):
        load_config(write_config(config_dict))


def test_missing_required_nested_field(write_config):
    """Missing a required nested field raises ValidationError."""
    config_dict = _minimal_config()
    del config_dict["database"]["name"]
    with pytest.raises(ValidationError, match="name"):
        load_config(write_config(config_dict))


def test_error_rate_threshold_out_of_range(write_config):
    """error_rate_threshold must be between 0.0 and 1.0."""
    config_dict = _minimal_config()
    config_dict["processing"] = {"error_rate_threshold": 1.5}
    with pytest.raises(ValidationError, match="error_rate_threshold"):
        load_config(write_config(config_dict))


def test_unknown_config_key_rejected(write_config):
    """Unknown top-level config keys are rejected (catches typos)."""
    config_dict = _minimal_config()
    config_dict["anlaysis_key_typo"] = "oops"
    with pytest.raises(ValidationError):
        load_config(write_config(config_dict))


def test_empty_config_file(tmp_path):
    """Empty config file raises ValueError."""
    path = tmp_path / "empty.yaml"
    path.write_text("")
    with pytest.raises(ValueError, match="empty"):
        load_config(path)


def test_non_dict_config_file(tmp_path):
    """Config file with non-mapping content raises ValueError."""
    path = tmp_path / "bad.yaml"
    path.write_text("just a string")
    with pytest.raises(ValueError, match="YAML mapping"):
        load_config(path)
```

- [x] **4.2: Run tests, verify new validation tests fail**

Run: `pytest tests/test_config.py -v`

Expected results:
- `test_load_full_config` — PASSED (Task 3)
- `test_load_minimal_config_defaults` — PASSED (Task 3)
- `test_invalid_analysis_key_format` — **FAILED** (no pattern constraint yet)
- `test_invalid_field_format` — **FAILED** (no Literal constraint yet)
- `test_invalid_api_provider` — **FAILED** (no Literal constraint yet)
- `test_invalid_reasoning_effort` — **FAILED** (no Literal constraint yet)
- `test_invalid_log_level` — **FAILED** (no Literal constraint yet)
- `test_missing_required_field` — PASSED (Pydantic enforces required fields already)
- `test_missing_required_nested_field` — PASSED (Pydantic enforces already)
- `test_error_rate_threshold_out_of_range` — **FAILED** (no ge/le constraint yet)
- `test_unknown_config_key_rejected` — **FAILED** (no extra="forbid" yet)
- `test_empty_config_file` — PASSED (ValueError already implemented)
- `test_non_dict_config_file` — PASSED (ValueError already implemented)

7 new tests should fail. 6 existing/already-handled tests should pass.

- [x] **4.3: Add validation constraints to `custom_analyser/config.py`**

**Update imports** — change:
```python
from typing import Any, Optional
```
to:
```python
from typing import Any, Literal, Optional
```

and change:
```python
from pydantic import BaseModel, Field
```
to:
```python
from pydantic import BaseModel, ConfigDict, Field
```

**Add `extra="forbid"` to every model class.** Add this line immediately after each `class ... (BaseModel):` declaration:
```python
    model_config = ConfigDict(extra="forbid")
```

Apply to: `DatabaseConfig`, `SelectionConfig`, `LLMConfig`, `APIConfig`, `ProcessingConfig`, `LoggingConfig`, `PricingConfig`, `Config`.

**Update `Config.analysis_key`** — change:
```python
    analysis_key: str
```
to:
```python
    analysis_key: str = Field(pattern=r"^[a-z0-9_-]+$")
```

**Update `Config.field_format`** — change:
```python
    field_format: str = "key_value"
```
to:
```python
    field_format: Literal["key_value", "json"] = "key_value"
```

**Update `APIConfig.provider`** — change:
```python
    provider: str
```
to:
```python
    provider: Literal["openrouter", "openai"]
```

**Update `LLMConfig.reasoning_effort`** — change:
```python
    reasoning_effort: Optional[str] = None
```
to:
```python
    reasoning_effort: Optional[Literal["low", "medium", "high"]] = None
```

**Update `LoggingConfig` levels** — change:
```python
    console_level: str = "INFO"
    file_level: str = "DEBUG"
```
to:
```python
    console_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    file_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "DEBUG"
```

**Update `ProcessingConfig.error_rate_threshold`** — change:
```python
    error_rate_threshold: float = 0.5
```
to:
```python
    error_rate_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
```

- [x] **4.4: Run tests, verify all pass**

Run: `pytest tests/test_config.py -v`

Expected: All 13 tests pass.

- [x] **4.5: Commit**

```bash
git add custom_analyser/config.py tests/test_config.py
git commit -m "feat: config validation constraints (analysis_key pattern, enums, ranges, extra=forbid)"
```

  ✓ Done as specified

---

### Task 5: Config Hash (TDD)

**Files:**
- Modify: `tests/test_config.py`
- Modify: `custom_analyser/config.py`

**Reference:**
- Hashed fields: `.context/design.md` Section 3 (Config Hash)
- Hash mechanism: `.context/architecture.md` Section 2.9

- [x] **5.1: Write config hash tests**

Add these test functions at the end of `tests/test_config.py`:
```python
def test_analysis_hash_deterministic(write_config):
    """Same config always produces the same 64-char hex hash."""
    config = load_config(write_config(_minimal_config()))
    hash_value = config.analysis_hash()

    assert config.analysis_hash() == hash_value
    assert len(hash_value) == 64
    assert all(c in "0123456789abcdef" for c in hash_value)


def test_analysis_hash_changes_on_analysis_fields(write_config):
    """Changing any analysis-affecting field produces a different hash."""
    config_a = load_config(write_config(_minimal_config()))

    modified = _minimal_config()
    modified["prompt"] = "Different prompt: {document}"
    config_b = load_config(write_config(modified))

    assert config_a.analysis_hash() != config_b.analysis_hash()


def test_analysis_hash_stable_on_operational_fields(write_config):
    """Changing only operational fields does NOT change the hash."""
    config_a = load_config(write_config(_minimal_config()))

    modified = _minimal_config()
    modified["database"]["connection_env_var"] = "DIFFERENT_MONGO_URI"
    modified["api"]["api_key_env_var"] = "DIFFERENT_KEY"
    modified["api"]["base_url"] = "https://different.url.com"
    modified["api"]["timeout_seconds"] = 300
    modified["processing"] = {
        "max_concurrent": 50,
        "max_retries": 10,
        "requests_per_minute": 200,
    }
    modified["logging"] = {"console_level": "DEBUG", "file_level": "WARNING"}
    modified["pricing"] = {"input_per_million": 5.0, "output_per_million": 20.0}
    config_b = load_config(write_config(modified))

    assert config_a.analysis_hash() == config_b.analysis_hash()
```

- [x] **5.2: Run tests, verify hash tests fail**

Run: `pytest tests/test_config.py::test_analysis_hash_deterministic -v`

Expected: FAIL — `AttributeError: 'Config' object has no attribute 'analysis_hash'`

- [x] **5.3: Implement `analysis_hash()` on the Config model**

**Add imports** at the top of `custom_analyser/config.py` (with existing stdlib imports):
```python
import hashlib
import json
```

**Add method** to the `Config` class (after the field definitions, before `load_config`):
```python
    def analysis_hash(self) -> str:
        """Compute SHA-256 hash of analysis-affecting config fields.

        Only fields that could change LLM output are included. Operational
        fields (connection details, processing settings, logging, pricing)
        are excluded so tweaking them doesn't trigger version bumps.

        See design.md Section 3 (Config Hash) for the field list.
        """
        hashed = {
            "analysis_key": self.analysis_key,
            "prompt": self.prompt,
            "fields": self.fields,
            "field_format": self.field_format,
            "output_schema": self.output_schema,
            "llm": {
                "model_id": self.llm.model_id,
                "temperature": self.llm.temperature,
                "max_tokens": self.llm.max_tokens,
                "reasoning_effort": self.llm.reasoning_effort,
            },
            "selection": {
                "query": self.selection.query,
                "limit": self.selection.limit,
                "random_sample": self.selection.random_sample,
            },
            "database": {
                "name": self.database.name,
                "collection": self.database.collection,
            },
            "api": {
                "provider": self.api.provider,
            },
        }
        canonical = json.dumps(hashed, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()
```

- [x] **5.4: Run tests, verify all pass**

Run: `pytest tests/test_config.py -v`

Expected: All 16 tests pass (13 from Tasks 3-4 + 3 new hash tests).

- [x] **5.5: Commit**

```bash
git add custom_analyser/config.py tests/test_config.py
git commit -m "feat: config hash for version detection (SHA-256 of analysis-affecting fields)"
```

  ✓ Done as specified

---

### Task 6: Example Config

**Files:**
- Create: `example_config.yaml`
- Modify: `tests/test_config.py`

- [x] **6.1: Write test for example config validation**

Add this import at the top of `tests/test_config.py` (below existing imports):
```python
from pathlib import Path
```

Add this constant near the top of the file (below imports, above `_minimal_config`):
```python
PROJECT_ROOT = Path(__file__).resolve().parent.parent
```

Add this test function at the end of `tests/test_config.py`:
```python
def test_example_config_validates():
    """example_config.yaml at project root loads without errors."""
    config = load_config(PROJECT_ROOT / "example_config.yaml")
    assert config.analysis_key
    assert config.prompt
    assert len(config.fields) > 0
```

- [x] **6.2: Run test, verify it fails**

Run: `pytest tests/test_config.py::test_example_config_validates -v`

Expected: FAIL — `FileNotFoundError` (file doesn't exist yet)

- [x] **6.3: Create `example_config.yaml`**

```yaml
# Custom Analyser - Example Configuration
# =========================================
# Copy this file, rename it, and modify for your analysis.
# Run: python -m custom_analyser --config your_config.yaml

# Unique name for this analysis (lowercase, numbers, hyphens, underscores only)
analysis_key: my_analysis

# MongoDB connection
database:
  connection_env_var: MONGO_URI      # Environment variable with connection string
  name: my_database
  collection: my_collection

# Document selection (all optional)
selection:
  query: {}                          # MongoDB query filter ({} = all documents)
  limit: 0                           # Max documents to process (0 = no limit)
  random_sample: false               # Randomly sample instead of taking first N

# Fields to extract from each document
# Supports dot notation for nested fields (e.g., "metadata.jurisdiction")
fields:
  - title
  - content

# How extracted fields are formatted in the prompt
# "key_value" (default): title: Some Title\ncontent: ...
# "json": {"title": "Some Title", "content": "..."}
field_format: key_value

# Prompt template
# {document} is replaced with the formatted extracted fields
# {schema} is replaced with the output schema (if defined)
prompt: |
  Analyse the following document and classify it.

  {document}

  Respond with JSON containing "doc_type" and "confidence".

# Expected output structure (optional - enables response validation)
# Uncomment and modify to validate LLM responses against a schema.
# output_schema:
#   doc_type:
#     type: string
#     enum: [regulation, statute, guidance, other]
#   confidence:
#     type: number
#   reasoning:
#     type: string

# LLM settings
llm:
  model_id: openai/gpt-4o-mini       # Model identifier
  temperature: 0                      # 0 = deterministic (ignored with reasoning_effort)
  # max_tokens: null                  # null = model default
  # reasoning_effort: medium          # For reasoning models: low, medium, high

# API provider
api:
  provider: openrouter                # "openrouter" or "openai"
  api_key_env_var: OPENROUTER_API_KEY # Environment variable with API key
  # base_url: null                    # Override provider default URL
  timeout_seconds: 120                # Request timeout (LLM calls can take 30-120s)

# Processing settings
processing:
  max_concurrent: 20                  # Concurrent workers
  max_retries: 3                      # Retries per document on failure
  backoff_seconds: [1, 3, 8]          # Backoff between retries
  requests_per_minute: 0              # RPM rate limit (0 = no limit)
  consecutive_failure_limit: 10       # Fatal after N consecutive same-type errors
  error_rate_window: 30               # Sliding window size for error rate detection
  error_rate_threshold: 0.5           # Fatal if error type exceeds 50% of window

# Logging
logging:
  console_level: INFO                 # Console: DEBUG, INFO, WARNING, ERROR
  file_level: DEBUG                   # File: DEBUG, INFO, WARNING, ERROR

# Cost estimation (per million tokens, in USD)
# Set to 0 to skip cost display (tokens still tracked)
pricing:
  input_per_million: 0
  output_per_million: 0

# Custom aggregations (optional - run after all documents are processed)
# aggregations:
#   - name: type_by_jurisdiction
#     type: cross_tab
#     row_field: doc_type
#     column_field: jurisdiction
#
#   - name: all_cross_references
#     type: flatten_count
#     field: cross_references
#
#   - name: confidence_by_type
#     type: group_stats
#     group_by: doc_type
#     stat_field: confidence
```

- [x] **6.4: Run test, verify it passes**

Run: `pytest tests/test_config.py::test_example_config_validates -v`

Expected: PASSED

- [x] **6.5: Run full test suite**

Run: `pytest tests/test_config.py -v`

Expected: All 17 tests pass.

- [x] **6.6: Commit**

```bash
git add example_config.yaml tests/test_config.py
git commit -m "feat: example config with all fields documented"
```

  ✓ Done as specified

---

### Task 7: Post-Review Hardening (TDD)

**Context:** Code review identified test coverage gaps and one missing validation. Items are ranked by importance — hash coverage and empty fields are the critical ones; the rest are bundled in since we're already editing.

**Files:**
- Modify: `tests/test_config.py`
- Modify: `custom_analyser/config.py`

- [x] **7.1: Write parametrized test for hash field coverage**

This is the most important fix. The existing hash test only changes `prompt` — if a future refactor drops any other field from the hash dict, no test catches it. This parametrized test changes each hashed field individually and verifies the hash changes.

Add to `tests/test_config.py`:
```python
@pytest.mark.parametrize(
    "field_path,override_value",
    [
        # Top-level hashed fields
        ("analysis_key", "different_key"),
        ("prompt", "Different prompt: {document}"),
        ("fields", ["title", "content", "extra_field"]),
        ("field_format", "json"),
        ("output_schema", {"doc_type": {"type": "string"}}),
        # Nested hashed fields
        ("llm.model_id", "anthropic/claude-sonnet-4"),
        ("llm.temperature", 0.7),
        ("llm.max_tokens", 500),
        ("llm.reasoning_effort", "high"),
        ("selection.query", {"status": "active"}),
        ("selection.limit", 50),
        ("selection.random_sample", True),
        ("database.name", "different_db"),
        ("database.collection", "different_collection"),
        ("api.provider", "openai"),
    ],
)
def test_analysis_hash_covers_each_hashed_field(write_config, field_path, override_value):
    """Changing any single hashed field must produce a different hash."""
    config_a = load_config(write_config(_minimal_config()))

    modified = _minimal_config()
    # Navigate dotted path to set the override value
    parts = field_path.split(".")
    target = modified
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = override_value

    config_b = load_config(write_config(modified))

    assert config_a.analysis_hash() != config_b.analysis_hash(), (
        f"Hash did not change when '{field_path}' was modified"
    )
```

Note: Each parametrize value must differ from what `_minimal_config()` provides. The test works by comparing the hash of the original minimal config against a config with one field changed. If the hash doesn't change, the field isn't included in the hash — which is a bug.

- [x] **7.2: Run parametrized test, verify it passes**

Run: `pytest tests/test_config.py::test_analysis_hash_covers_each_hashed_field -v`

Expected: All 15 parametrized cases PASS. These should pass immediately — the hash implementation already includes all these fields. This test is a regression guard, not driving new code.

If any case FAILS, that means the hash dict is missing a field — fix `analysis_hash()` in `config.py`.

- [x] **7.3: Write test for empty fields list rejection**

Add to `tests/test_config.py`:
```python
def test_empty_fields_list_rejected(write_config):
    """fields must contain at least one entry."""
    config_dict = _minimal_config()
    config_dict["fields"] = []
    with pytest.raises(ValidationError, match="fields"):
        load_config(write_config(config_dict))
```

- [x] **7.4: Run test, verify it fails**

Run: `pytest tests/test_config.py::test_empty_fields_list_rejected -v`

Expected: FAIL — `[]` currently passes validation (Pydantic only checks "present", not "non-empty").

- [x] **7.5: Add `min_length=1` to the `fields` field in `custom_analyser/config.py`**

Change:
```python
    fields: list[str] = Field(min_length=1)
```

Wait — `fields` currently has no `Field()` wrapper. Change:
```python
    fields: list[str]
```
to:
```python
    fields: list[str] = Field(min_length=1)
```

- [x] **7.6: Run test, verify it passes**

Run: `pytest tests/test_config.py::test_empty_fields_list_rejected -v`

Expected: PASS

- [x] **7.7: Write test for nested unknown-key rejection**

Add to `tests/test_config.py`:
```python
def test_unknown_nested_config_key_rejected(write_config):
    """Unknown keys in nested config sections are also rejected."""
    config_dict = _minimal_config()
    config_dict["database"]["connecton_env_var"] = "TYPO"  # typo of connection_env_var
    with pytest.raises(ValidationError):
        load_config(write_config(config_dict))
```

- [x] **7.8: Run test, verify it passes**

Run: `pytest tests/test_config.py::test_unknown_nested_config_key_rejected -v`

Expected: PASS — `extra="forbid"` is already on `DatabaseConfig` from Task 4. This test confirms it works at the nested level.

- [x] **7.9: Write boundary tests for error_rate_threshold**

Add to `tests/test_config.py`:
```python
def test_error_rate_threshold_boundary_values(write_config):
    """error_rate_threshold accepts exactly 0.0 and 1.0 (ge/le not gt/lt)."""
    for boundary in [0.0, 1.0]:
        config_dict = _minimal_config()
        config_dict["processing"] = {"error_rate_threshold": boundary}
        config = load_config(write_config(config_dict))
        assert config.processing.error_rate_threshold == boundary
```

- [x] **7.10: Run test, verify it passes**

Run: `pytest tests/test_config.py::test_error_rate_threshold_boundary_values -v`

Expected: PASS — `Field(ge=0.0, le=1.0)` already accepts boundaries. This confirms ge/le (not gt/lt).

- [x] **7.11: Run full test suite**

Run: `pytest tests/test_config.py -v`

Expected: All tests pass (17 original + 15 parametrized hash + 4 new = 36 total).

- [x] **7.12: Commit**

```bash
git add custom_analyser/config.py tests/test_config.py
git commit -m "test: post-review hardening — hash field coverage, empty fields guard, nested extra=forbid, threshold boundaries"
```

  ⚠️ Deviation — 7.2: three `selection.*` parametrized cases initially failed with `KeyError` because `_minimal_config()` doesn't include a `selection` key (uses Pydantic defaults). Fixed by changing the dot-path traversal from `target[part]` to `target.setdefault(part, {})` to create intermediate dicts when absent. No impact on test correctness — the override values are still set correctly. 35 total tests (not 36 as plan estimated — plan double-counted the parametrized test function itself).
