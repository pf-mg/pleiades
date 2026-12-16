"""Add the Fit_Status columns to ``worker_models`` and create ``model_requests``.

``worker_models.fit_status`` starts as ``unknown_vram``, so a row that has not been checked yet is not
claimable until the gateway computes its Fit_Status. ``model_requests`` holds the models
an Owner asked for that are outside the Catalog, with the requesting Owner, the worker and the provisional
Required_VRAM.

Revision ID: 0010
Revises: 0009
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FIT_COLUMNS = (
    "fit_status",
    "fit_reason",
    "required_vram_gb",
    "usable_vram_gb",
    "gpu_residency",
    "fit_checked_at",
)


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_models"
            ADD COLUMN IF NOT EXISTS fit_status text NOT NULL DEFAULT 'unknown_vram',
            ADD COLUMN IF NOT EXISTS fit_reason text,
            ADD COLUMN IF NOT EXISTS required_vram_gb double precision,
            ADD COLUMN IF NOT EXISTS usable_vram_gb double precision,
            ADD COLUMN IF NOT EXISTS gpu_residency double precision,
            ADD COLUMN IF NOT EXISTS fit_checked_at timestamptz
        """
    )
    op.execute('ALTER TABLE "pleiades"."worker_models" DROP CONSTRAINT IF EXISTS worker_models_fit_status_check')
    op.execute(
        'ALTER TABLE "pleiades"."worker_models" ADD CONSTRAINT worker_models_fit_status_check '
        "CHECK (fit_status IN ('fits', 'too_large', 'unknown_vram', 'offloaded'))"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."model_requests" (
            model text NOT NULL REFERENCES "pleiades"."models" (model) ON DELETE CASCADE,
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            owner_email text NOT NULL,
            provisional_vram_gb double precision,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (model, worker_id)
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS model_requests_owner_idx ON "pleiades"."model_requests" (lower(owner_email))'
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."model_requests"')
    op.execute('ALTER TABLE "pleiades"."worker_models" DROP CONSTRAINT IF EXISTS worker_models_fit_status_check')
    drops = ", ".join(f"DROP COLUMN IF EXISTS {c}" for c in _FIT_COLUMNS)
    op.execute(f'ALTER TABLE "pleiades"."worker_models" {drops}')
