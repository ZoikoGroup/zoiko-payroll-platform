"""India Forms 122 / 123 / 124 detail fields (sample-PDF Phase 3)

Revision ID: a4c8e2f6b1d3
Revises: f3b8d2a6c4e1
Create Date: 2026-12-18 12:00:00.000000

Additive only, every column nullable, no backfill:
- payroll_salary_tds_declarations: previous employer (name, TAN, address,
  period) and the Form 122 breakdown from its records. Information only — the
  TDS projection keeps reading prior_employer_salary / prior_employer_tds_deducted.
- payroll_salary_tds_claims: description, HRA rent / landlord, home-loan lender,
  LTA travel details.
- payroll_employee_benefit_valuations: value_as_per_rules, amount_recovered
  (India; NULL for Singapore rows).
Downgrade drops the columns (the entered details are lost).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a4c8e2f6b1d3'
down_revision: Union[str, Sequence[str], None] = 'f3b8d2a6c4e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DECL = 'payroll_salary_tds_declarations'
_CLAIM = 'payroll_salary_tds_claims'
_BENEFIT = 'payroll_employee_benefit_valuations'

COLUMNS = (
    (_DECL, 'prev_employer_name', sa.String(200)),
    (_DECL, 'prev_employer_tan', sa.String(10)),
    (_DECL, 'prev_employer_address', sa.String(500)),
    (_DECL, 'prev_employment_from', sa.Date()),
    (_DECL, 'prev_employment_to', sa.Date()),
    (_DECL, 'prev_salary_paid', sa.Numeric(14, 2)),
    (_DECL, 'prev_perquisites', sa.Numeric(14, 2)),
    (_DECL, 'prev_profits_in_lieu', sa.Numeric(14, 2)),
    (_DECL, 'prev_hra_exempt', sa.Numeric(14, 2)),
    (_DECL, 'prev_standard_deduction', sa.Numeric(14, 2)),
    (_DECL, 'prev_professional_tax', sa.Numeric(14, 2)),
    (_DECL, 'prev_deductions_claimed', sa.Numeric(14, 2)),
    (_DECL, 'prev_pf_transferred', sa.Boolean()),
    (_CLAIM, 'description', sa.String(300)),
    (_CLAIM, 'rent_per_month', sa.Numeric(14, 2)),
    (_CLAIM, 'rent_months', sa.Integer()),
    (_CLAIM, 'landlord_name', sa.String(200)),
    (_CLAIM, 'landlord_pan', sa.String(10)),
    (_CLAIM, 'landlord_address', sa.String(500)),
    (_CLAIM, 'lender_name', sa.String(200)),
    (_CLAIM, 'lender_pan', sa.String(10)),
    (_CLAIM, 'lender_address', sa.String(500)),
    (_CLAIM, 'travel_details', sa.String(500)),
    (_BENEFIT, 'value_as_per_rules', sa.Numeric(14, 2)),
    (_BENEFIT, 'amount_recovered', sa.Numeric(14, 2)),
)


def _has(table: str, column: str) -> bool:
    return column in {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column, type_ in COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, type_, nullable=True))


def downgrade() -> None:
    for table, column, _type in reversed(COLUMNS):
        if _has(table, column):
            op.drop_column(table, column)
