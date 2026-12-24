"""short days review: a choice per day worked below the category minimum hours

Revision ID: b5e2d7a9c4f1
Revises: a3d8f1c6e9b4
Create Date: 2026-12-24 03:00:00.000000

Attendance phase 3 (2026-12-24). New table payroll_short_day_decisions (one row per employee per day: "full", "half" or
"unpaid"; no row = no choice yet = paid in full) and the Payroll Policy switch short_day_choice_required (default false: a
day without a choice is only a warning; true: Approve waits for every choice). Additive; running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b5e2d7a9c4f1'
down_revision: Union[str, Sequence[str], None] = 'a3d8f1c6e9b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_short_day_decisions'
POLICIES = 'payroll_policies'
COLUMN = 'short_day_choice_required'


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if TABLE not in tables:
        op.create_table(
            'payroll_short_day_decisions',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id'), nullable=False),
            sa.Column('employee_id', sa.Integer(), sa.ForeignKey('payroll_employees.id'), nullable=False),
            sa.Column('work_date', sa.Date(), nullable=False),
            sa.Column('choice', sa.String(10), nullable=False),
            sa.Column('reason', sa.String(500), nullable=True),
            sa.Column('decided_by_id', sa.Integer(), nullable=True),
            sa.Column('decided_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint('organization_id', 'employee_id', 'work_date', name='uq_payroll_short_day_decision'),
        )
        op.create_index('ix_payroll_short_day_decisions_id', TABLE, ['id'])
        op.create_index('ix_payroll_short_day_decisions_organization_id', TABLE, ['organization_id'])
        op.create_index('ix_payroll_short_day_decisions_employee_id', TABLE, ['employee_id'])
    if POLICIES in tables and COLUMN not in {c['name'] for c in inspector.get_columns(POLICIES)}:
        op.add_column(POLICIES, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if POLICIES in tables and COLUMN in {c['name'] for c in inspector.get_columns(POLICIES)}:
        with op.batch_alter_table(POLICIES) as batch:
            batch.drop_column(COLUMN)
    if TABLE in tables:
        op.drop_table('payroll_short_day_decisions')
