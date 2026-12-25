"""Agent version, timed pause and Model_Operation tables (spec worker-model-push-and-panel, Requirements 1.1, 4.13,
11.11, 15.6, 24.5, 24.16, 24.26, 25.10, 28.2).

Schema changes only, no data rewrite:

* ``workers`` gets ``agent_version``, ``capabilities`` and ``update_state``, and the Pause_State: ``pause_started_at``,
  ``pause_duration_seconds``, ``paused_until`` and ``paused_by``. The database enforces the fixed list of durations
  (30 min, 1, 2, 4 and 8 hours), the 8-hour cap, and that the four pause columns are either all null or all set. The
  columns are added empty, so no pause exists after the migration;
* ``model_operations`` and ``update_attempts`` are new tables;
* ``usage (at)`` is created when migration 0013 did not (``IF NOT EXISTS``). It belongs to 0013, so the downgrade of
  this migration leaves it alone.

Revision ID: 0014
Revises: 0013
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            ADD COLUMN IF NOT EXISTS agent_version text,
            ADD COLUMN IF NOT EXISTS capabilities jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS update_state text NOT NULL DEFAULT 'current',
            ADD COLUMN IF NOT EXISTS pause_started_at timestamptz,
            ADD COLUMN IF NOT EXISTS pause_duration_seconds integer,
            ADD COLUMN IF NOT EXISTS paused_until timestamptz,
            ADD COLUMN IF NOT EXISTS paused_by text
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            ADD CONSTRAINT workers_update_state_chk CHECK (
                update_state IN ('current', 'outdated', 'updating', 'failed', 'rolled_back', 'disabled')),
            ADD CONSTRAINT workers_pause_duration_chk CHECK (
                pause_duration_seconds IN (1800, 3600, 7200, 14400, 28800)),
            ADD CONSTRAINT workers_paused_by_chk CHECK (paused_by IN ('owner', 'admin')),
            ADD CONSTRAINT workers_pause_consistent CHECK (
                (pause_started_at IS NULL AND pause_duration_seconds IS NULL
                    AND paused_until IS NULL AND paused_by IS NULL)
                OR (pause_started_at IS NOT NULL AND pause_duration_seconds IS NOT NULL
                    AND paused_until IS NOT NULL AND paused_by IS NOT NULL
                    AND paused_until <= pause_started_at + make_interval(secs => 28800)))
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS workers_paused_until_idx ON "pleiades"."workers" (paused_until) '
        "WHERE paused_until IS NOT NULL"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."model_operations" (
            id bigserial PRIMARY KEY,
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('push', 'removal')),
            model text NOT NULL,
            requested_by text NOT NULL,
            state text NOT NULL CHECK (
                state IN ('preflight_refused', 'requested', 'downloading', 'completed', 'failed', 'cancelled',
                          'interrupted')),
            result_code text,
            bytes_done bigint,
            bytes_total bigint,
            warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
            override boolean NOT NULL DEFAULT false,
            retries integer NOT NULL DEFAULT 0,
            started_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS model_operations_worker_idx ON "pleiades"."model_operations" '
        "(worker_id, started_at DESC)"
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS model_operations_active_idx ON "pleiades"."model_operations" (worker_id) '
        "WHERE state IN ('requested', 'downloading', 'interrupted')"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."update_attempts" (
            id bigserial PRIMARY KEY,
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            target_version text NOT NULL,
            state text NOT NULL CHECK (state IN ('updating', 'current', 'failed', 'rolled_back')),
            result_code text,
            started_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS update_attempts_worker_idx ON "pleiades"."update_attempts" '
        "(worker_id, started_at DESC)"
    )
    op.execute('CREATE INDEX IF NOT EXISTS usage_at_idx ON "pleiades"."usage" (at)')


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."update_attempts"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."model_operations"')
    op.execute('DROP INDEX IF EXISTS "pleiades"."workers_paused_until_idx"')
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            DROP CONSTRAINT IF EXISTS workers_pause_consistent,
            DROP CONSTRAINT IF EXISTS workers_paused_by_chk,
            DROP CONSTRAINT IF EXISTS workers_pause_duration_chk,
            DROP CONSTRAINT IF EXISTS workers_update_state_chk,
            DROP COLUMN IF EXISTS paused_by,
            DROP COLUMN IF EXISTS paused_until,
            DROP COLUMN IF EXISTS pause_duration_seconds,
            DROP COLUMN IF EXISTS pause_started_at,
            DROP COLUMN IF EXISTS update_state,
            DROP COLUMN IF EXISTS capabilities,
            DROP COLUMN IF EXISTS agent_version
        """
    )
