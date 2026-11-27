"""payroll run status events (approval history)

Revision ID: f6a9c4a63f0d
Revises: 9ffb5ff78e85
Create Date: 2026-11-27 00:00:00.000000

payroll_run_status_events: one row per payroll-run status change — every
forward step (action "advance") and the new Review -> Draft return (action
"return", with its mandatory reason). The Payslips module's Review &
Approval shows it as the approval history. Append-only; no seed rows.

RLS (d7f9b1c3e5a6 classify): TENANT (organization_id). PostgreSQL only;
literal names; lock_timeout; idempotent both ways.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6a9c4a63f0d"
down_revision: Union[str, Sequence[str], None] = "9ffb5ff78e85"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "payroll_run_status_events"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _has_table(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_index(table, name):
    return _has_table(table) and name in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _index(table, name, cols):
    if not _has_index(table, name):
        op.create_index(name, table, cols)


def _rls_module():
    path = Path(__file__).with_name("d7f9b1c3e5a6_postgres_row_level_security.py")
    spec = importlib.util.spec_from_file_location("zp_rls_d7f9", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    if not _has_table(TABLE):
        op.create_table(
            "payroll_run_status_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payroll_run_id", sa.Integer(),
                      sa.ForeignKey("payroll_runs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("from_status", sa.String(20), nullable=False),
            sa.Column("to_status", sa.String(20), nullable=False),
            sa.Column("action", sa.String(10), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("action IN ('advance', 'return')", name="ck_payroll_run_status_event_action"),
        )
    _index(TABLE, f"ix_{TABLE}_id", ["id"])
    _index(TABLE, f"ix_{TABLE}_organization_id", ["organization_id"])
    _index(TABLE, f"ix_{TABLE}_payroll_run_id", ["payroll_run_id"])
    _index(TABLE, "ix_payroll_run_status_events_run_created", ["payroll_run_id", "created_at"])

    if _postgres():
        bind = op.get_bind()
        rls = _rls_module()
        predicate = rls._TENANT_PREDICATE
        rls._sql(bind, f'ALTER TABLE "{TABLE}" ENABLE ROW LEVEL SECURITY')
        rls._sql(bind, f'ALTER TABLE "{TABLE}" FORCE ROW LEVEL SECURITY')
        rls._sql(bind, f'DROP POLICY IF EXISTS {rls.POLICY} ON "{TABLE}"')
        rls._sql(bind, f'CREATE POLICY {rls.POLICY} ON "{TABLE}" USING {predicate} WITH CHECK {predicate}')


def downgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    if _has_table(TABLE):
        op.drop_table(TABLE)
