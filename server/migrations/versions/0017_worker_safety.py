"""Worker safety state and events (spec distributed-inference-workers, design: Data Models, 0017).

Schema changes only, no data rewrite. ``worker_safety_events`` records the safety events of a worker (kind, model,
details). ``workers`` gets ``safety_state`` (``ok`` on every existing row) and ``safety_updated_at``.

Revision ID: 0017
Revises: 0016
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_safety_events" (
            id bigserial PRIMARY KEY,
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            kind text NOT NULL,
            model text,
            detail jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS worker_safety_events_worker_idx ON "pleiades"."worker_safety_events" '
        "(worker_id, created_at DESC)"
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            ADD COLUMN IF NOT EXISTS safety_state text NOT NULL DEFAULT 'ok',
            ADD COLUMN IF NOT EXISTS safety_updated_at timestamptz
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            DROP COLUMN IF EXISTS safety_updated_at,
            DROP COLUMN IF EXISTS safety_state
        """
    )
    op.execute('DROP TABLE IF EXISTS "pleiades"."worker_safety_events"')
