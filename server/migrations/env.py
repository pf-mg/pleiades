"""Alembic environment for the ``pleiades`` schema.

The version table lives in the ``pleiades`` schema too, so the migrations never
touch the ``public`` schema that the gateway (Prisma) manages.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool, text

PLEIADES_SCHEMA = "pleiades"

config = context.config
target_metadata = None


def _configure(**kwargs) -> None:
    context.configure(
        target_metadata=target_metadata,
        version_table_schema=PLEIADES_SCHEMA,
        include_schemas=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    """Emit SQL without a database connection (``alembic upgrade head --sql``)."""
    _configure(
        url=config.get_main_option("sqlalchemy.url") or "postgresql+psycopg://",
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        raise RuntimeError("sqlalchemy.url is not configured")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        # The version table needs its schema before the first revision runs.
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{PLEIADES_SCHEMA}"'))
        connection.commit()
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
