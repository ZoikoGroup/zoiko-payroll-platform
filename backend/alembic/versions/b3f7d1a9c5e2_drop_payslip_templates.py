"""drop organisation payslip templates

Revision ID: b3f7d1a9c5e2
Revises: d9f3a5b7c2e4
Create Date: 2026-12-30 20:00:00.000000

Organisation-customisable payslip templates are removed (2026-12-30): payslips
always use the platform's own layout for the payslip's country. This drops what
f3a9c1d7e2b4 (payslip templates) and d9e4b7a2c6f3 (assignment scopes) created:

  * payslip_items.template_version_id (its index and foreign key). Only the
    pointer to a template version goes; no payslip row or amount is touched.
  * payroll_payslip_template_assignments, payroll_payslip_template_versions and
    payroll_payslip_templates (children first; their indexes, constraints and
    row-level-security policies go with them).

Running it again changes nothing. Downgrade recreates the empty structure by
running the two original revisions' own (idempotent) upgrade steps; template
rows dropped by the upgrade are not restored.
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b3f7d1a9c5e2'
down_revision: Union[str, Sequence[str], None] = 'd9f3a5b7c2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ITEMS = 'payslip_items'
COLUMN = 'template_version_id'
INDEX = 'ix_payslip_items_template_version_id'
FK = 'fk_payslip_items_template_version_id'
TABLES = ('payroll_payslip_template_assignments', 'payroll_payslip_template_versions',
          'payroll_payslip_templates')   # drop order: children first


def _postgres() -> bool:
    return op.get_bind().dialect.name == 'postgresql'


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(name) -> bool:
    return name in _inspector().get_table_names()


def _has_column(table, name) -> bool:
    return _has_table(table) and name in {c['name'] for c in _inspector().get_columns(table)}


def _has_index(table, name) -> bool:
    return _has_table(table) and name in {i['name'] for i in _inspector().get_indexes(table)}


def _has_fk(table, name) -> bool:
    return _has_table(table) and name in {f.get('name') for f in _inspector().get_foreign_keys(table)}


def upgrade() -> None:
    if _postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    if _has_column(ITEMS, COLUMN):
        if _has_index(ITEMS, INDEX):
            op.drop_index(INDEX, table_name=ITEMS)
        has_fk = _has_fk(ITEMS, FK)
        with op.batch_alter_table(ITEMS) as batch:
            if has_fk and _postgres():
                batch.drop_constraint(FK, type_='foreignkey')
            batch.drop_column(COLUMN)
    for table in TABLES:
        if _has_table(table):
            op.drop_table(table)


def _original(filename: str, name: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def downgrade() -> None:
    if _has_table('payroll_payslip_templates'):
        return
    _original('f3a9c1d7e2b4_payslip_templates.py', 'zp_payslip_templates_f3a9').upgrade()
    _original('d9e4b7a2c6f3_payslip_template_assignment_scopes.py', 'zp_payslip_template_scopes_d9e4').upgrade()
