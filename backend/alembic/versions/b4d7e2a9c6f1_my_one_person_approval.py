"""Malaysia payroll records: one identified approver (who may be the creator) instead of a second person

Revision ID: b4d7e2a9c6f1
Revises: f3a8c6e1d4b7
Create Date: 2026-12-10 00:00:00.000000

Owner decision 2026-12-10 ("Malaysia runs like Poland / New Zealand"): the employer registration, worker profile and
work assignment are ACTIVE on save, and tax declarations are approved by one person (a TP3 keeps its second person in
the service because it posts prior-employer amounts to the ledger). The four "approved_by <> created_by" CHECK
constraints are replaced by "an approver is recorded". The filing, variance, parallel-run, accumulator-evidence,
clearance-hold release and identifier-reveal four-eyes rules are unchanged.

PostgreSQL only (production); SQLite test databases are built from the models. Downgrade restores the four-eyes rules
and REFUSES while any ACTIVE / APPROVED row was approved by its own creator (it would violate them), unless
MY_APPROVAL_DOWNGRADE_CONFIRMED=1 (then those rows must be fixed by hand first).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b4d7e2a9c6f1'
down_revision: Union[str, Sequence[str], None] = 'f3a8c6e1d4b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, old four-eyes name, new name, live status)
CHECKS = (
    ('payroll_my_employer_registrations', 'ck_my_employer_four_eyes', 'ck_my_employer_approver', 'ACTIVE'),
    ('payroll_my_worker_profiles', 'ck_my_worker_profile_four_eyes', 'ck_my_worker_profile_approver', 'ACTIVE'),
    ('payroll_my_work_assignments', 'ck_my_assignment_four_eyes', 'ck_my_assignment_approver', 'ACTIVE'),
    ('payroll_my_tax_declarations', 'ck_my_declaration_four_eyes', 'ck_my_declaration_approver', 'APPROVED'),
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == 'postgresql'


def _names(table: str) -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_check_constraints(table)}


def upgrade() -> None:
    if not _postgres():
        return
    for table, old, new, live in CHECKS:
        have = _names(table)
        if old in have:
            op.drop_constraint(old, table, type_='check')
        if new not in have:
            op.create_check_constraint(new, table, f"status <> '{live}' OR approved_by_id IS NOT NULL")


def downgrade() -> None:
    if not _postgres():
        return
    if os.environ.get('MY_APPROVAL_DOWNGRADE_CONFIRMED') != '1':
        same = 0
        for table, _old, _new, live in CHECKS:
            same += int(op.get_bind().execute(sa.text(
                f"SELECT count(*) FROM {table} WHERE status = '{live}' AND approved_by_id = created_by_id")).scalar() or 0)
        if same:
            raise RuntimeError(
                f"Refusing to downgrade b4d7e2a9c6f1: {same} Malaysia record(s) were approved by their own creator and "
                "would violate the restored four-eyes rule. Fix them, then set MY_APPROVAL_DOWNGRADE_CONFIRMED=1.")
    for table, old, new, live in CHECKS:
        have = _names(table)
        if new in have:
            op.drop_constraint(new, table, type_='check')
        if old not in have:
            op.create_check_constraint(old, table, f"status <> '{live}' OR (approved_by_id IS NOT NULL AND "
                                                   "(created_by_id IS NULL OR approved_by_id <> created_by_id))")
