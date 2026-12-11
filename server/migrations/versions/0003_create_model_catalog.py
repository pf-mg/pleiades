"""Create the model catalog tables.

Tables: ``models`` (the model policy), ``model_profiles`` (the model sheet),
``worker_models`` (models announced by each worker), ``worker_allocations`` and
``model_benchmarks``.

``worker_id`` is plain ``text`` without a foreign key: the ``workers`` table is created
by the worker registration migration, which comes later.

Revision ID: 0003
Revises: 0002
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."models" (
            model text PRIMARY KEY,
            alias text,
            state text NOT NULL DEFAULT 'pending_approval'
                CHECK (state IN ('available', 'pending_approval', 'unavailable', 'blocked', 'local_only')),
            reason text,
            max_input_tokens integer CHECK (max_input_tokens IS NULL OR max_input_tokens > 0),
            max_output_tokens integer CHECK (max_output_tokens IS NULL OR max_output_tokens > 0),
            timeout_seconds integer CHECK (timeout_seconds IS NULL OR timeout_seconds > 0),
            updated_by text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."model_profiles" (
            model text PRIMARY KEY,
            family text,
            size_b numeric CHECK (size_b IS NULL OR size_b >= 0),
            quantization text,
            context_window integer CHECK (context_window IS NULL OR context_window > 0),
            vram_gb jsonb NOT NULL DEFAULT '{}'::jsonb,
            capabilities jsonb NOT NULL DEFAULT '{}'::jsonb,
            tier smallint NOT NULL DEFAULT 1 CHECK (tier BETWEEN 1 AND 4),
            multiplier numeric NOT NULL DEFAULT 1 CHECK (multiplier >= 0),
            vllm_args jsonb NOT NULL DEFAULT '{}'::jsonb,
            provisional boolean NOT NULL DEFAULT false,
            updated_by text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_models" (
            worker_id text NOT NULL,
            model text NOT NULL,
            runtime text NOT NULL,
            loaded boolean NOT NULL DEFAULT false,
            max_concurrency integer NOT NULL DEFAULT 1 CHECK (max_concurrency > 0),
            PRIMARY KEY (worker_id, model, runtime)
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS worker_models_model_idx ON "pleiades"."worker_models" (model)')
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."worker_allocations" (
            worker_id text NOT NULL,
            model text NOT NULL,
            requested_by text NOT NULL,
            state text NOT NULL DEFAULT 'active' CHECK (state IN ('pending_owner', 'active')),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (worker_id, model)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."model_benchmarks" (
            id bigserial PRIMARY KEY,
            worker_id text NOT NULL,
            model text NOT NULL,
            runtime text NOT NULL,
            concurrency integer NOT NULL CHECK (concurrency > 0),
            tokens_per_second numeric,
            ttft_p50_ms numeric,
            ttft_p95_ms numeric,
            peak_vram_gb numeric,
            fits boolean NOT NULL DEFAULT true,
            at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS model_benchmarks_model_idx ON "pleiades"."model_benchmarks" (model, worker_id)'
    )


def downgrade() -> None:
    for table in ("model_benchmarks", "worker_allocations", "worker_models", "model_profiles", "models"):
        op.execute(f'DROP TABLE IF EXISTS "pleiades"."{table}"')
