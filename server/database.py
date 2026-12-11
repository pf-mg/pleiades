"""Database access helpers for the Pleiades schema.

The gateway (Prisma) owns the ``public`` schema. The Pleiades tables live in the
``pleiades`` schema and are created and changed only by the Alembic migrations in
``server/migrations/`` (Requirement 15.3).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL, make_url

PLEIADES_SCHEMA = "pleiades"
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# Connection options that libpq understands. Everything else in a gateway
# DATABASE_URL (``schema``, ``connection_limit``, ``pgbouncer`` ...) is a Prisma
# option and makes libpq fail with "invalid connection option".
_LIBPQ_OPTIONS = frozenset(
    {
        "sslmode",
        "sslrootcert",
        "sslcert",
        "sslkey",
        "connect_timeout",
        "application_name",
        "options",
    }
)


def sqlalchemy_url(database_url: str) -> URL:
    """Turn the gateway ``DATABASE_URL`` into a SQLAlchemy URL for the psycopg driver."""
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL must be a PostgreSQL URL")
    query = {key: value for key, value in url.query.items() if key in _LIBPQ_OPTIONS}
    return url.set(drivername="postgresql+psycopg", query=query)


def alembic_config(database_url: Optional[str] = None) -> Config:
    """Alembic configuration built in code (no ``alembic.ini`` is needed at runtime)."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    if database_url:
        # ConfigParser treats "%" as interpolation, so it is escaped.
        rendered = sqlalchemy_url(database_url).render_as_string(hide_password=False)
        config.set_main_option("sqlalchemy.url", rendered.replace("%", "%%"))
    return config


def upgrade(database_url: Optional[str] = None, revision: str = "head") -> None:
    """Apply the Pleiades migrations to ``database_url`` (default: ``DATABASE_URL``)."""
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    command.upgrade(alembic_config(url), revision)
