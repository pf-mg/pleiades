"""Catalog normalization (spec distributed-inference-workers, design: Data Models, 0018).

Schema changes only, no data rewrite:

* ``worker_models`` gets ``format``, ``quantization``, ``context_loaded``, ``fit_basis`` and ``state``. ``fit_basis``
  is GPU only: a CHECK accepts nothing but ``gpu`` (no CPU or Vulkan value exists);
* ``workers.runtimes`` lists the runtimes of a worker (empty on existing rows);
* ``worker_inventory`` is a new table (models present on a worker, by runtime);
* ``worker_allocations`` gets ``runtime`` and ``args``.

Revision ID: 0018
Revises: 0017
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_models"
            ADD COLUMN IF NOT EXISTS format text,
            ADD COLUMN IF NOT EXISTS quantization text,
            ADD COLUMN IF NOT EXISTS context_loaded integer,
            ADD COLUMN IF NOT EXISTS fit_basis text NOT NULL DEFAULT 'gpu',
            ADD COLUMN IF NOT EXISTS state text NOT NULL DEFAULT 'serving'
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_models"
            ADD CONSTRAINT worker_models_fit_basis_chk CHECK (fit_basis = 'gpu')
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."workers"
            ADD COLUMN IF NOT EXISTS runtimes jsonb NOT NULL DEFAULT '[]'::jsonb
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_inventory" (
            worker_id text NOT NULL REFERENCES "pleiades"."workers" (id) ON DELETE CASCADE,
            model text NOT NULL,
            runtime text NOT NULL,
            size_bytes bigint,
            format text,
            quantization text,
            seen_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (worker_id, model, runtime)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_allocations"
            ADD COLUMN IF NOT EXISTS runtime text,
            ADD COLUMN IF NOT EXISTS args jsonb NOT NULL DEFAULT '{}'::jsonb
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_allocations"
            DROP COLUMN IF EXISTS args,
            DROP COLUMN IF EXISTS runtime
        """
    )
    op.execute('DROP TABLE IF EXISTS "pleiades"."worker_inventory"')
    op.execute('ALTER TABLE "pleiades"."workers" DROP COLUMN IF EXISTS runtimes')
    op.execute(
        """
        ALTER TABLE "pleiades"."worker_models"
            DROP CONSTRAINT IF EXISTS worker_models_fit_basis_chk,
            DROP COLUMN IF EXISTS state,
            DROP COLUMN IF EXISTS fit_basis,
            DROP COLUMN IF EXISTS context_loaded,
            DROP COLUMN IF EXISTS quantization,
            DROP COLUMN IF EXISTS format
        """
    )
