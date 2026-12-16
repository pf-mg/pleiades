"""Shared fixture for the property tests that need a real PostgreSQL (``PLEIADES_TEST_POSTGRES_URL``)."""

from __future__ import annotations

import os
import uuid

import pytest


@pytest.fixture(scope="module")
def pg_database():
    """A throwaway migrated database. Yields ``(engine, url)`` and drops the database afterwards."""
    base = os.environ.get("PLEIADES_TEST_POSTGRES_URL", "").strip().rstrip("/")
    if not base:
        pytest.skip("PLEIADES_TEST_POSTGRES_URL is not set")
    pytest.importorskip("sqlalchemy")
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from server.database import sqlalchemy_url, upgrade  # noqa: PLC0415

    name = f"pleiades_pbt_{uuid.uuid4().hex[:8]}"
    admin = create_engine(sqlalchemy_url(f"{base}/postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = f"{base}/{name}"
    upgrade(url)
    engine = create_engine(sqlalchemy_url(url))
    try:
        yield engine, url
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
