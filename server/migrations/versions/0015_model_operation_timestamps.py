"""Progress and interruption times of a Model_Operation (spec worker-model-push-and-panel, Requirements 4.5-4.10).

Schema change only, no data rewrite. ``model_operations`` gets two nullable columns:
* ``progress_at``: when the worker last reported progress. The Gateway uses it as a backstop for the 5-minute stall
  rule (the Worker_Agent enforces the same rule on its side);
* ``interrupted_at``: when the push became ``interrupted``. The 30-minute reconnect window counts from it, also across
  a Gateway restart.

Revision ID: 0015
Revises: 0014
"""
from typing import Sequence, Union
from alembic import op
revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."model_operations"
            ADD COLUMN IF NOT EXISTS progress_at timestamptz,
            ADD COLUMN IF NOT EXISTS interrupted_at timestamptz
        """
    )
def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."model_operations"
            DROP COLUMN IF EXISTS interrupted_at,
            DROP COLUMN IF EXISTS progress_at
        """
    )
