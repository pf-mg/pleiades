"""Worker model scope, schedules and rotating tokens (spec distributed-inference-workers, design: Data Models, 0019;
Requirement 7.7).

* ``worker_model_scope`` holds the owner's allow-list per worker and model (``authorized`` or ``not_authorized``).
  Data copy: the models currently advertised in ``worker_models`` by workers with ``sharing = 'shared'`` are inserted
  as ``authorized``, so the behavior does not change on upgrade. ``private`` workers get no row. The copy is
  idempotent (``ON CONFLICT DO NOTHING``);
* ``worker_schedules`` is a new table;
* ``workers`` gets ``next_token_hash`` (unique), ``token_expires_at`` and ``next_token_expires_at``;
* ``workers_pause_duration_chk`` (migration 0014) is relaxed from the list 1800, 3600, 7200, 14400, 28800 to any
  value from 1800 to 28800 seconds. The 8-hour cap in ``workers_pause_consistent`` is unchanged.

The downgrade restores the list. A pause whose duration is not in the list cannot exist under the old CHECK, so the
downgrade clears the four pause columns of those rows (the worker resumes). The copied scope rows are dropped with
the table.

Revision ID: 0019
Revises: 0018
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_model_scope" (
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            model text NOT NULL,
            "authorization" text NOT NULL DEFAULT 'not_authorized'
                CHECK ("authorization" IN ('authorized', 'not_authorized')),
            max_concurrency integer CHECK (max_concurrency > 0),
            PRIMARY KEY (worker_id, model)
        )
        """
    )
    op.execute(
        """
        INSERT INTO "pleiades"."worker_model_scope" (worker_id, model, "authorization")
        SELECT DISTINCT wm.worker_id, wm.model, 'authorized'
        FROM "pleiades"."worker_models" wm
        JOIN "pleiades"."workers" w ON w.id = wm.worker_id
        WHERE w.sharing = 'shared'
        ON CONFLICT (worker_id, model) DO NOTHING
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_schedules" (
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            weekday smallint NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            start_minute smallint NOT NULL,
            end_minute smallint NOT NULL,
            PRIMARY KEY (worker_id, weekday, start_minute)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            ADD COLUMN IF NOT EXISTS next_token_hash text UNIQUE,
            ADD COLUMN IF NOT EXISTS token_expires_at timestamptz,
            ADD COLUMN IF NOT EXISTS next_token_expires_at timestamptz
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            DROP CONSTRAINT IF EXISTS workers_pause_duration_chk,
            ADD CONSTRAINT workers_pause_duration_chk CHECK (
                pause_duration_seconds BETWEEN 1800 AND 28800)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE "pleiades"."workers"
        SET pause_started_at = NULL, pause_duration_seconds = NULL, paused_until = NULL, paused_by = NULL
        WHERE pause_duration_seconds IS NOT NULL
          AND pause_duration_seconds NOT IN (1800, 3600, 7200, 14400, 28800)
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            DROP CONSTRAINT IF EXISTS workers_pause_duration_chk,
            ADD CONSTRAINT workers_pause_duration_chk CHECK (
                pause_duration_seconds IN (1800, 3600, 7200, 14400, 28800))
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            DROP COLUMN IF EXISTS next_token_expires_at,
            DROP COLUMN IF EXISTS token_expires_at,
            DROP COLUMN IF EXISTS next_token_hash
        """
    )
    op.execute('DROP TABLE IF EXISTS "pleiades"."worker_schedules"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."worker_model_scope"')
