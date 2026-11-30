"""payslip employee access: links, access events, requests

Revision ID: 7d2b9e4c1a60
Revises: 3c8e1a5f7b20
Create Date: 2026-11-30 00:00:00.000000

Employees have no logins. payslip_access_links: time-limited personal links
(only a SHA-256 of the token is stored) to view / download / acknowledge
their own published payslips. payslip_access_events: what was done through
a link. payslip_requests: requests raised from a link, resolved by an admin.

RLS (d7f9b1c3e5a6 classify): WORKER ("org" strategy) for all three — they reference
payroll_employees / payslip_items. PostgreSQL only; literal names; lock_timeout; idempotent both
ways.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "7d2b9e4c1a60"
down_revision: Union[str, Sequence[str], None] = "3c8e1a5f7b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("payslip_access_links", "payslip_access_events", "payslip_requests")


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
    if not _has_table("payslip_access_links"):
        op.create_table(
            "payslip_access_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("employee_id", sa.Integer(),
                      sa.ForeignKey("payroll_employees.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("source", sa.String(10), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("token_hash", name="uq_payslip_access_links_token_hash"),
            sa.CheckConstraint("source IN ('email', 'manual')", name="ck_payslip_access_link_source"),
        )
    if not _has_table("payslip_access_events"):
        op.create_table(
            "payslip_access_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("link_id", sa.Integer(),
                      sa.ForeignKey("payslip_access_links.id", ondelete="CASCADE"), nullable=False),
            sa.Column("employee_id", sa.Integer(),
                      sa.ForeignKey("payroll_employees.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="CASCADE"), nullable=True),
            sa.Column("action", sa.String(15), nullable=False),
            sa.Column("ip_hash", sa.String(64), nullable=True),
            sa.Column("ua_hash", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("action IN ('opened', 'viewed', 'downloaded', 'acknowledged')",
                               name="ck_payslip_access_event_action"),
        )
    if not _has_table("payslip_requests"):
        op.create_table(
            "payslip_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(),
                      sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("employee_id", sa.Integer(),
                      sa.ForeignKey("payroll_employees.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payslip_id", sa.Integer(),
                      sa.ForeignKey("payslip_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("link_id", sa.Integer(),
                      sa.ForeignKey("payslip_access_links.id", ondelete="SET NULL"), nullable=True),
            sa.Column("request_type", sa.String(20), nullable=False),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("status", sa.String(10), nullable=False, server_default="open"),
            sa.Column("resolution_note", sa.Text(), nullable=True),
            sa.Column("resolved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("request_type IN ('historical', 'duplicate', 'correction', 'missing', 'annual_statement')",
                               name="ck_payslip_request_type"),
            sa.CheckConstraint("status IN ('open', 'approved', 'rejected', 'resolved')",
                               name="ck_payslip_request_status"),
        )
    for table in TABLES:
        _index(table, f"ix_{table}_id", ["id"])
        _index(table, f"ix_{table}_organization_id", ["organization_id"])
        _index(table, f"ix_{table}_employee_id", ["employee_id"])
    _index("payslip_access_events", "ix_payslip_access_events_link_id", ["link_id"])
    _index("payslip_access_events", "ix_payslip_access_events_payslip_id", ["payslip_id"])
    _index("payslip_requests", "ix_payslip_requests_payslip_id", ["payslip_id"])
    _index("payslip_requests", "ix_payslip_requests_org_status", ["organization_id", "status"])

    if _postgres():
        bind = op.get_bind()
        rls = _rls_module()
        predicate = rls._worker_predicate("org")
        for table in TABLES:
            rls._sql(bind, f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
            rls._sql(bind, f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
            rls._sql(bind, f'DROP POLICY IF EXISTS {rls.POLICY} ON "{table}"')
            rls._sql(bind, f'CREATE POLICY {rls.POLICY} ON "{table}" USING {predicate} WITH CHECK {predicate}')


def downgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    for table in ("payslip_requests", "payslip_access_events", "payslip_access_links"):
        if _has_table(table):
            op.drop_table(table)
