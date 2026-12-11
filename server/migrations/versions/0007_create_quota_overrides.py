"""Create ``quota_overrides``.

Per-person quota limits set by an administrator. One row per e-mail (stored lower-case). A NULL limit means
"use the default of the environment" for that window. Limits are in weighted tokens.

Revision ID: 0007
Revises: 0006
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."quota_overrides" (
            email text PRIMARY KEY CHECK (email = lower(email)),
            limit_5h numeric CHECK (limit_5h IS NULL OR limit_5h >= 0),
            limit_week numeric CHECK (limit_week IS NULL OR limit_week >= 0),
            limit_month numeric CHECK (limit_month IS NULL OR limit_month >= 0),
            updated_by text NOT NULL DEFAULT '',
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."quota_overrides"')
