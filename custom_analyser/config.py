"""Configuration loading and validation for the custom analyser."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class DatabaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_env_var: str
    name: str
    collection: str


class SelectionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: dict[str, Any] = Field(default_factory=dict)
    limit: int = 0
    random_sample: bool = False

    @model_validator(mode="after")
    def _validate_random_sample_requires_limit(self):
        if self.random_sample and self.limit == 0:
            raise ValueError(
                "random_sample requires a limit — set limit > 0 to specify "
                "how many documents to sample"
            )
        return self


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    temperature: float = 0.0
    max_tokens: Optional[int] = None
    reasoning_effort: Optional[Literal["low", "medium", "high"]] = None


class APIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["openrouter", "openai"]
    api_key_env_var: str
    base_url: Optional[str] = None
    timeout_seconds: int = 120


class ProcessingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_concurrent: int = 20
    max_retries: int = 3
    backoff_seconds: list[float] = Field(default_factory=lambda: [1.0, 3.0, 8.0])
    requests_per_minute: int = 0
    consecutive_failure_limit: int = 10
    error_rate_window: int = 30
    error_rate_threshold: float = Field(default=0.5, ge=0.0, le=1.0)


class LoggingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    console_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    file_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "DEBUG"


class PricingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_per_million: float = 0.0
    output_per_million: float = 0.0


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_key: str = Field(pattern=r"^[a-z0-9_-]+$")
    database: DatabaseConfig
    selection: SelectionConfig = Field(default_factory=SelectionConfig)
    fields: list[str] = Field(min_length=1)
    field_format: Literal["key_value", "json"] = "key_value"
    prompt: str
    output_schema: Optional[dict[str, Any]] = None
    llm: LLMConfig
    api: APIConfig
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    pricing: PricingConfig = Field(default_factory=PricingConfig)
    aggregations: Optional[list[dict[str, Any]]] = None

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
