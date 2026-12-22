"""Add identity (``user_id``) and quota reservations. Additive only.

Creates ``identities`` (latest label per ``user_id``) and ``quota_reservations`` (one row per admitted chat
request, from admission until it settles, is released or expires). Adds a nullable ``user_id`` to ``usage``,
``quota_overrides``, ``jobs``, ``auto_decisions`` and ``model_requests``, a nullable ``owner_user_id`` to
``workers`` and ``registration_codes``, and ``usage.partial``. No row is changed and no column is dropped: the
e-mail keyed tables keep working until the one-time migration tool fills ``user_id`` (Requirement 4.2).

Revision ID: 0012
Revises: 0011
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_USER_ID_TABLES = ("usage", "quota_overrides", "jobs", "auto_decisions", "model_requests")
_OWNER_USER_ID_TABLES = ("workers", "registration_codes")


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."identities" (
            user_id uuid PRIMARY KEY,
            email text NOT NULL,
            name text,
            first_seen_at timestamptz NOT NULL DEFAULT now(),
            last_seen_at timestamptz NOT NULL DEFAULT now(),
            key_created_at timestamptz,
            key_expires_at timestamptz,
            key_last_used_at timestamptz
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS identities_email_idx ON "pleiades"."identities" (lower(email))')
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."quota_reservations" (
            id bigserial PRIMARY KEY,
            user_id uuid NOT NULL,
            estimated_weighted_tokens numeric NOT NULL CHECK (estimated_weighted_tokens >= 0),
            state text NOT NULL DEFAULT 'held'
                CHECK (state IN ('held', 'settled', 'partial_settled', 'released', 'expired')),
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            settled_at timestamptz,
            usage_id bigint
        )
        """
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS quota_reservations_held_idx ON "pleiades"."quota_reservations" (user_id) '
        "WHERE state = 'held'"
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS quota_reservations_expiry_idx ON "pleiades"."quota_reservations" (expires_at) '
        "WHERE state = 'held'"
    )
    for table in _USER_ID_TABLES:
        op.execute(f'ALTER TABLE "pleiades"."{table}" ADD COLUMN IF NOT EXISTS user_id uuid')
    for table in _OWNER_USER_ID_TABLES:
        op.execute(f'ALTER TABLE "pleiades"."{table}" ADD COLUMN IF NOT EXISTS owner_user_id uuid')
    op.execute('ALTER TABLE "pleiades"."usage" ADD COLUMN IF NOT EXISTS partial boolean NOT NULL DEFAULT false')


def downgrade() -> None:
    op.execute('ALTER TABLE "pleiades"."usage" DROP COLUMN IF EXISTS partial')
    for table in _OWNER_USER_ID_TABLES:
        op.execute(f'ALTER TABLE "pleiades"."{table}" DROP COLUMN IF EXISTS owner_user_id')
    for table in _USER_ID_TABLES:
        op.execute(f'ALTER TABLE "pleiades"."{table}" DROP COLUMN IF EXISTS user_id')
    op.execute('DROP TABLE IF EXISTS "pleiades"."quota_reservations"')
    op.execute('DROP TABLE IF EXISTS "pleiades"."identities"')
