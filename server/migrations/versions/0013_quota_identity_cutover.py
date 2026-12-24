"""Cutover of the identity migration: ``user_id`` is the key, the e-mail keys are gone (Requirement 4.9, 4.10).

Run it after ``scripts/migrate-identities.py``. It refuses to start, and changes nothing, when a row still has no
User_Id, and the error names the count per table. Otherwise it:

* creates ``usage_unresolved``, ``jobs_unresolved`` and ``auto_decisions_unresolved`` when the Migration_Tool did not
  (the same ``CREATE TABLE IF NOT EXISTS ... (LIKE ...)``, so the order of the two does not matter);
* sets ``user_id`` NOT NULL, with a CHECK that it is a canonical UUID, on ``usage``, ``quota_overrides``, ``jobs``,
  ``auto_decisions`` and ``model_requests``; ``owner_user_id`` of ``workers`` and ``registration_codes`` stays
  nullable (a shared worker has no owner) and carries the same CHECK when set;
* makes ``user_id`` the primary key of ``quota_overrides`` and drops its ``email`` column;
* creates ``usage (user_id, at)`` and ``usage (at)``;
* drops every index on ``lower(email)`` and the columns ``owner_email`` of ``workers``, ``registration_codes`` and
  ``model_requests`` and ``email`` of ``auto_decisions``. ``usage.email`` and ``jobs.email`` stay as label columns
  that no query filters on (``jobs.email`` now defaults to the empty string, the queue only writes ``user_id``).

It removes data and has no downgrade: the way back is the database backup taken before the Cutover (Requirement 19.8).

Revision ID: 0013
Revises: 0012
"""
from typing import Sequence, Union

from alembic import context, op
from sqlalchemy import text

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UNRESOLVED_TABLES = ("usage", "jobs", "auto_decisions")
_USER_ID_TABLES = ("usage", "quota_overrides", "jobs", "auto_decisions", "model_requests")
_OWNER_USER_ID_TABLES = ("workers", "registration_codes")
_CANONICAL = "'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"

# Rows that still lack a User_Id, per table. A worker or code without an owner e-mail has no owner and needs none.
_MISSING = {
    "usage": "user_id IS NULL",
    "quota_overrides": "user_id IS NULL",
    "jobs": "user_id IS NULL",
    "auto_decisions": "user_id IS NULL",
    "model_requests": "user_id IS NULL",
    "workers": "owner_user_id IS NULL AND owner_email IS NOT NULL AND btrim(owner_email) <> ''",
    "registration_codes": "owner_user_id IS NULL AND owner_email IS NOT NULL AND btrim(owner_email) <> ''",
}


def _refuse_rows_without_user_id() -> None:
    bind = op.get_bind()
    counts = {
        table: bind.execute(text(f'SELECT count(*) FROM "pleiades"."{table}" WHERE {where}')).scalar_one()
        for table, where in _MISSING.items()
    }
    missing = {table: n for table, n in counts.items() if n}
    if missing:
        detail = ", ".join(f"{table} {n}" for table, n in missing.items())
        raise RuntimeError(
            f"migration 0013 refused: {sum(missing.values())} rows still have no User_Id ({detail}). "
            "Run scripts/migrate-identities.py with the Identity_Map, then apply 0013 again."
        )


def upgrade() -> None:
    if not context.is_offline_mode():
        _refuse_rows_without_user_id()
    for table in _UNRESOLVED_TABLES:
        op.execute(f'CREATE TABLE IF NOT EXISTS "pleiades"."{table}_unresolved" (LIKE "pleiades"."{table}")')
    for table in _USER_ID_TABLES:
        op.execute(f'ALTER TABLE "pleiades"."{table}" ALTER COLUMN user_id SET NOT NULL')
        op.execute(
            f'ALTER TABLE "pleiades"."{table}" ADD CONSTRAINT {table}_user_id_canonical_chk '
            f"CHECK (user_id::text ~ {_CANONICAL})"
        )
    for table in _OWNER_USER_ID_TABLES:
        op.execute(
            f'ALTER TABLE "pleiades"."{table}" ADD CONSTRAINT {table}_owner_user_id_canonical_chk '
            f"CHECK (owner_user_id IS NULL OR owner_user_id::text ~ {_CANONICAL})"
        )
    op.execute('ALTER TABLE "pleiades"."quota_overrides" DROP CONSTRAINT quota_overrides_pkey')
    op.execute('ALTER TABLE "pleiades"."quota_overrides" DROP COLUMN email')
    op.execute('ALTER TABLE "pleiades"."quota_overrides" ADD PRIMARY KEY (user_id)')
    op.execute('DROP INDEX IF EXISTS "pleiades"."usage_email_at_idx"')
    op.execute('CREATE INDEX IF NOT EXISTS usage_user_at_idx ON "pleiades"."usage" (user_id, at)')
    op.execute('CREATE INDEX IF NOT EXISTS usage_at_idx ON "pleiades"."usage" (at)')
    op.execute('DROP INDEX IF EXISTS "pleiades"."workers_owner_idx"')
    op.execute('DROP INDEX IF EXISTS "pleiades"."model_requests_owner_idx"')
    op.execute('DROP INDEX IF EXISTS "pleiades"."identities_email_idx"')
    for table in ("workers", "registration_codes", "model_requests"):
        op.execute(f'ALTER TABLE "pleiades"."{table}" DROP COLUMN owner_email')
    op.execute('ALTER TABLE "pleiades"."auto_decisions" DROP COLUMN email')
    op.execute("ALTER TABLE \"pleiades\".\"jobs\" ALTER COLUMN email SET DEFAULT ''")
    op.execute('CREATE INDEX IF NOT EXISTS auto_decisions_user_idx ON "pleiades"."auto_decisions" (user_id, at)')


def downgrade() -> None:
    raise RuntimeError("migration 0013 removes data and has no downgrade: restore the database backup of the Cutover")
