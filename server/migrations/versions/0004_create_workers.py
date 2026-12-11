"""Create ``workers`` and ``registration_codes``, and link the catalog tables to ``workers``.

``workers.id`` is ``text`` (a UUID string) so it matches ``worker_models.worker_id`` and
``worker_allocations.worker_id`` from revision 0003, which now get foreign keys with
``ON DELETE CASCADE``. Rows of those two tables that point to no worker cannot be valid and
are removed before the keys are added.

``token_hash`` holds the SHA-256 of the Worker_Token. It is cleared when the token is revoked.

Revision ID: 0004
Revises: 0003
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."workers" (
            id text PRIMARY KEY,
            name text NOT NULL,
            token_hash text UNIQUE,
            state text NOT NULL DEFAULT 'offline'
                CHECK (state IN ('online', 'offline', 'paused', 'revoked')),
            last_heartbeat_at timestamptz,
            hardware jsonb NOT NULL DEFAULT '{}'::jsonb,
            security jsonb NOT NULL DEFAULT '{}'::jsonb,
            mode text NOT NULL DEFAULT 'strict' CHECK (mode IN ('strict', 'warn_only')),
            owner_email text,
            sharing text NOT NULL DEFAULT 'shared' CHECK (sharing IN ('private', 'shared')),
            os text,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS workers_owner_idx ON "pleiades"."workers" (lower(owner_email))')
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."registration_codes" (
            code_hash text PRIMARY KEY,
            created_by text NOT NULL,
            owner_email text,
            expires_at timestamptz NOT NULL,
            used_at timestamptz,
            worker_id text REFERENCES "pleiades"."workers" (id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    for table in ("worker_models", "worker_allocations"):
        op.execute(
            f'DELETE FROM "pleiades"."{table}" t '
            'WHERE NOT EXISTS (SELECT 1 FROM "pleiades"."workers" w WHERE w.id = t.worker_id)'
        )
        op.execute(f'ALTER TABLE "pleiades"."{table}" DROP CONSTRAINT IF EXISTS {table}_worker_id_fkey')
        op.execute(
            f'ALTER TABLE "pleiades"."{table}" ADD CONSTRAINT {table}_worker_id_fkey '
            'FOREIGN KEY (worker_id) REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE'
        )


def downgrade() -> None:
    for table in ("worker_allocations", "worker_models"):
        op.execute(f'ALTER TABLE "pleiades"."{table}" DROP CONSTRAINT IF EXISTS {table}_worker_id_fkey')
    op.execute('DROP TABLE IF EXISTS "pleiades"."registration_codes"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."workers"')
