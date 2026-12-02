"""payslip distributions (delivery attempts)

Revision ID: 3c8e1a5f7b20
Revises: f6a9c4a63f0d
Create Date: 2026-11-27 00:00:00.000000

payslip_distributions: one row per attempt to deliver a payslip by email —
automatic (run marked Paid), manual, bulk or retry. Each attempt carries its
own idempotency key; the delivery outcome stays in the central email log
(communication_events) and is read from there by that key.

RLS (d7f9b1c3e5a6 classify): WORKER ("org" strategy) — it references
payslip_items. PostgreSQL only; literal names; lock_timeout; idempotent both
ways.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "3c8e1a5f7b20"
down_revision: Union[str, Sequence[str], None] = "f6a9c4a63f0d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "payslip_distributions"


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
            "payslip_distributions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="CASCADE"), nullable=False),
            sa.Column("channel", sa.String(20), nullable=False, server_default="email"),
            sa.Column("recipient_email", sa.String(255), nullable=False),
            sa.Column("idempotency_key", sa.String(255), nullable=False),
            sa.Column("trigger", sa.String(10), nullable=False),
            sa.Column("retry_of_id", sa.Integer(),
                      sa.ForeignKey("payslip_distributions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("idempotency_key", name="uq_payslip_distributions_idempotency_key"),
            sa.CheckConstraint("trigger IN ('auto', 'manual', 'bulk', 'retry')", name="ck_payslip_distribution_trigger"),
        )
    _index(TABLE, f"ix_{TABLE}_id", ["id"])
    _index(TABLE, f"ix_{TABLE}_organization_id", ["organization_id"])
    _index(TABLE, f"ix_{TABLE}_payslip_id", ["payslip_id"])
    _index(TABLE, "ix_payslip_distributions_org_created", ["organization_id", "created_at"])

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
