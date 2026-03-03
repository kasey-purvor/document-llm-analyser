"""MongoDB interactions with the source document collection."""

from dataclasses import dataclass
from typing import Any

import pymongo
from bson import ObjectId


@dataclass
class Document:
    """Extracted document ready for processing. See data.md Section 4.1."""

    doc_id: str
    source_fields: dict[str, Any]


@dataclass
class FieldCoverage:
    """Per-field coverage stats. See data.md Section 4.5.1."""

    field: str
    total_docs: int
    docs_with_field: int
    percentage: float


@dataclass
class ExistingResultsInfo:
    """Detection result for existing analysis results on source documents."""

    latest_run_number: int
    config_hash: str


def _extract_field(document: dict, field_path: str) -> Any:
    """Traverse a document using dot-notation to extract a field value.

    Returns None if any key in the path is missing or if an array is
    encountered mid-path (array-in-path fallback — see design.md Section 3).
    """
    parts = field_path.split(".")
    current = document
    for part in parts[:-1]:
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
        if isinstance(current, list):
            return None
    if not isinstance(current, dict):
        return None
    return current.get(parts[-1])


class DocumentClient:
    """Manages all interactions with the source document collection."""

    def __init__(self, db: pymongo.database.Database, collection_name: str):
        self._collection = db[collection_name]
