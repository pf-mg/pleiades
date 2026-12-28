"""Indexes of ``jobs`` for the Cluster page (spec worker-model-push-and-panel, Requirements 15.3, 15.5).

Schema change only, no data rewrite. The Overview_Data counts and groups jobs by time and by state:

* ``jobs_finished_at_idx``: the error rate of the last 24 hours and the job time chart (``finished_at``);
* ``jobs_created_at_idx``: the "jobs by model" chart (``created_at``);
* ``jobs_active_state_idx``: the running count (``leased`` and ``running`` rows only, so it stays small).

The index ``usage_at_idx`` that the usage charts need already exists (migrations 0013 and 0014).

Revision ID: 0016
Revises: 0015
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        'CREATE INDEX IF NOT EXISTS jobs_finished_at_idx ON "pleiades"."jobs" (finished_at) '
        "WHERE finished_at IS NOT NULL"
    )
    op.execute('CREATE INDEX IF NOT EXISTS jobs_created_at_idx ON "pleiades"."jobs" (created_at)')
    op.execute(
        'CREATE INDEX IF NOT EXISTS jobs_active_state_idx ON "pleiades"."jobs" (state) '
        "WHERE state IN ('leased', 'running')"
    )


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS "pleiades"."jobs_active_state_idx"')
    op.execute('DROP INDEX IF EXISTS "pleiades"."jobs_created_at_idx"')
    op.execute('DROP INDEX IF EXISTS "pleiades"."jobs_finished_at_idx"')
