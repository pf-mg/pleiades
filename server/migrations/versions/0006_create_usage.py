"""Create ``usage``.

One row per finished chat request: the real tokens, the weight applied and the weighted tokens that the
quota windows add up. ``worker_id`` has no foreign key on purpose, like ``jobs``: the row outlives the worker.

Revision ID: 0006
Revises: 0005
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."usage" (
            id bigserial PRIMARY KEY,
            email text NOT NULL,
            model text NOT NULL,
            requested_model text NOT NULL,
            worker_id text,
            input_tokens integer NOT NULL CHECK (input_tokens >= 0),
            output_tokens integer NOT NULL CHECK (output_tokens >= 0),
            weight numeric NOT NULL CHECK (weight >= 0),
            weighted_tokens numeric NOT NULL CHECK (weighted_tokens >= 0),
            local boolean NOT NULL DEFAULT false,
            at timestamptz NOT NULL DEFAULT now(),
            client text NOT NULL DEFAULT 'other' CHECK (client IN ('rocket-web', 'rocket-desktop', 'other'))
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS usage_email_at_idx ON "pleiades"."usage" (lower(email), at)')
    op.execute('CREATE INDEX IF NOT EXISTS usage_worker_idx ON "pleiades"."usage" (worker_id, at) WHERE local')


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."usage"')
