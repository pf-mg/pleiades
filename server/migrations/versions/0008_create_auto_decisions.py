"""Create ``auto_decisions``.

One row per choice of the Auto model: the tier asked for, the model chosen and whether the choice was
downgraded to a lower tier. It holds no request content.

Revision ID: 0008
Revises: 0007
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."auto_decisions" (
            id bigserial PRIMARY KEY,
            at timestamptz NOT NULL DEFAULT now(),
            email text NOT NULL,
            tier integer NOT NULL CHECK (tier BETWEEN 1 AND 4),
            model text NOT NULL,
            downgraded boolean NOT NULL DEFAULT false
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS auto_decisions_at_idx ON "pleiades"."auto_decisions" (at)')


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."auto_decisions"')
