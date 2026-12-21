"""India Form 138 filing record (sample-PDF Phase 4)

Revision ID: b7d1f4a9c2e5
Revises: a4c8e2f6b1d3
Create Date: 2026-12-18 15:00:00.000000

Additive only: new table payroll_in_form138_filings — the acknowledgement the
employer got for a quarter's Form 138 statement (statement type, provisional
receipt / token number, filing date). A wrong entry is corrected by a reversal
row (reverses_id); nothing is edited or deleted. Downgrade drops the table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7d1f4a9c2e5'
down_revision: Union[str, Sequence[str], None] = 'a4c8e2f6b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_in_form138_filings'


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if _has_table(_TABLE):
        return
    op.create_table(
        'payroll_in_form138_filings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tax_year', sa.String(7), nullable=False),
        sa.Column('quarter', sa.String(2), nullable=False),
        sa.Column('statement_type', sa.String(10), nullable=False),
        sa.Column('receipt_no', sa.String(20), nullable=False),
        sa.Column('filing_date', sa.Date(), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='RECORDED'),
        sa.Column('reverses_id', sa.Integer(), sa.ForeignKey(f'{_TABLE}.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('reason', sa.String(300), nullable=True),
        sa.Column('created_by_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('RECORDED', 'REVERSED')", name='ck_in_form138_filing_status'),
        sa.CheckConstraint("statement_type IN ('REGULAR', 'CORRECTION')", name='ck_in_form138_filing_type'),
        sa.CheckConstraint("quarter IN ('Q1', 'Q2', 'Q3', 'Q4')", name='ck_in_form138_filing_quarter'),
    )
    for col in ('id', 'organization_id'):
        op.create_index(f'ix_{_TABLE}_{col}', _TABLE, [col])
    op.create_index(f'ix_{_TABLE}_org_year', _TABLE, ['organization_id', 'tax_year'])


def downgrade() -> None:
    if _has_table(_TABLE):
        op.drop_table(_TABLE)
