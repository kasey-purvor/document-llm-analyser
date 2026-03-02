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
