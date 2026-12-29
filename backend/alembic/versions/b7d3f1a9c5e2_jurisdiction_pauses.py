"""Jurisdiction pause switch: payroll_jurisdiction_pauses

Revision ID: b7d3f1a9c5e2
Revises: e4a7c1f9b3d6
Create Date: 2026-12-29 12:00:00.000000

Owner decision 2026-12-29 (22 countries live, 11 paused). One row per country a Super Admin pauses or schedules to
pause, with a reason, the date it takes effect (30-day notice) and an optional planned reopening. The table starts
empty: Italy, Mexico and Brazil stay paused by their existing server settings; nothing else is paused by this
migration. Downgrade drops the table (every country it paused opens again).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7d3f1a9c5e2'
down_revision: Union[str, Sequence[str], None] = 'e4a7c1f9b3d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'payroll_jurisdiction_pauses',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('country_code', sa.String(length=2), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('reason', sa.String(length=500), nullable=False),
        sa.Column('planned_reopen', sa.Date(), nullable=True),
        sa.Column('changed_by_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('SCHEDULED', 'PAUSED', 'OPEN')", name='ck_jurisdiction_pause_status'),
        sa.UniqueConstraint('country_code', name='uq_jurisdiction_pause_country'),
    )
    op.create_index('ix_payroll_jurisdiction_pauses_id', 'payroll_jurisdiction_pauses', ['id'])


def downgrade() -> None:
    op.drop_index('ix_payroll_jurisdiction_pauses_id', table_name='payroll_jurisdiction_pauses')
    op.drop_table('payroll_jurisdiction_pauses')
