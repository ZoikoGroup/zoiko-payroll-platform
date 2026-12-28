"""payslip template assignments: employee and employee-category scopes

Revision ID: d9e4b7a2c6f3
Revises: c8f2a6d4e1b7
Create Date: 2026-12-26 10:00:00.000000

Payslip templates phase 1 (2026-12-26). payroll_payslip_template_assignments gets:
  scope_type   ORG_DEFAULT | COUNTRY | CATEGORY | EMPLOYEE
  employee_id  the employee an EMPLOYEE assignment is for (nullable)
  category     the employee category (employment type key, e.g. part_time) of a CATEGORY assignment (nullable)
  scope_key    "ORG_DEFAULT", "COUNTRY:IN", "CATEGORY:part_time" or "EMPLOYEE:42" — unique per organisation
Existing rows are back-filled ('ALL' -> ORG_DEFAULT, a country -> COUNTRY) and keep working unchanged. The old
unique (organization_id, jurisdiction_country) is replaced by unique (organization_id, scope_key). Presentation only;
no payroll value is touched. Downgrade REFUSES while any EMPLOYEE or CATEGORY assignment exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd9e4b7a2c6f3'
down_revision: Union[str, Sequence[str], None] = 'c8f2a6d4e1b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_payslip_template_assignments'
OLD_UNIQUE = 'uq_payslip_template_assignment'
NEW_UNIQUE = 'uq_payslip_template_assignment_scope'


def _columns(inspector) -> set:
    return {c['name'] for c in inspector.get_columns(TABLE)}


def _uniques(inspector) -> set:
    return {u['name'] for u in inspector.get_unique_constraints(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    cols = _columns(inspector)
    if 'scope_type' not in cols:
        op.add_column(TABLE, sa.Column('scope_type', sa.String(12), nullable=False, server_default='COUNTRY'))
    if 'employee_id' not in cols:
        op.add_column(TABLE, sa.Column('employee_id', sa.Integer(), nullable=True))
    if 'category' not in cols:
        op.add_column(TABLE, sa.Column('category', sa.String(30), nullable=True))
    if 'scope_key' not in cols:
        op.add_column(TABLE, sa.Column('scope_key', sa.String(60), nullable=True))

    bind.execute(sa.text(
        "UPDATE payroll_payslip_template_assignments SET scope_type = 'ORG_DEFAULT', scope_key = 'ORG_DEFAULT' "
        "WHERE scope_key IS NULL AND jurisdiction_country = 'ALL'"))
    bind.execute(sa.text(
        "UPDATE payroll_payslip_template_assignments SET scope_type = 'COUNTRY', "
        "scope_key = 'COUNTRY:' || jurisdiction_country WHERE scope_key IS NULL"))

    inspector = sa.inspect(bind)
    uniques = _uniques(inspector)
    with op.batch_alter_table(TABLE) as batch:
        batch.alter_column('scope_key', existing_type=sa.String(60), nullable=False)
        if OLD_UNIQUE in uniques:
            batch.drop_constraint(OLD_UNIQUE, type_='unique')
        if NEW_UNIQUE not in uniques:
            batch.create_unique_constraint(NEW_UNIQUE, ['organization_id', 'scope_key'])
        batch.create_foreign_key('fk_payslip_template_assignment_employee', 'payroll_employees',
                                 ['employee_id'], ['id'], ondelete='CASCADE')
    op.create_index('ix_payroll_payslip_template_assignments_employee_id', TABLE, ['employee_id'])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names() or 'scope_key' not in _columns(inspector):
        return
    extra = bind.execute(sa.text(
        "SELECT COUNT(*) FROM payroll_payslip_template_assignments WHERE scope_type IN ('EMPLOYEE', 'CATEGORY')"
    )).scalar()
    if extra:
        raise RuntimeError(f"{extra} employee / category payslip template assignment(s) exist; remove them first.")
    op.drop_index('ix_payroll_payslip_template_assignments_employee_id', table_name=TABLE)
    uniques = _uniques(inspector)
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint('fk_payslip_template_assignment_employee', type_='foreignkey')
        if NEW_UNIQUE in uniques:
            batch.drop_constraint(NEW_UNIQUE, type_='unique')
        batch.create_unique_constraint(OLD_UNIQUE, ['organization_id', 'jurisdiction_country'])
        batch.drop_column('scope_key')
        batch.drop_column('category')
        batch.drop_column('employee_id')
        batch.drop_column('scope_type')
