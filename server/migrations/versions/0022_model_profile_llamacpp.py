"""llama.cpp build and server defaults in the model profile (spec distributed-inference-workers, task 16.3).

Additive schema change. ``llamacpp_build`` names a variant of the Worker pin file (null: the official build) and
``llamacpp_options`` holds the allow-listed server defaults (context cap, reasoning format, sampling). Existing rows keep
the official build and no options.

Revision ID: 0022
Revises: 0021
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('ALTER TABLE "pleiades"."model_profiles" ADD COLUMN IF NOT EXISTS llamacpp_build text')
    op.execute(
        'ALTER TABLE "pleiades"."model_profiles" ADD COLUMN IF NOT EXISTS llamacpp_options jsonb NOT NULL DEFAULT \'{}\'::jsonb'
    )


def downgrade() -> None:
    op.execute('ALTER TABLE "pleiades"."model_profiles" DROP COLUMN IF EXISTS llamacpp_options')
    op.execute('ALTER TABLE "pleiades"."model_profiles" DROP COLUMN IF EXISTS llamacpp_build')
