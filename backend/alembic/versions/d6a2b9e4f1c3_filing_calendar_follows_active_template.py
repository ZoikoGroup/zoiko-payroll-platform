"""filing calendar: Draft due dates of an Active template become Active

Revision ID: d6a2b9e4f1c3
Revises: c5f1a8d3e7b2
Create Date: 2026-12-23 00:00:00.000000

From 2026-12-23 a due date is no longer activated one by one: it goes live
when its report template is Active (service.activate_filing_calendar_for).
This one-time catch-up applies the same rule to the dates already stored:

  * a Draft date whose template (same country, state and report type; the
    same reporting year, or any year when that exact year has no template)
    is Active becomes Active;
  * a Draft date whose report type has no template at all (India's monthly
    TDS deposit) becomes Active;
  * a period that already has an Active date is left as it is.

Data only, no schema change. Running it again changes nothing. Downgrade does
not turn dates back to Draft: which ones were activated by hand is not known.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd6a2b9e4f1c3'
down_revision: Union[str, Sequence[str], None] = 'c5f1a8d3e7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CAL = 'payroll_statutory_filing_calendar'
TPL = 'payroll_report_templates'


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if CAL not in tables or TPL not in tables:
        return
    templates = {}
    for country, state, report_type, year, status in bind.execute(sa.text(
            f"SELECT jurisdiction_country, jurisdiction_state, report_type, reporting_year, status FROM {TPL}")):
        templates.setdefault((country, state, report_type), []).append((year, status))
    active_periods = {tuple(r) for r in bind.execute(sa.text(
        f"SELECT jurisdiction_country, jurisdiction_state, report_type, reporting_year, period_key "
        f"FROM {CAL} WHERE status = 'Active'"))}
    drafts = bind.execute(sa.text(
        f"SELECT id, jurisdiction_country, jurisdiction_state, report_type, reporting_year, period_key "
        f"FROM {CAL} WHERE status = 'Draft' ORDER BY created_at DESC, id DESC")).fetchall()
    for row_id, country, state, report_type, year, period in drafts:
        found = templates.get((country, state, report_type), [])
        same_year = [t for t in found if t[0] == year]
        live = (not found) or any(t[1] == 'Active' for t in (same_year or found))
        key = (country, state, report_type, year, period)
        if not live or key in active_periods:
            continue
        bind.execute(sa.text(f"UPDATE {CAL} SET status = 'Active' WHERE id = :id"), {"id": row_id})
        active_periods.add(key)


def downgrade() -> None:
    pass
