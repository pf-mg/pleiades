"""Create ``audit_log``.

The Registro_Auditoria: one row per administrative action, with who, when, the action, the target, the origin
and the result. It never holds request content or secrets. The table accepts only inserts: a trigger makes the
database refuse ``UPDATE``, ``DELETE`` and ``TRUNCATE`` for every role (Requirement 17.2).

Revision ID: 0009
Revises: 0008
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "pleiades"."audit_log" (
            id bigserial PRIMARY KEY,
            at timestamptz NOT NULL DEFAULT now(),
            actor text NOT NULL,
            action text NOT NULL,
            target text NOT NULL DEFAULT '',
            origin_ip text NOT NULL DEFAULT '',
            result text NOT NULL DEFAULT 'success',
            details jsonb NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS audit_log_at_idx ON "pleiades"."audit_log" (at)')
    op.execute('CREATE INDEX IF NOT EXISTS audit_log_actor_idx ON "pleiades"."audit_log" (actor, at)')
    op.execute('CREATE INDEX IF NOT EXISTS audit_log_action_idx ON "pleiades"."audit_log" (action, at)')
    op.execute(
        """
        CREATE OR REPLACE FUNCTION "pleiades"."audit_log_append_only"() RETURNS trigger
        LANGUAGE plpgsql AS $fn$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only (% refused)', TG_OP
                USING ERRCODE = 'restrict_violation';
        END
        $fn$
        """
    )
    op.execute('DROP TRIGGER IF EXISTS audit_log_no_change ON "pleiades"."audit_log"')
    op.execute(
        """
        CREATE TRIGGER audit_log_no_change
        BEFORE UPDATE OR DELETE ON "pleiades"."audit_log"
        FOR EACH ROW EXECUTE FUNCTION "pleiades"."audit_log_append_only"()
        """
    )
    op.execute('DROP TRIGGER IF EXISTS audit_log_no_truncate ON "pleiades"."audit_log"')
    op.execute(
        """
        CREATE TRIGGER audit_log_no_truncate
        BEFORE TRUNCATE ON "pleiades"."audit_log"
        FOR EACH STATEMENT EXECUTE FUNCTION "pleiades"."audit_log_append_only"()
        """
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "pleiades"."audit_log"')
    op.execute('DROP FUNCTION IF EXISTS "pleiades"."audit_log_append_only"()')
