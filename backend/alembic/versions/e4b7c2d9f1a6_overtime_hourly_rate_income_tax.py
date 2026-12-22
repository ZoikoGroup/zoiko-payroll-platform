"""Overtime paid at an organisation-defined hourly rate, per payroll currency; the organisation chooses whether it counts for income tax

Revision ID: e4b7c2d9f1a6
Revises: c3e9a5d1f7b2
Create Date: 2026-12-22 00:00:00.000000

Adds to payroll_policy_overtime_rules:
- overtime_hourly_rates: JSON {currency code: amount as text}, e.g. {"INR": "250.00", "GBP": "12.50"}. NULL / empty = no rate yet, so
  overtime stays unpaid (readiness row) exactly like an unset multiplier before.
- overtime_income_tax: BOOLEAN NOT NULL DEFAULT TRUE. True = overtime counts for the country's income tax only (TDS / PAYE / federal and
  state ...), never for statutory contributions; False = overtime is paid untaxed. Every existing rule gets TRUE.
The multiplier-era columns (overtime_basis, overtime_multiplier, overtime_tier2_*, overtime_base) are left in place, unread: purely
additive, and past payslips keep their own frozen overtime facts in tax_rule_snapshot. Downgrade REFUSES while any rate is set, unless
OVERTIME_DOWNGRADE_CONFIRMED=1.
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e4b7c2d9f1a6'
down_revision: Union[str, Sequence[str], None] = 'c3e9a5d1f7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RULES = 'payroll_policy_overtime_rules'
RATES = 'overtime_hourly_rates'
INCOME_TAX = 'overtime_income_tax'


def upgrade() -> None:
    have = {c['name'] for c in sa.inspect(op.get_bind()).get_columns(RULES)}
    if RATES not in have:
        op.add_column(RULES, sa.Column(RATES, sa.JSON(), nullable=True))
    if INCOME_TAX not in have:
        op.add_column(RULES, sa.Column(INCOME_TAX, sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    bind = op.get_bind()
    have = {c['name'] for c in sa.inspect(bind).get_columns(RULES)}
    if RATES in have:
        in_use = bind.execute(sa.text(f"SELECT COUNT(*) FROM {RULES} WHERE {RATES} IS NOT NULL")).scalar() or 0
        if in_use and os.environ.get("OVERTIME_DOWNGRADE_CONFIRMED") != "1":
            raise RuntimeError(f"{in_use} overtime rule(s) have an hourly rate set; dropping the column loses them. "
                               "Set OVERTIME_DOWNGRADE_CONFIRMED=1 to proceed.")
    if INCOME_TAX in have:
        op.drop_column(RULES, INCOME_TAX)
    if RATES in have:
        op.drop_column(RULES, RATES)
