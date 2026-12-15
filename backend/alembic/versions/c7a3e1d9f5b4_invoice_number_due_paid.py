"""billing_invoices: number, due_date, paid_at, subtotal

All four are nullable and additive, so no existing row can break. The unique constraint on number is added AFTER the
backfill, which skips over-long and duplicate numbers (see docs/billing/BATCH_B_PREDEPLOY_CHECKS.sql). number is
backfilled from the Zoiko document number where one exists (contract
invoices); Stripe card invoices keep Stripe's own number, stored for new
invoices. subtotal is backfilled as total - tax. due_date and paid_at are NOT
backfilled (the true values were never recorded; inventing them would be
wrong) and show as "-" for old invoices.

Revision ID: c7a3e1d9f5b4
Revises: b6e2a8d4f0c1
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "c7a3e1d9f5b4"
down_revision = "b6e2a8d4f0c1"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "number" in {c["name"] for c in insp.get_columns("billing_invoices")}:
        return
    with op.batch_alter_table("billing_invoices") as b:
        b.add_column(sa.Column("number", sa.String(40), nullable=True))
        b.add_column(sa.Column("due_date", sa.Date(), nullable=True))
        b.add_column(sa.Column("paid_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("subtotal", sa.Numeric(12, 2), nullable=True))
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE billing_invoices SET subtotal = total - COALESCE(tax_amount, 0)"))
    bind.execute(sa.text(
        "UPDATE billing_invoices SET number = (SELECT d.number FROM billing_documents d "
        "WHERE d.billing_invoice_id = billing_invoices.id AND d.source = 'zoiko' AND d.kind = 'invoice' "
        "AND d.number IS NOT NULL AND LENGTH(d.number) <= 40 ORDER BY d.id LIMIT 1)"))
    # Safe backfill: if two invoices ended up with the same number, only the first keeps it (the unique constraint
    # below must never fail on old data). Their number stays NULL and shows as "-".
    bind.execute(sa.text(
        "UPDATE billing_invoices SET number = NULL WHERE id IN ("
        "SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY number ORDER BY id) AS rn "
        "FROM billing_invoices WHERE number IS NOT NULL) t WHERE t.rn > 1)"))
    with op.batch_alter_table("billing_invoices") as b:
        b.create_unique_constraint("uq_billing_invoices_number", ["number"])


def downgrade():
    with op.batch_alter_table("billing_invoices") as b:
        b.drop_constraint("uq_billing_invoices_number", type_="unique")
        for name in ("subtotal", "paid_at", "due_date", "number"):
            b.drop_column(name)
