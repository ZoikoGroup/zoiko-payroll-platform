"""payslip settings + payslip audit events

Revision ID: c7e2a9d4f1b6
Revises: 9a4f6c2d8b31
Create Date: 2026-11-30 00:00:00.000000

payslip_settings: one row per organisation (link expiry, link in emails,
acknowledgements, requests, open-request limit); NULL = platform default.
payslip_audit_events: append-only administrator actions on payslips.

RLS (d7f9b1c3e5a6 classify): payslip_settings TENANT; payslip_audit_events
WORKER ("org" strategy, references payslip_items). PostgreSQL only; literal
names; lock_timeout; idempotent both ways.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7e2a9d4f1b6"
down_revision: Union[str, Sequence[str], None] = "9a4f6c2d8b31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SETTINGS, AUDIT = "payslip_settings", "payslip_audit_events"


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
    if not _has_table(SETTINGS):
        op.create_table(
            "payslip_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("link_expiry_days", sa.Integer(), nullable=True),
            sa.Column("email_include_link", sa.Boolean(), nullable=True),
            sa.Column("acknowledgement_enabled", sa.Boolean(), nullable=True),
            sa.Column("requests_enabled", sa.Boolean(), nullable=True),
            sa.Column("max_open_requests", sa.Integer(), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("organization_id", name="uq_payslip_settings_organization_id"),
        )
    if not _has_table(AUDIT):
        op.create_table(
            "payslip_audit_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("run_id", sa.Integer(), sa.ForeignKey("payroll_runs.id", ondelete="SET NULL"), nullable=True),
            sa.Column("action", sa.String(30), nullable=False),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    _index(SETTINGS, "ix_payslip_settings_id", ["id"])
    _index(AUDIT, "ix_payslip_audit_events_id", ["id"])
    _index(AUDIT, "ix_payslip_audit_events_organization_id", ["organization_id"])
    _index(AUDIT, "ix_payslip_audit_events_payslip_id", ["payslip_id"])
    _index(AUDIT, "ix_payslip_audit_events_org_created", ["organization_id", "created_at"])

    if _postgres():
        bind = op.get_bind()
        rls = _rls_module()
        for table, predicate in ((SETTINGS, rls._TENANT_PREDICATE), (AUDIT, rls._worker_predicate("org"))):
            rls._sql(bind, f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
            rls._sql(bind, f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
            rls._sql(bind, f'DROP POLICY IF EXISTS {rls.POLICY} ON "{table}"')
            rls._sql(bind, f'CREATE POLICY {rls.POLICY} ON "{table}" USING {predicate} WITH CHECK {predicate}')


def downgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    for table in (AUDIT, SETTINGS):
        if _has_table(table):
            op.drop_table(table)
