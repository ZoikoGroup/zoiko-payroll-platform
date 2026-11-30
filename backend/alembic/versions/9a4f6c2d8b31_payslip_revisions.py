"""payslip revisions (cancelled / superseded)

Revision ID: 9a4f6c2d8b31
Revises: 7d2b9e4c1a60
Create Date: 2026-11-30 00:00:00.000000

payslip_revisions: a PUBLISHED payslip withdrawn (cancelled) or replaced by
a later published payslip of the same employee (superseded), with reason and
figure differences. At most one per payslip. Additive only: payslip_items,
runs, YTD and filings are never changed.

RLS (d7f9b1c3e5a6 classify): WORKER ("org" strategy) — it references
payslip_items. PostgreSQL only; literal names; lock_timeout; idempotent both
ways.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9a4f6c2d8b31"
down_revision: Union[str, Sequence[str], None] = "7d2b9e4c1a60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "payslip_revisions"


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
            "payslip_revisions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="CASCADE"), nullable=False),
            sa.Column("action", sa.String(12), nullable=False),
            sa.Column("replacement_payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("revision_no", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("previous_gross", sa.Numeric(14, 2), nullable=True),
            sa.Column("previous_net", sa.Numeric(14, 2), nullable=True),
            sa.Column("revised_gross", sa.Numeric(14, 2), nullable=True),
            sa.Column("revised_net", sa.Numeric(14, 2), nullable=True),
            sa.Column("diff", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("payslip_id", name="uq_payslip_revisions_payslip_id"),
            sa.CheckConstraint("action IN ('cancelled', 'superseded')", name="ck_payslip_revision_action"),
            sa.CheckConstraint("action = 'superseded' OR replacement_payslip_id IS NULL",
                               name="ck_payslip_revision_replacement"),
        )
    _index(TABLE, f"ix_{TABLE}_id", ["id"])
    _index(TABLE, f"ix_{TABLE}_organization_id", ["organization_id"])
    _index(TABLE, f"ix_{TABLE}_replacement_payslip_id", ["replacement_payslip_id"])
    _index(TABLE, "ix_payslip_revisions_org_created", ["organization_id", "created_at"])

    if _postgres():
        bind = op.get_bind()
        rls = _rls_module()
        predicate = rls._worker_predicate("org")
        rls._sql(bind, f'ALTER TABLE "{TABLE}" ENABLE ROW LEVEL SECURITY')
        rls._sql(bind, f'ALTER TABLE "{TABLE}" FORCE ROW LEVEL SECURITY')
        rls._sql(bind, f'DROP POLICY IF EXISTS {rls.POLICY} ON "{TABLE}"')
        rls._sql(bind, f'CREATE POLICY {rls.POLICY} ON "{TABLE}" USING {predicate} WITH CHECK {predicate}')


def downgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    if _has_table(TABLE):
        op.drop_table(TABLE)
