"""Compare Runtime analytics on identical synthetic SQLite databases.

Run from the ``backend`` directory with ``python -m scripts.analytics_benchmark``.
The utility deliberately accepts no database URL and creates all data in a
temporary directory that is removed when the process exits.
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import tempfile
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

from core.blueprint import (
    Blueprint,
    BlueprintMeta,
    Entity,
    EntityField,
    FieldType,
    Role,
    Scope,
)
from runtime.permissions import RuntimePrincipal
from runtime.records import AnalyticsFilter, RecordStore
from runtime.schema import apply_schema, build_metadata

DEFAULT_RECORDS = 20_000
MAX_RECORDS = 100_000
DEFAULT_ITERATIONS = 5
MAX_ITERATIONS = 20
SYNTHETIC_START = date(2025, 1, 1)
CUTOFF = date(2025, 12, 1)
STATUSES = ("open", "won", "lost", "pending")


def _blueprint(*, indexed: bool) -> Blueprint:
    return Blueprint(
        meta=BlueprintMeta(name="Synthetic analytics benchmark"),
        entities=[
            Entity(
                name="sales",
                label="Sprzedaż",
                fields=[
                    EntityField(
                        name="posted_on",
                        label="Data sprzedaży",
                        type=FieldType.DATE,
                        indexed=indexed,
                    ),
                    EntityField(
                        name="status",
                        label="Status",
                        type=FieldType.ENUM,
                        options=list(STATUSES),
                    ),
                    EntityField(
                        name="amount",
                        label="Kwota",
                        type=FieldType.INTEGER,
                    ),
                ],
            )
        ],
        roles=[Role(name="admin", label="Administrator", admin=True)],
    )


def _seed(engine: Engine, blueprint: Blueprint, record_count: int) -> None:
    table = build_metadata(blueprint).tables["sales"]
    timestamp = datetime.combine(SYNTHETIC_START, time.min, tzinfo=UTC)
    with engine.begin() as connection:
        for offset in range(0, record_count, 5_000):
            batch = []
            for record_id in range(offset, min(offset + 5_000, record_count)):
                batch.append(
                    {
                        "posted_on": SYNTHETIC_START
                        + timedelta(days=(record_id * 37) % 365),
                        "status": STATUSES[record_id % len(STATUSES)],
                        "amount": 100 + (record_id * 7919) % 49_901,
                        "created_at": timestamp,
                        "updated_at": timestamp,
                        "created_by": "synthetic-benchmark-user",
                    }
                )
            connection.execute(table.insert(), batch)
        connection.exec_driver_sql("ANALYZE")


def _capture_analytics_select(engine: Engine, store: RecordStore) -> tuple[str, Any]:
    captured: list[tuple[str, Any]] = []

    def capture(
        _connection: Any,
        _cursor: Any,
        statement: str,
        parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        normalized = statement.lstrip().upper()
        if normalized.startswith("SELECT") and "FROM SALES" in normalized:
            captured.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        store.aggregate(
            "sales",
            RuntimePrincipal(role="admin", user_id="synthetic-benchmark-admin"),
            Scope.ALL,
            aggregate="sum",
            value_field="amount",
            group_by="status",
            filters=[
                AnalyticsFilter(
                    field="posted_on",
                    operator="gte",
                    value=CUTOFF.isoformat(),
                )
            ],
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    if not captured:
        raise RuntimeError("Runtime analytics SELECT was not captured for EXPLAIN.")
    return captured[0]


def _query_plan(engine: Engine, query: tuple[str, Any]) -> list[str]:
    statement, parameters = query
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            f"EXPLAIN QUERY PLAN {statement}", parameters
        ).all()
    return [str(row[-1]) for row in rows]


def _run_query(store: RecordStore) -> dict[str, Any]:
    return store.aggregate(
        "sales",
        RuntimePrincipal(role="admin", user_id="synthetic-benchmark-admin"),
        Scope.ALL,
        aggregate="sum",
        value_field="amount",
        group_by="status",
        filters=[
            AnalyticsFilter(field="posted_on", operator="gte", value=CUTOFF.isoformat())
        ],
    )


def _measure_pair(
    baseline_store: RecordStore,
    indexed_store: RecordStore,
    iterations: int,
) -> tuple[dict[str, Any], dict[str, Any], list[float], list[float]]:
    # Warm up both stores before timing so the first connection is not favored.
    baseline_result = _run_query(baseline_store)
    indexed_result = _run_query(indexed_store)
    durations = {"without_index": [], "with_index": []}
    stores = {
        "without_index": (baseline_store, baseline_result),
        "with_index": (indexed_store, indexed_result),
    }

    for iteration in range(iterations):
        order = ("without_index", "with_index")
        if iteration % 2:
            order = tuple(reversed(order))
        for label in order:
            store, expected = stores[label]
            started = perf_counter()
            current = _run_query(store)
            durations[label].append((perf_counter() - started) * 1_000)
            if current != expected:
                raise RuntimeError("Synthetic data changed during analytics benchmark.")
    return (
        baseline_result,
        indexed_result,
        durations["without_index"],
        durations["with_index"],
    )


def run_benchmark(
    *, record_count: int = DEFAULT_RECORDS, iterations: int = DEFAULT_ITERATIONS
) -> dict[str, Any]:
    """Return timings, query plans, and result equality for a bounded local run."""
    if type(record_count) is not int or not 100 <= record_count <= MAX_RECORDS:
        raise ValueError(f"record_count must be between 100 and {MAX_RECORDS}.")
    if type(iterations) is not int or not 1 <= iterations <= MAX_ITERATIONS:
        raise ValueError(f"iterations must be between 1 and {MAX_ITERATIONS}.")

    baseline_blueprint = _blueprint(indexed=False)
    indexed_blueprint = _blueprint(indexed=True)
    with tempfile.TemporaryDirectory(prefix="business-studio-analytics-") as temp_dir:
        baseline_path = Path(temp_dir) / "baseline.sqlite3"
        indexed_path = Path(temp_dir) / "indexed.sqlite3"
        baseline_engine = create_engine(f"sqlite:///{baseline_path}")
        indexed_engine: Engine | None = None
        try:
            apply_schema(baseline_engine, baseline_blueprint)
            _seed(baseline_engine, baseline_blueprint, record_count)
            baseline_engine.dispose()

            # Start the indexed database from the exact same synthetic file.
            shutil.copy2(baseline_path, indexed_path)
            indexed_engine = create_engine(f"sqlite:///{indexed_path}")
            apply_schema(indexed_engine, indexed_blueprint)
            with indexed_engine.begin() as connection:
                connection.exec_driver_sql("ANALYZE")

            baseline_store = RecordStore(baseline_blueprint, baseline_engine)
            indexed_store = RecordStore(indexed_blueprint, indexed_engine)
            baseline_query = _capture_analytics_select(baseline_engine, baseline_store)
            indexed_query = _capture_analytics_select(indexed_engine, indexed_store)
            baseline_result, indexed_result, baseline_times, indexed_times = _measure_pair(
                baseline_store, indexed_store, iterations
            )

            return {
                "engine": "SQLite",
                "records": record_count,
                "iterations": iterations,
                "filter": {"field": "posted_on", "operator": "gte", "value": CUTOFF.isoformat()},
                "results_identical": baseline_result == indexed_result,
                "groups": baseline_result["groups"],
                "median_ms": {
                    "without_index": round(statistics.median(baseline_times), 3),
                    "with_index": round(statistics.median(indexed_times), 3),
                },
                "query_plan": {
                    "without_index": _query_plan(baseline_engine, baseline_query),
                    "with_index": _query_plan(indexed_engine, indexed_query),
                },
                "note": "Synthetic local data only; timings depend on hardware and SQLite version.",
            }
        finally:
            if indexed_engine is not None:
                indexed_engine.dispose()
            baseline_engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=DEFAULT_RECORDS)
    parser.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS)
    args = parser.parse_args()
    result = run_benchmark(record_count=args.records, iterations=args.iterations)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
