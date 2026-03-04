"""Post-processing aggregation — field discovery, value counts, numeric stats."""

from typing import Any


def _cross_tab(results: list[dict], row_field: str, column_field: str) -> dict:
    """Cross-tabulate two fields into a matrix of counts."""
    matrix: dict[str, dict[str, int]] = {}
    for result in results:
        row = result.get(row_field)
        col = result.get(column_field)
        if row is None or col is None:
            continue
        row_key = str(row)
        col_key = str(col)
        matrix.setdefault(row_key, {})
        matrix[row_key][col_key] = matrix[row_key].get(col_key, 0) + 1
    return matrix


def _flatten_count(results: list[dict], field: str) -> dict:
    """Flatten array values across all results and count occurrences."""
    counts: dict[str, int] = {}
    for result in results:
        values = result.get(field)
        if not isinstance(values, list):
            continue
        for v in values:
            key = str(v)
            counts[key] = counts.get(key, 0) + 1
    return counts


def _group_stats(results: list[dict], group_by: str, stat_field: str) -> dict:
    """Min/max/mean of a numeric field grouped by a categorical field."""
    groups: dict[str, list[float]] = {}
    for result in results:
        group = result.get(group_by)
        value = result.get(stat_field)
        if group is None or not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        key = str(group)
        groups.setdefault(key, []).append(value)

    stats: dict[str, dict[str, float]] = {}
    for key, values in groups.items():
        stats[key] = {
            "min": min(values),
            "max": max(values),
            "mean": round(sum(values) / len(values), 2),
        }
    return stats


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
            else:
                # High cardinality — count all unique values for display
                all_unique = {str(v) if not isinstance(v, str) else v for v in values}
                field_discovery[field]["unique_count"] = len(all_unique)

    custom = None
    if custom_aggregations:
        custom = {}
        for agg in custom_aggregations:
            agg_type = agg["type"]
            name = agg["name"]
            if agg_type == "cross_tab":
                custom[name] = _cross_tab(results, agg["row_field"], agg["column_field"])
            elif agg_type == "flatten_count":
                custom[name] = _flatten_count(results, agg["field"])
            elif agg_type == "group_stats":
                custom[name] = _group_stats(results, agg["group_by"], agg["stat_field"])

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
