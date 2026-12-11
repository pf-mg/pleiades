"""Create ``jobs`` and ``job_checkpoints``.

``jobs`` is the queue (state, priority, lease, retry schedule). ``worker_id`` has no foreign
key on purpose: a job keeps the id of the worker that ran it after the worker is revoked.
``payload`` holds the prompt and is purged after the TTL, so it is nullable.

Revision ID: 0005
Revises: 0004
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."jobs" (
            id text PRIMARY KEY,
            email text NOT NULL,
            model text NOT NULL,
            state text NOT NULL DEFAULT 'queued'
                CHECK (state IN ('queued', 'leased', 'running', 'preempted', 'done', 'failed',
                                 'max_retries_exceeded', 'cancelled')),
            priority integer NOT NULL DEFAULT 0,
            attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
            not_before timestamptz NOT NULL DEFAULT now(),
            worker_id text,
            lease_expires_at timestamptz,
            payload jsonb,
            stream boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            started_at timestamptz,
            finished_at timestamptz,
            error_code text,
            usage jsonb
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS jobs_queue_idx ON "pleiades"."jobs" (model, priority, created_at) '
        "WHERE state = 'queued'"
    )
    op.execute('CREATE INDEX IF NOT EXISTS jobs_worker_idx ON "pleiades"."jobs" (worker_id) WHERE worker_id IS NOT NULL')
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."job_checkpoints" (
            job_id text NOT NULL REFERENCES "pleiades"."jobs" (id) ON DELETE CASCADE,
            seq integer NOT NULL CHECK (seq >= 0),
            text text NOT NULL DEFAULT '',
            reasoning text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (job_id, seq)
        )
        """
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."job_checkpoints"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."jobs"')
