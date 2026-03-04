"""End-to-end tests — real OpenAI API + real MongoDB.

Run with: pytest -m e2e -o "addopts="
Requires: OPENAI_API_KEY env var, local MongoDB on port 27017.
"""

import json
import os

import pytest
import yaml
from bson import ObjectId

from custom_analyser.cli import main

# Module-level markers: apply to all tests in this file.
# - e2e: enables explicit selection with `pytest -m e2e`
# - skipif: skips when OPENAI_API_KEY is not available
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.environ.get("OPENAI_API_KEY"),
        reason="OPENAI_API_KEY not set",
    ),
]


# ---------------------------------------------------------------------------
# Shared test data and helpers
# ---------------------------------------------------------------------------

def _test_docs():
    """Return fresh test documents (avoids _id mutation between tests)."""
    return [
        {
            "title": "Environmental Protection Act 1990",
            "category": "legislation",
            "content": "An act to define waste management and pollution control duties.",
        },
        {
            "title": "REST API Design Guidelines v2",
            "category": "technical",
            "content": "Best practices for versioning, pagination, and error responses.",
        },
        {
            "title": "Q1 Planning Meeting Notes",
            "category": "general",
            "content": "Discussed product roadmap priorities and hiring timeline.",
        },
    ]


def _base_config(db_name, collection_name, analysis_key):
    """Build a minimal E2E config dict.

    Uses TEST_MONGO_URI env var for MongoDB and OPENAI_API_KEY for the API.
    Processing tuned for fast, cheap test runs.
    """
    return {
        "analysis_key": analysis_key,
        "database": {
            "connection_env_var": "TEST_MONGO_URI",
            "name": db_name,
            "collection": collection_name,
        },
        "fields": ["title", "category", "content"],
        "field_format": "key_value",
        "prompt": (
            "Classify the following document.\n\n"
            "{document}\n\n"
            "Respond with JSON matching this schema:\n{schema}"
        ),
        "output_schema": {
            "doc_type": {
                "type": "string",
                "enum": ["legal", "technical", "general"],
            },
            "confidence": {"type": "number"},
        },
        "llm": {"model_id": "gpt-4o-mini"},
        "api": {
            "provider": "openai",
            "api_key_env_var": "OPENAI_API_KEY",
        },
        "processing": {
            "max_concurrent": 2,
            "max_retries": 1,
        },
    }


def _write_config(config_dict, tmp_path):
    """Write config dict as YAML to tmp_path/config.yaml, return path."""
    config_path = tmp_path / "config.yaml"
    with open(config_path, "w") as f:
        yaml.dump(config_dict, f)
    return config_path
