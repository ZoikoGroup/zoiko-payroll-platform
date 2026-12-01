"""signup intent on organizations + scheduled plan on billing subscriptions

Revision ID: b6d41e9a2c73
Revises: 49a6301fb17b
Create Date: 2026-12-01 00:00:00.000000

organizations.signup_path / signup_plan_code / signup_billing_cycle /
signup_currency / signup_at: the commercial path an organization chose at
sign-up (trial, paid_immediately, enterprise_order_form), recorded once so it
is never inferred later.

billing_subscriptions.scheduled_plan_version_id: the plan that takes over at
the first successful charge while a subscription is TRIALING or INCOMPLETE
(plan_version_id stays the effective plan, Core during a trial).

Additive only (nullable, no backfill - existing rows are untouched; a dry-run
backfill is a separate, approved step). Each column is skipped when it
already exists. Both directions are idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b6d41e9a2c73'
down_revision: Union[str, Sequence[str], None] = '49a6301fb17b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ORG_TABLE = 'organizations'
ORG_COLUMNS = (
    ('signup_path', sa.String(30)),
    ('signup_plan_code', sa.String(30)),
    ('signup_billing_cycle', sa.String(10)),
    ('signup_currency', sa.String(3)),
    ('signup_at', sa.DateTime()),
)
SUB_TABLE = 'billing_subscriptions'
SUB_COLUMN = 'scheduled_plan_version_id'
FK_NAME = 'fk_billing_subscriptions_scheduled_plan_version'


def _columns(table):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(table)}


def _is_postgres():
    return op.get_bind().dialect.name == 'postgresql'


def upgrade() -> None:
    if _is_postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    existing = _columns(ORG_TABLE)
    if existing is not None:
        for name, type_ in ORG_COLUMNS:
            if name not in existing:
                op.add_column(ORG_TABLE, sa.Column(name, type_, nullable=True))

    existing = _columns(SUB_TABLE)
    if existing is not None and SUB_COLUMN not in existing:
        op.add_column(SUB_TABLE, sa.Column(SUB_COLUMN, sa.Integer(), nullable=True))
        if _is_postgres():
            op.create_foreign_key(FK_NAME, SUB_TABLE, 'billing_plan_versions', [SUB_COLUMN], ['id'])


def downgrade() -> None:
    if _is_postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    existing = _columns(SUB_TABLE)
    if existing is not None and SUB_COLUMN in existing:
        if _is_postgres():
            fks = {fk.get('name') for fk in sa.inspect(op.get_bind()).get_foreign_keys(SUB_TABLE)}
            if FK_NAME in fks:
                op.drop_constraint(FK_NAME, SUB_TABLE, type_='foreignkey')
        with op.batch_alter_table(SUB_TABLE) as batch:
            batch.drop_column(SUB_COLUMN)

    existing = _columns(ORG_TABLE)
    if existing is not None:
        drop = [name for name, _ in ORG_COLUMNS if name in existing]
        if drop:
            with op.batch_alter_table(ORG_TABLE) as batch:
                for name in drop:
                    batch.drop_column(name)
