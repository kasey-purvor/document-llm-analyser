"""Tests for config loading and validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from custom_analyser.config import load_config

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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


def test_example_config_validates():
    """example_config.yaml at project root loads without errors."""
    config = load_config(PROJECT_ROOT / "example_config.yaml")
    assert config.analysis_key
    assert config.prompt
    assert len(config.fields) > 0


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
    # Navigate dotted path to set the override value (create intermediate dicts if absent)
    parts = field_path.split(".")
    target = modified
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = override_value

    # random_sample requires limit > 0 to pass validation
    if field_path == "selection.random_sample":
        modified["selection"]["limit"] = 50

    config_b = load_config(write_config(modified))

    assert config_a.analysis_hash() != config_b.analysis_hash(), (
        f"Hash did not change when '{field_path}' was modified"
    )


def test_empty_fields_list_rejected(write_config):
    """fields must contain at least one entry."""
    config_dict = _minimal_config()
    config_dict["fields"] = []
    with pytest.raises(ValidationError, match="fields"):
        load_config(write_config(config_dict))


def test_unknown_nested_config_key_rejected(write_config):
    """Unknown keys in nested config sections are also rejected."""
    config_dict = _minimal_config()
    config_dict["database"]["connecton_env_var"] = "TYPO"  # typo of connection_env_var
    with pytest.raises(ValidationError):
        load_config(write_config(config_dict))


def test_error_rate_threshold_boundary_values(write_config):
    """error_rate_threshold accepts exactly 0.0 and 1.0 (ge/le not gt/lt)."""
    for boundary in [0.0, 1.0]:
        config_dict = _minimal_config()
        config_dict["processing"] = {"error_rate_threshold": boundary}
        config = load_config(write_config(config_dict))
        assert config.processing.error_rate_threshold == boundary


def test_random_sample_without_limit_rejected(write_config):
    """random_sample=True with limit=0 is a config validation error."""
    config_dict = _minimal_config()
    config_dict["selection"] = {"random_sample": True, "limit": 0}
    with pytest.raises(ValidationError, match="random_sample"):
        load_config(write_config(config_dict))


def test_random_sample_with_limit_accepted(write_config):
    """random_sample=True with limit>0 is valid."""
    config_dict = _minimal_config()
    config_dict["selection"] = {"random_sample": True, "limit": 50}
    config = load_config(write_config(config_dict))
    assert config.selection.random_sample is True
    assert config.selection.limit == 50
