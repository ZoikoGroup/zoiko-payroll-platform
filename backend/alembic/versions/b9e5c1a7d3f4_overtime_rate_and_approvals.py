"""Overtime that calculates: explicit policy overtime rate columns and the overtime approvals table

Revision ID: b9e5c1a7d3f4
Revises: a8d4b0f2e6c1
Create Date: 2026-12-14 00:00:00.000000

Adds five nullable columns to payroll_policy_overtime_rules (basis, multiplier, second-band multiplier and threshold, overtime base; NULL = not set, so
every existing org keeps overtime unpaid until it is configured) and payroll_overtime_approvals (one decision per employee per overtime
day/week). Purely additive. Downgrade REFUSES while any rate is set or any approval exists, unless OVERTIME_DOWNGRADE_CONFIRMED=1.
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b9e5c1a7d3f4'
down_revision: Union[str, Sequence[str], None] = 'a8d4b0f2e6c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RULES = 'payroll_policy_overtime_rules'
APPROVALS = 'payroll_overtime_approvals'
COLUMNS = (
    ('overtime_basis', sa.String(length=10)),
    ('overtime_multiplier', sa.Numeric(6, 3)),
    ('overtime_tier2_multiplier', sa.Numeric(6, 3)),
    ('overtime_tier2_after_weekly_hours', sa.Numeric(6, 2)),
    ('overtime_base', sa.String(length=10)),
)


def _inspector():
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    have = {c['name'] for c in _inspector().get_columns(RULES)}
    for name, type_ in COLUMNS:
        if name not in have:
            op.add_column(RULES, sa.Column(name, type_, nullable=True))
    if APPROVALS not in _inspector().get_table_names():
        op.create_table(
            'payroll_overtime_approvals',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id'), nullable=False),
            sa.Column('employee_id', sa.Integer(), sa.ForeignKey('payroll_employees.id'), nullable=False),
            sa.Column('unit', sa.String(length=10), nullable=False),
            sa.Column('unit_key', sa.Date(), nullable=False),
            sa.Column('status', sa.String(length=10), nullable=False),
            sa.Column('approved_minutes', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('decided_by_id', sa.Integer(), nullable=True),
            sa.Column('decided_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('note', sa.String(length=500), nullable=True),
            sa.UniqueConstraint('organization_id', 'employee_id', 'unit', 'unit_key', name='uq_payroll_overtime_approval_unit'),
        )
        op.create_index('ix_payroll_overtime_approvals_id', APPROVALS, ['id'])
        op.create_index('ix_payroll_overtime_approvals_organization_id', APPROVALS, ['organization_id'])
        op.create_index('ix_payroll_overtime_approvals_employee_id', APPROVALS, ['employee_id'])


def downgrade() -> None:
    bind = op.get_bind()
    if os.environ.get('OVERTIME_DOWNGRADE_CONFIRMED') != '1':
        approvals = 0
        if APPROVALS in _inspector().get_table_names():
            approvals = int(bind.execute(sa.text(f"SELECT count(*) FROM {APPROVALS}")).scalar() or 0)
        rates = 0
        if 'overtime_multiplier' in {c['name'] for c in _inspector().get_columns(RULES)}:
            rates = int(bind.execute(sa.text(f"SELECT count(*) FROM {RULES} WHERE overtime_multiplier IS NOT NULL OR overtime_basis IS NOT NULL OR overtime_base IS NOT NULL")).scalar() or 0)
        if approvals or rates:
            raise RuntimeError(
                f"Refusing to downgrade b9e5c1a7d3f4: {approvals} overtime approval(s) and {rates} configured overtime rate(s) would be lost. "
                "Export them, then set OVERTIME_DOWNGRADE_CONFIRMED=1.")
    if APPROVALS in _inspector().get_table_names():
        op.drop_table(APPROVALS)
    have = {c['name'] for c in _inspector().get_columns(RULES)}
    for name, _t in reversed(COLUMNS):
        if name in have:
            op.drop_column(RULES, name)
