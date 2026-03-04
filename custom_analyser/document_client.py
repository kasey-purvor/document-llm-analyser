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

    def count_documents(self, query: dict) -> int:
        """Count documents matching the selection query."""
        return self._collection.count_documents(query)

    def check_field_coverage(
        self, fields: list[str], query: dict
    ) -> list[FieldCoverage]:
        """Check field existence across all matched documents via aggregation.

        Single pipeline: $match → $group with per-field conditional counts.
        Dot-notation fields work natively in MongoDB's $type operator.
        """
        group_stage: dict[str, Any] = {"_id": None, "_total": {"$sum": 1}}
        for i, field in enumerate(fields):
            group_stage[f"_f{i}"] = {
                "$sum": {
                    "$cond": [{"$ne": [{"$type": f"${field}"}, "missing"]}, 1, 0]
                }
            }

        pipeline: list[dict] = [{"$match": query}, {"$group": group_stage}]
        results = list(self._collection.aggregate(pipeline))

        if not results:
            return [FieldCoverage(field=f, total_docs=0, docs_with_field=0, percentage=0.0) for f in fields]

        row = results[0]
        total = row["_total"]
        coverage = []
        for i, field in enumerate(fields):
            count = row[f"_f{i}"]
            pct = (count / total * 100.0) if total > 0 else 0.0
            coverage.append(FieldCoverage(
                field=field, total_docs=total, docs_with_field=count, percentage=pct
            ))
        return coverage

    def sample_documents(
        self, query: dict, fields: list[str], limit: int = 100
    ) -> list[dict]:
        """Fetch up to `limit` documents with projection limited to configured fields.

        Returns raw MongoDB documents (dicts). Used for pre-flight inspection:
        array-in-path detection and cost estimation token counting.
        """
        projection = {field: 1 for field in fields}
        cursor = self._collection.find(query, projection).limit(limit)
        return list(cursor)

    def detect_existing_results(
        self, analysis_key: str, query: dict
    ) -> ExistingResultsInfo | None:
        """Find the highest run number and its config_hash for an analysis key.

        Uses $objectToArray aggregation on source documents. Returns None if no
        documents have results for this analysis key.
        """
        pipeline = [
            {"$match": {**query, f"_analysis.{analysis_key}": {"$exists": True}}},
            {"$project": {"runs": {"$objectToArray": f"$_analysis.{analysis_key}"}}},
            {"$unwind": "$runs"},
            {
                "$addFields": {
                    "run_num": {
                        "$toInt": {
                            "$arrayElemAt": [{"$split": ["$runs.k", "_"]}, 1]
                        }
                    }
                }
            },
            {"$sort": {"run_num": -1}},
            {"$limit": 1},
            {
                "$project": {
                    "_id": 0,
                    "latest_run_number": "$run_num",
                    "config_hash": "$runs.v.config_hash",
                }
            },
        ]
        results = list(self._collection.aggregate(pipeline))
        if not results:
            return None
        row = results[0]
        return ExistingResultsInfo(
            latest_run_number=row["latest_run_number"],
            config_hash=row["config_hash"],
        )

    def get_resume_statuses(
        self, analysis_key: str, run_key: str, query: dict
    ) -> dict[str, str | None]:
        """Get per-document processing status for a specific run.

        Returns {doc_id: status} where status is "success", "error", or None
        (unprocessed). Used for resume partitioning in pre-flight.
        """
        field_path = f"_analysis.{analysis_key}.{run_key}.status"
        projection = {field_path: 1}
        result = {}
        for doc in self._collection.find(query, projection):
            doc_id = str(doc["_id"])
            status = (
                doc.get("_analysis", {})
                .get(analysis_key, {})
                .get(run_key, {})
                .get("status")
            )
            result[doc_id] = status
        return result

    def fetch_documents(
        self,
        query: dict,
        fields: list[str],
        limit: int = 0,
        random_sample: bool = False,
        skip_doc_ids: list[str] | None = None,
    ) -> list[Document]:
        """Fetch documents and extract configured fields.

        Normal mode: find() with optional limit. Random mode: aggregate with
        $sample. skip_doc_ids excludes already-successful documents on resume.
        """
        effective_query = dict(query)
        if skip_doc_ids:
            nin_clause = {"_id": {"$nin": [ObjectId(doc_id) for doc_id in skip_doc_ids]}}
            if "_id" in effective_query:
                effective_query = {"$and": [effective_query, nin_clause]}
            else:
                effective_query.update(nin_clause)

        projection = {field: 1 for field in fields}

        if random_sample:
            pipeline: list[dict] = [
                {"$match": effective_query},
                {"$sample": {"size": limit}},
                {"$project": {**projection, "_id": 1}},
            ]
            cursor = self._collection.aggregate(pipeline)
        else:
            cursor = self._collection.find(effective_query, projection)
            if limit > 0:
                cursor = cursor.limit(limit)

        documents = []
        for doc in cursor:
            source_fields = {field: _extract_field(doc, field) for field in fields}
            documents.append(
                Document(doc_id=str(doc["_id"]), source_fields=source_fields)
            )
        return documents

    def write_result(
        self,
        doc_id: str,
        analysis_key: str,
        run_key: str,
        result: dict,
        runs_to_unset: list[str] | None = None,
    ) -> None:
        """Write a per-document result to the source document.

        Single atomic update_one with $set for the new result and optional
        $unset for old runs (version cap enforcement). The orchestrator
        calculates which runs to unset.
        """
        update: dict[str, Any] = {
            "$set": {f"_analysis.{analysis_key}.{run_key}": result}
        }
        if runs_to_unset:
            update["$unset"] = {
                f"_analysis.{analysis_key}.{run}": "" for run in runs_to_unset
            }
        self._collection.update_one({"_id": ObjectId(doc_id)}, update)
