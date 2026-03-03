"""Post-processing aggregation — field discovery, value counts, numeric stats."""

from typing import Any


def aggregate(
    results: list[dict],
    run_number: int,
    total_count: int,
    error_count: int,
    custom_aggregations: list[dict] | None = None,
) -> dict:
    """Aggregate successful result dicts into an AggregationSummary.

    Args:
        results: List of result dicts (the 'result' field from each successful document).
        run_number: Which run produced these results.
        total_count: Total documents in this run (success + error).
        error_count: Number of errored documents.
        custom_aggregations: User-defined aggregation configs. None if not configured.

    Returns:
        AggregationSummary dict per data.md Section 4.8.
    """
    success_count = len(results)

    field_discovery: dict[str, dict[str, Any]] = {}
    value_counts: dict[str, dict[str, int]] = {}
    numeric_stats: dict[str, dict[str, float]] = {}

    if results:
        # Single pass: collect per-field data
        field_values: dict[str, list] = {}
        for result in results:
            for key, value in result.items():
                field_values.setdefault(key, []).append(value)

        for field, values in field_values.items():
            count = len(values)
            percentage = round(count / success_count * 100.0, 1) if success_count > 0 else 0.0
            field_discovery[field] = {"count": count, "percentage": percentage}

            # Numeric stats
            numeric_values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if numeric_values and len(numeric_values) == count:
                numeric_stats[field] = {
                    "min": min(numeric_values),
                    "max": max(numeric_values),
                    "mean": round(sum(numeric_values) / len(numeric_values), 2),
                }

            # Value counts (<=20 unique values)
            unique = set()
            counts: dict[str, int] = {}
            skip = False
            for v in values:
                str_v = str(v) if not isinstance(v, str) else v
                unique.add(str_v)
                if len(unique) > 20:
                    skip = True
                    break
                counts[str_v] = counts.get(str_v, 0) + 1
            if not skip:
                value_counts[field] = counts

    custom = None

    return {
        "run_number": run_number,
        "document_count": total_count,
        "success_count": success_count,
        "error_count": error_count,
        "field_discovery": field_discovery,
        "value_counts": value_counts,
        "numeric_stats": numeric_stats,
        "custom": custom,
    }
