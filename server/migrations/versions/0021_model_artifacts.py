"""Approved Hugging Face GGUF artifacts (spec distributed-inference-workers, task 15.7).

Schema change only. ``model_artifacts`` keeps, for each model reference, the revision (commit id), file, SHA-256 and size
the Gateway resolved from the Hugging Face API when the model was approved or pushed. The Gateway sends these figures to
the Worker with the push and the allocation. A figure reported by a Worker is never stored here.

Revision ID: 0021
Revises: 0020
"""
from typing import Sequence, Union
from alembic import op
revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."model_artifacts" (
            model        text PRIMARY KEY,
            owner        text NOT NULL,
            repo         text NOT NULL,
            revision     text NOT NULL,
            file         text NOT NULL,
            sha256       text NOT NULL,
            size_bytes   bigint NOT NULL,
            approved_by  text NOT NULL DEFAULT '',
            resolved_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."model_artifacts"')
