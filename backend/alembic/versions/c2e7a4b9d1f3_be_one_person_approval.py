"""Belgium payroll records: one identified approver (who may be the creator) instead of a second person

Revision ID: c2e7a4b9d1f3
Revises: b4d7e2a9c6f1
Create Date: 2026-12-11 00:00:00.000000

Owner decision 2026-12-11 ("make Belgium production live", like Poland f3a8c6e1d4b7 / Malaysia b4d7e2a9c6f1): the
employer registration, establishment unit, worker profile, work schedule, employment classification and component
mapping are ACTIVE on save, and declarations / absence episodes / holiday certificates are approved by one person.
The nine "approved_by <> created_by" CHECK constraints are replaced by "an approver is recorded". The identifier
reveal, filing, payment batch, reconciliation, parallel-run, accumulator-evidence, gate-evidence, decision and ONSS
rate-file four-eyes rules are unchanged.

PostgreSQL only (production); SQLite test databases are built from the models. Downgrade restores the four-eyes rules
and REFUSES while any live row was approved by its own creator (it would violate them), unless
BE_APPROVAL_DOWNGRADE_CONFIRMED=1 (then those rows must be fixed by hand first).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c2e7a4b9d1f3'
down_revision: Union[str, Sequence[str], None] = 'b4d7e2a9c6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, old four-eyes name, new name, condition under which an approver is required)
CHECKS = (
    ('payroll_be_employer_registrations', 'ck_be_employer_four_eyes', 'ck_be_employer_approver', "status <> 'ACTIVE'"),
    ('payroll_be_establishment_units', 'ck_be_unit_four_eyes', 'ck_be_unit_approver', "status <> 'ACTIVE'"),
    ('payroll_be_worker_profiles', 'ck_be_worker_profile_four_eyes', 'ck_be_worker_profile_approver',
     "status <> 'ACTIVE'"),
    ('payroll_be_work_schedules', 'ck_be_schedule_four_eyes', 'ck_be_schedule_approver', "status <> 'ACTIVE'"),
    ('payroll_be_employment_classifications', 'ck_be_classification_four_eyes', 'ck_be_classification_approver',
     "status <> 'ACTIVE'"),
    ('payroll_be_component_mappings', 'ck_be_component_mapping_four_eyes', 'ck_be_component_mapping_approver',
     "status <> 'ACTIVE'"),
    ('payroll_be_declarations', 'ck_be_declaration_four_eyes', 'ck_be_declaration_approver', "status <> 'APPROVED'"),
    ('payroll_be_absence_episodes', 'ck_be_absence_four_eyes', 'ck_be_absence_approver', "status <> 'ACTIVE'"),
    ('payroll_be_holiday_certificates', 'ck_be_holiday_cert_four_eyes', 'ck_be_holiday_cert_approver',
     "status = 'DRAFT'"),
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == 'postgresql'


def _names(table: str) -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_check_constraints(table)}


def upgrade() -> None:
    if not _postgres():
        return
    for table, old, new, free in CHECKS:
        have = _names(table)
        if old in have:
            op.drop_constraint(old, table, type_='check')
        if new not in have:
            op.create_check_constraint(new, table, f"{free} OR approved_by_id IS NOT NULL")


def downgrade() -> None:
    if not _postgres():
        return
    if os.environ.get('BE_APPROVAL_DOWNGRADE_CONFIRMED') != '1':
        same = 0
        for table, _old, _new, free in CHECKS:
            same += int(op.get_bind().execute(sa.text(
                f"SELECT count(*) FROM {table} WHERE NOT ({free}) AND approved_by_id = created_by_id")).scalar() or 0)
        if same:
            raise RuntimeError(
                f"Refusing to downgrade c2e7a4b9d1f3: {same} Belgium record(s) were approved by their own creator and "
                "would violate the restored four-eyes rule. Fix them, then set BE_APPROVAL_DOWNGRADE_CONFIRMED=1.")
    for table, old, new, free in CHECKS:
        have = _names(table)
        if new in have:
            op.drop_constraint(new, table, type_='check')
        if old not in have:
            op.create_check_constraint(old, table, f"{free} OR (approved_by_id IS NOT NULL AND "
                                                   "(created_by_id IS NULL OR approved_by_id <> created_by_id))")
