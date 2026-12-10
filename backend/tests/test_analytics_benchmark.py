import pytest

from scripts.analytics_benchmark import run_benchmark


def test_synthetic_analytics_benchmark_compares_equal_results_and_index_plan():
    result = run_benchmark(record_count=2_000, iterations=2)

    assert result["engine"] == "SQLite"
    assert result["records"] == 2_000
    assert result["iterations"] == 2
    assert result["results_identical"] is True
    assert result["groups"]
    assert result["median_ms"]["without_index"] >= 0
    assert result["median_ms"]["with_index"] >= 0
    assert not any("INDEX" in step.upper() for step in result["query_plan"]["without_index"])
    assert any(
        "INDEX" in step.upper() and "POSTED_ON" in step.upper()
        for step in result["query_plan"]["with_index"]
    )


@pytest.mark.parametrize(
    "options",
    [
        {"record_count": 99, "iterations": 1},
        {"record_count": 100_001, "iterations": 1},
        {"record_count": 100, "iterations": 0},
        {"record_count": 100, "iterations": 21},
        {"record_count": True, "iterations": 1},
    ],
)
def test_synthetic_analytics_benchmark_enforces_safe_local_limits(options):
    with pytest.raises(ValueError):
        run_benchmark(**options)
