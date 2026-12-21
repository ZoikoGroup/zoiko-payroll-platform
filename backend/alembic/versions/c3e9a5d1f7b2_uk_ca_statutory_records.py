"""UK / Canada statutory records (reports Phase 3)

Revision ID: c3e9a5d1f7b2
Revises: b7d1f4a9c2e5
Create Date: 2026-12-18 20:00:00.000000

Additive only: new table payroll_statutory_records - facts a UK / Canada
statutory report needs that payroll does not produce, typed in from the source
document: UK previous-employment pay and tax, UK P11D benefits (cash
equivalent), Canada ROE details and CRA remittance payments. A wrong entry is
corrected by a reversal row (reverses_id); nothing is edited or deleted. Never
read by the tax calculation. Downgrade drops the table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3e9a5d1f7b2'
down_revision: Union[str, Sequence[str], None] = 'b7d1f4a9c2e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if _has_table(_TABLE):
        return
    op.create_table(
        'payroll_statutory_records',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('payroll_employees.id', ondelete='CASCADE'), nullable=True),
        sa.Column('country', sa.String(2), nullable=False),
        sa.Column('record_type', sa.String(30), nullable=False),
        sa.Column('period_key', sa.String(10), nullable=False),
        sa.Column('data', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='RECORDED'),
        sa.Column('reverses_id', sa.Integer(), sa.ForeignKey(f'{_TABLE}.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('reason', sa.String(300), nullable=True),
        sa.Column('created_by_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('RECORDED', 'REVERSED')", name='ck_statutory_record_status'),
        sa.CheckConstraint("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', "
                           "'CA_REMITTANCE_PAYMENT')", name='ck_statutory_record_type'),
    )
    for col in ('id', 'organization_id', 'employee_id'):
        op.create_index(f'ix_{_TABLE}_{col}', _TABLE, [col])
    op.create_index(f'ix_{_TABLE}_org_type_period', _TABLE, ['organization_id', 'record_type', 'period_key'])


def downgrade() -> None:
    if _has_table(_TABLE):
        op.drop_table(_TABLE)
