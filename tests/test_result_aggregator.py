"""Tests for the ResultAggregator component."""

from custom_analyser.result_aggregator import aggregate


class TestAutoAggregation:
    """Field discovery, value counts, and numeric stats."""

    def test_empty_results(self):
        result = aggregate(
            results=[],
            run_number=1,
            total_count=0,
            error_count=0,
        )
        assert result == {
            "run_number": 1,
            "document_count": 0,
            "success_count": 0,
            "error_count": 0,
            "field_discovery": {},
            "value_counts": {},
            "numeric_stats": {},
            "custom": None,
        }

    def test_field_discovery(self):
        results = [
            {"doc_type": "regulation", "confidence": 0.9},
            {"doc_type": "statute", "confidence": 0.8},
            {"doc_type": "guidance"},  # no confidence
        ]
        result = aggregate(results=results, run_number=1, total_count=4, error_count=1)

        assert result["field_discovery"]["doc_type"] == {"count": 3, "percentage": 100.0}
        assert result["field_discovery"]["confidence"] == {"count": 2, "percentage": 66.7}
        assert result["success_count"] == 3
        assert result["document_count"] == 4
        assert result["error_count"] == 1

    def test_value_counts_low_cardinality(self):
        results = [
            {"doc_type": "regulation"},
            {"doc_type": "regulation"},
            {"doc_type": "statute"},
            {"doc_type": "guidance"},
        ]
        result = aggregate(results=results, run_number=1, total_count=4, error_count=0)

        assert result["value_counts"]["doc_type"] == {
            "regulation": 2,
            "statute": 1,
            "guidance": 1,
        }

    def test_value_counts_excluded_for_high_cardinality(self):
        results = [{"reasoning": f"unique_value_{i}"} for i in range(21)]
        result = aggregate(results=results, run_number=1, total_count=21, error_count=0)

        assert "reasoning" in result["field_discovery"]
        assert "reasoning" not in result["value_counts"]

    def test_high_cardinality_stores_unique_count(self):
        """High-cardinality fields store unique_count in field_discovery."""
        results = [{"reasoning": f"unique_value_{i}"} for i in range(50)]
        result = aggregate(results=results, run_number=1, total_count=50, error_count=0)

        fd = result["field_discovery"]["reasoning"]
        assert fd["unique_count"] == 50

    def test_numeric_stats(self):
        results = [
            {"confidence": 0.65},
            {"confidence": 0.87},
            {"confidence": 0.98},
        ]
        result = aggregate(results=results, run_number=1, total_count=3, error_count=0)

        stats = result["numeric_stats"]["confidence"]
        assert stats["min"] == 0.65
        assert stats["max"] == 0.98
        assert stats["mean"] == 0.83  # (0.65 + 0.87 + 0.98) / 3 = 0.8333...

    def test_numeric_stats_only_for_fully_numeric_fields(self):
        """Fields with mixed types (some numeric, some not) should not get numeric stats."""
        results = [
            {"score": 0.9},
            {"score": "high"},  # non-numeric value
        ]
        result = aggregate(results=results, run_number=1, total_count=2, error_count=0)

        assert "score" not in result["numeric_stats"]

    def test_booleans_not_numeric(self):
        """bool is a subclass of int in Python but should not be treated as numeric."""
        results = [
            {"is_valid": True},
            {"is_valid": False},
            {"is_valid": True},
        ]
        result = aggregate(results=results, run_number=1, total_count=3, error_count=0)

        assert "is_valid" not in result["numeric_stats"]


class TestCustomAggregations:
    """User-defined custom aggregation types."""

    def test_cross_tab(self):
        results = [
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "regulation", "jurisdiction": "US"},
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "statute", "jurisdiction": "UK"},
        ]
        aggregations = [
            {"name": "type_by_jurisdiction", "type": "cross_tab", "row_field": "doc_type", "column_field": "jurisdiction"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=4, error_count=0,
            custom_aggregations=aggregations,
        )

        custom = result["custom"]
        assert custom is not None
        cross = custom["type_by_jurisdiction"]
        assert cross == {
            "regulation": {"UK": 2, "US": 1},
            "statute": {"UK": 1},
        }

    def test_flatten_count(self):
        results = [
            {"cross_references": ["Act A", "Act B"]},
            {"cross_references": ["Act B", "Act C"]},
            {"cross_references": ["Act A"]},
        ]
        aggregations = [
            {"name": "all_cross_refs", "type": "flatten_count", "field": "cross_references"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=3, error_count=0,
            custom_aggregations=aggregations,
        )

        custom = result["custom"]
        assert custom["all_cross_refs"] == {"Act A": 2, "Act B": 2, "Act C": 1}

    def test_group_stats(self):
        results = [
            {"doc_type": "regulation", "confidence": 0.9},
            {"doc_type": "regulation", "confidence": 0.8},
            {"doc_type": "statute", "confidence": 0.7},
            {"doc_type": "statute", "confidence": 0.6},
            {"doc_type": "statute", "confidence": 0.5},
        ]
        aggregations = [
            {"name": "conf_by_type", "type": "group_stats", "group_by": "doc_type", "stat_field": "confidence"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=5, error_count=0,
            custom_aggregations=aggregations,
        )

        stats = result["custom"]["conf_by_type"]
        assert stats["regulation"] == {"min": 0.8, "max": 0.9, "mean": 0.85}
        assert stats["statute"] == {"min": 0.5, "max": 0.7, "mean": 0.6}

    def test_cross_tab_skips_docs_with_missing_fields(self):
        results = [
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "statute"},  # no jurisdiction
            {"jurisdiction": "US"},   # no doc_type
        ]
        aggregations = [
            {"name": "crosstab", "type": "cross_tab", "row_field": "doc_type", "column_field": "jurisdiction"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=3, error_count=0,
            custom_aggregations=aggregations,
        )

        # Only the first doc has both fields
        assert result["custom"]["crosstab"] == {"regulation": {"UK": 1}}

    def test_no_custom_aggregations(self):
        result = aggregate(
            results=[{"doc_type": "regulation"}],
            run_number=1,
            total_count=1,
            error_count=0,
            custom_aggregations=None,
        )
        assert result["custom"] is None
