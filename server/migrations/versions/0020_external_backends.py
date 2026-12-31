"""External inference backends (spec distributed-inference-workers, design: Data Models, 0020).

* ``external_backends`` names a backend; ``backend_instances`` holds one endpoint each (``kind`` chat, ocr or speech,
  ``base_url``, encrypted API key, concurrency limit and probe state); ``backend_models`` holds the models reported by
  the instance ``/models`` endpoint;
* ``usage`` gets ``backend_instance_id`` and ``audio_seconds``.

The downgrade drops the two usage columns and the three tables. The usage values in those columns are lost; the other
usage data is kept. ``gen_random_uuid()`` is built into PostgreSQL 13 and later.

Revision ID: 0020
Revises: 0019
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."external_backends" (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL UNIQUE,
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."backend_instances" (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            backend_id uuid NOT NULL REFERENCES "pleiades"."external_backends" (id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('chat', 'ocr', 'speech')),
            base_url text NOT NULL,
            api_key_enc bytea,
            concurrency_limit integer NOT NULL CHECK (concurrency_limit > 0),
            state text NOT NULL DEFAULT 'available' CHECK (state IN ('available', 'unavailable')),
            last_probe_at timestamptz,
            last_error text
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."backend_models" (
            instance_id uuid NOT NULL REFERENCES "pleiades"."backend_instances" (id) ON DELETE CASCADE,
            model text NOT NULL,
            max_model_len integer,
            seen_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (instance_id, model)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE "pleiades"."usage"
            ADD COLUMN IF NOT EXISTS backend_instance_id uuid,
            ADD COLUMN IF NOT EXISTS audio_seconds numeric
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE "pleiades"."usage"
            DROP COLUMN IF EXISTS audio_seconds,
            DROP COLUMN IF EXISTS backend_instance_id
        """
    )
    op.execute('DROP TABLE IF EXISTS "pleiades"."backend_models"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."backend_instances"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."external_backends"')
