"""credit note integrity: invoice.amount_credited (+check), credit_note.stripe_credit_note_id

Revision ID: f3c9e5a7b1d4
Revises: e2b8d4f6a1c3
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "f3c9e5a7b1d4"
down_revision = "e2b8d4f6a1c3"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    inv_cols = {c["name"] for c in insp.get_columns("billing_invoices")}
    if "amount_credited" not in inv_cols:
        with op.batch_alter_table("billing_invoices") as b:
            b.add_column(sa.Column("amount_credited", sa.Numeric(12, 2), nullable=False, server_default="0"))
            b.create_check_constraint("ck_billing_invoice_credited_range",
                                      "amount_credited >= 0 AND amount_credited <= total")
    cn_cols = {c["name"] for c in insp.get_columns("billing_credit_notes")}
    if "stripe_credit_note_id" not in cn_cols:
        with op.batch_alter_table("billing_credit_notes") as b:
            b.add_column(sa.Column("stripe_credit_note_id", sa.String(100), nullable=True))
            b.create_unique_constraint("uq_billing_credit_notes_stripe_id", ["stripe_credit_note_id"])


def downgrade():
    with op.batch_alter_table("billing_credit_notes") as b:
        b.drop_constraint("uq_billing_credit_notes_stripe_id", type_="unique")
        b.drop_column("stripe_credit_note_id")
    with op.batch_alter_table("billing_invoices") as b:
        b.drop_constraint("ck_billing_invoice_credited_range", type_="check")
        b.drop_column("amount_credited")
