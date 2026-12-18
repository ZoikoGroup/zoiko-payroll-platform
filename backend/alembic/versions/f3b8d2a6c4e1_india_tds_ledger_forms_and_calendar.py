"""India salary TDS: payslip calculation snapshot, Forms 122/123/124 detail, TDS deposit ledger, calendar adjustment

Revision ID: f3b8d2a6c4e1
Revises: d1a7e3c9f5b6
Create Date: 2026-12-17 12:00:00.000000

Additive only, no backfill:
- payslip_items.in_calculation_snapshot (JSON): what each India payslip's TDS was worked out from.
- payroll_salary_tds_declarations: version_no, previous_version_id, tax_regime, created_by_id.
- payroll_salary_tds_claims: approved_amount, submitted_at, reviewed_by_id, reviewed_at.
- payroll_employee_benefit_valuations: exempt_value, valuation_date, taxability (NULL for Singapore rows).
- payroll_statutory_filing_calendar: original_due_date, adjustment_source.
- New tables payroll_in_tds_liabilities, payroll_in_tds_liability_sources, payroll_in_tds_challans.
Downgrade drops the new tables and columns (recorded challans and snapshots are lost).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f3b8d2a6c4e1'
down_revision: Union[str, Sequence[str], None] = 'd1a7e3c9f5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ('payslip_items', 'in_calculation_snapshot', sa.JSON()),
    ('payroll_salary_tds_declarations', 'version_no', sa.Integer()),
    ('payroll_salary_tds_declarations', 'previous_version_id', sa.Integer()),
    ('payroll_salary_tds_declarations', 'tax_regime', sa.String(10)),
    ('payroll_salary_tds_declarations', 'created_by_id', sa.Integer()),
    ('payroll_salary_tds_claims', 'approved_amount', sa.Numeric(14, 2)),
    ('payroll_salary_tds_claims', 'submitted_at', sa.DateTime(timezone=True)),
    ('payroll_salary_tds_claims', 'reviewed_by_id', sa.Integer()),
    ('payroll_salary_tds_claims', 'reviewed_at', sa.DateTime(timezone=True)),
    ('payroll_employee_benefit_valuations', 'exempt_value', sa.Numeric(14, 2)),
    ('payroll_employee_benefit_valuations', 'valuation_date', sa.Date()),
    ('payroll_employee_benefit_valuations', 'taxability', sa.String(10)),
    ('payroll_statutory_filing_calendar', 'original_due_date', sa.Date()),
    ('payroll_statutory_filing_calendar', 'adjustment_source', sa.String(300)),
)

FOREIGN_KEYS = (
    ('fk_salary_tds_decl_previous_version', 'payroll_salary_tds_declarations', 'previous_version_id',
     'payroll_salary_tds_declarations'),
    ('fk_salary_tds_decl_created_by', 'payroll_salary_tds_declarations', 'created_by_id', 'users'),
    ('fk_salary_tds_claim_reviewed_by', 'payroll_salary_tds_claims', 'reviewed_by_id', 'users'),
)


def _inspector():
    return sa.inspect(op.get_bind())


def _has(table: str, column: str) -> bool:
    return column in {c['name'] for c in _inspector().get_columns(table)}


def _has_table(table: str) -> bool:
    return _inspector().has_table(table)


def _is_sqlite() -> bool:
    return op.get_bind().dialect.name == 'sqlite'


def upgrade() -> None:
    for table, column, type_ in COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, type_, nullable=True))
    if not _is_sqlite():
        existing = {fk['name'] for t in {f[1] for f in FOREIGN_KEYS} for fk in _inspector().get_foreign_keys(t)}
        for name, table, column, target in FOREIGN_KEYS:
            if name not in existing:
                op.create_foreign_key(name, table, target, [column], ['id'])

    if not _has_table('payroll_in_tds_liabilities'):
        op.create_table(
            'payroll_in_tds_liabilities',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
            sa.Column('tax_year', sa.String(20), nullable=False),
            sa.Column('period_key', sa.String(7), nullable=False),
            sa.Column('tds_deducted', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('surcharge', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('cess', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('payslip_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('due_date', sa.Date(), nullable=True),
            sa.Column('due_rule_ref', sa.String(120), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint('organization_id', 'period_key', name='uq_in_tds_liability_org_period'),
        )
        op.create_index('ix_payroll_in_tds_liabilities_id', 'payroll_in_tds_liabilities', ['id'])
        op.create_index('ix_payroll_in_tds_liabilities_organization_id', 'payroll_in_tds_liabilities', ['organization_id'])

    if not _has_table('payroll_in_tds_liability_sources'):
        op.create_table(
            'payroll_in_tds_liability_sources',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('liability_id', sa.Integer(), sa.ForeignKey('payroll_in_tds_liabilities.id', ondelete='CASCADE'), nullable=False),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
            sa.Column('payroll_run_id', sa.Integer(), sa.ForeignKey('payroll_runs.id', ondelete='RESTRICT'), nullable=False),
            sa.Column('payslip_item_id', sa.Integer(), sa.ForeignKey('payslip_items.id', ondelete='RESTRICT'), nullable=False, unique=True),
            sa.Column('employee_id', sa.Integer(), sa.ForeignKey('payroll_employees.id', ondelete='RESTRICT'), nullable=False),
            sa.Column('tds', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('surcharge', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('cess', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        for col in ('id', 'liability_id', 'organization_id', 'payroll_run_id', 'employee_id'):
            op.create_index(f'ix_payroll_in_tds_liability_sources_{col}', 'payroll_in_tds_liability_sources', [col])

    if not _has_table('payroll_in_tds_challans'):
        op.create_table(
            'payroll_in_tds_challans',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
            sa.Column('liability_id', sa.Integer(), sa.ForeignKey('payroll_in_tds_liabilities.id', ondelete='RESTRICT'), nullable=False),
            sa.Column('bsr_code', sa.String(7), nullable=False),
            sa.Column('challan_serial', sa.String(5), nullable=False),
            sa.Column('deposit_date', sa.Date(), nullable=False),
            sa.Column('tax_amount', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('surcharge', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('cess', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('interest', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('fee', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('status', sa.String(10), nullable=False, server_default='RECORDED'),
            sa.Column('reverses_id', sa.Integer(), sa.ForeignKey('payroll_in_tds_challans.id', ondelete='RESTRICT'), nullable=True),
            sa.Column('reason', sa.String(300), nullable=True),
            sa.Column('created_by_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("status IN ('RECORDED', 'REVERSED')", name='ck_in_tds_challan_status'),
        )
        for col in ('id', 'organization_id', 'liability_id'):
            op.create_index(f'ix_payroll_in_tds_challans_{col}', 'payroll_in_tds_challans', [col])


def downgrade() -> None:
    for table in ('payroll_in_tds_challans', 'payroll_in_tds_liability_sources', 'payroll_in_tds_liabilities'):
        if _has_table(table):
            op.drop_table(table)
    if not _is_sqlite():
        existing = {fk['name'] for t in {f[1] for f in FOREIGN_KEYS} for fk in _inspector().get_foreign_keys(t)}
        for name, table, _column, _target in FOREIGN_KEYS:
            if name in existing:
                op.drop_constraint(name, table, type_='foreignkey')
    for table, column, _type in reversed(COLUMNS):
        if _has(table, column):
            op.drop_column(table, column)
