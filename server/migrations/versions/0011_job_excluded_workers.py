"""Add ``jobs.excluded_workers``.

A job that failed with ``model_offloaded`` keeps the id of the worker that reported it here, so the next
claim of that job goes to another worker.

Revision ID: 0011
Revises: 0010
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        'ALTER TABLE "pleiades"."jobs" ADD COLUMN IF NOT EXISTS excluded_workers text[] NOT NULL DEFAULT \'{}\''
    )


def downgrade() -> None:
    op.execute('ALTER TABLE "pleiades"."jobs" DROP COLUMN IF EXISTS excluded_workers')
