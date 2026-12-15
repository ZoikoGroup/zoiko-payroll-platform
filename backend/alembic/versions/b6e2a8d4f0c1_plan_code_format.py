"""plan code format check (PostgreSQL): ^[A-Z0-9_]{2,30}$

Added NOT VALID so the migration can never fail on legacy data: PostgreSQL
enforces the rule for every new row and every UPDATE, but does not scan or
reject rows that already exist. (Before this release the API accepted codes
like "mrr_test"; the four seeded codes CORE/PROFESSIONAL/BUSINESS/ENTERPRISE
all match.) Any non-conforming legacy plan is listed by
docs/billing/BATCH_A_PREDEPLOY_CHECKS.sql; it stays readable but cannot be
UPDATEd until its code is corrected. Once that list is empty the constraint
can be validated with:
    ALTER TABLE billing_plans VALIDATE CONSTRAINT ck_billing_plan_code_format;
SQLite has no regex operator, so the constraint is PostgreSQL-only; the API
and plan_catalog.validate_plan_code enforce the same rule everywhere.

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
                   "CHECK (code ~ '^[A-Z0-9_]{2,30}$') NOT VALID")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE billing_plans DROP CONSTRAINT IF EXISTS ck_billing_plan_code_format")
