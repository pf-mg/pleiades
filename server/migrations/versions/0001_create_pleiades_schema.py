"""Create the ``pleiades`` schema.

Revision ID: 0001
Revises:
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE SCHEMA IF NOT EXISTS "pleiades"')


def downgrade() -> None:
    # No CASCADE: the downgrade fails instead of dropping tables that still exist.
    op.execute('DROP SCHEMA IF EXISTS "pleiades"')
