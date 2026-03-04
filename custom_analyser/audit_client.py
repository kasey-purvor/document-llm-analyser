"""Manages the _analysis_runs audit log collection."""

from typing import Any

import pymongo


class AuditClient:
    """Manages the _analysis_runs collection for run audit records.

    See data.md Section 5 for the record schema and index definition.
    """

    COLLECTION_NAME = "_analysis_runs"

    def __init__(self, db: pymongo.database.Database):
        self._collection = db[self.COLLECTION_NAME]

    def ensure_index(self) -> None:
        """Create the compound index if it doesn't exist.

        Index: { analysis_key: 1, run_number: -1 }
        """
        self._collection.create_index(
            [("analysis_key", pymongo.ASCENDING), ("run_number", pymongo.DESCENDING)]
        )

    def create_run_record(self, record: dict[str, Any]) -> None:
        """Insert a new run record. Called at run start."""
        self._collection.insert_one(record)

    def update_run_record(
        self, analysis_key: str, run_number: int, updates: dict[str, Any]
    ) -> None:
        """Update an existing run record. Called at completion/interruption."""
        self._collection.update_one(
            {
                "analysis_key": analysis_key,
                "run_number": run_number,
                "status": "running",
            },
            {"$set": updates},
        )

    def get_config_snapshot(
        self, analysis_key: str, run_number: int
    ) -> dict | None:
        """Get the full config_snapshot for a specific run.

        Used for resume mismatch diff display.
        """
        doc = self._collection.find_one(
            {"analysis_key": analysis_key, "run_number": run_number},
            {"config_snapshot": 1, "_id": 0},
        )
        if doc is None:
            return None
        return doc["config_snapshot"]

    def get_run_metadata(
        self, analysis_key: str, run_number: int
    ) -> dict | None:
        """Get run metadata for overwrite confirmation display.

        Returns run_number, status, counts, started_at, completed_at.
        """
        doc = self._collection.find_one(
            {"analysis_key": analysis_key, "run_number": run_number},
            {
                "_id": 0,
                "run_number": 1,
                "status": 1,
                "counts": 1,
                "started_at": 1,
                "completed_at": 1,
            },
        )
        return doc
