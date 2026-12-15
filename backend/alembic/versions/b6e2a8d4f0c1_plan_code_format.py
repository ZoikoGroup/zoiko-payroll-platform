"""plan code format check (PostgreSQL): ^[A-Z0-9_]{2,30}$

Additive and safe to downgrade: every existing code (CORE, PROFESSIONAL,
BUSINESS, ENTERPRISE) already matches. SQLite has no regex operator, so the
constraint is PostgreSQL-only; the API and plan_catalog.validate_plan_code
enforce the same rule everywhere.

Revision ID: b6e2a8d4f0c1
Revises: a5d1f7c3e9b2
Create Date: 2026-12-15
"""
from alembic import op

revision = "b6e2a8d4f0c1"
down_revision = "a5d1f7c3e9b2"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE billing_plans ADD CONSTRAINT ck_billing_plan_code_format "
                   "CHECK (code ~ '^[A-Z0-9_]{2,30}$')")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE billing_plans DROP CONSTRAINT IF EXISTS ck_billing_plan_code_format")
