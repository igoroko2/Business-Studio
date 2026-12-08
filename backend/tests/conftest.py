from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine, make_url


def _test_postgres_url() -> URL:
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL is not configured for PostgreSQL integration tests.")
    url = make_url(raw_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL.")
    if url.host not in {"localhost", "127.0.0.1", "postgres"}:
        pytest.fail("PostgreSQL tests only run against a local test service.")
    if not (url.database or "").endswith("_test"):
        pytest.fail("PostgreSQL tests require a database whose name ends with _test.")
    return url


def _reset_public_schema(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
        connection.exec_driver_sql("CREATE SCHEMA public")


@pytest.fixture
def postgres_url() -> URL:
    return _test_postgres_url()


@pytest.fixture
def postgres_engine(postgres_url: URL) -> Iterator[Engine]:
    engine = create_engine(postgres_url, future=True, pool_pre_ping=True)
    _reset_public_schema(engine)
    try:
        yield engine
    finally:
        try:
            _reset_public_schema(engine)
        finally:
            engine.dispose()
