"""credit note / refund integrity: invoice.amount_credited + amount_refunded (+check),
credit_note.stripe_credit_note_id

Legacy rows are handled safely rather than left to fail the constraint:
amount_credited is backfilled from existing credit notes and amount_refunded
from the REFUND_ISSUED audit trail, each CLAMPED so credits + refunds never
exceed max(total, 0). Rows where the history exceeded the total (for example a
refund double-submitted before idempotency keys existed) are reported by
docs/billing/BATCH_A_PREDEPLOY_CHECKS.sql so a human can review them.

Revision ID: f3c9e5a7b1d4
Revises: e2b8d4f6a1c3
Create Date: 2026-12-15
"""
from decimal import Decimal

from alembic import op
import sqlalchemy as sa

revision = "f3c9e5a7b1d4"
down_revision = "e2b8d4f6a1c3"
branch_labels = None
depends_on = None

_CHECK = ("amount_credited >= 0 AND amount_refunded >= 0 AND "
          "amount_credited + amount_refunded <= CASE WHEN total > 0 THEN total ELSE 0 END")


def _backfill(bind):
    invoices = sa.table("billing_invoices", sa.column("id", sa.Integer), sa.column("organization_id", sa.Integer),
                        sa.column("stripe_invoice_id", sa.String), sa.column("total", sa.Numeric),
                        sa.column("amount_credited", sa.Numeric), sa.column("amount_refunded", sa.Numeric))
    notes = sa.table("billing_credit_notes", sa.column("invoice_id", sa.Integer), sa.column("amount", sa.Numeric))
    audit = sa.table("billing_commercial_audit_events", sa.column("organization_id", sa.Integer),
                     sa.column("event_type", sa.String), sa.column("payload", sa.JSON))

    credited: dict[int, Decimal] = {}
    for invoice_id, amount in bind.execute(sa.select(notes.c.invoice_id, notes.c.amount)):
        credited[invoice_id] = credited.get(invoice_id, Decimal("0")) + Decimal(str(amount or 0))

    refunded_by_key: dict[tuple, Decimal] = {}
    for org_id, payload in bind.execute(
            sa.select(audit.c.organization_id, audit.c.payload).where(audit.c.event_type == "REFUND_ISSUED")):
        if isinstance(payload, str):
            import json
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}
        payload = payload or {}
        key = (org_id, payload.get("stripe_invoice_id"))
        refunded_by_key[key] = refunded_by_key.get(key, Decimal("0")) + Decimal(int(payload.get("amount_cents") or 0)) / 100

    for inv in bind.execute(sa.select(invoices.c.id, invoices.c.organization_id, invoices.c.stripe_invoice_id,
                                      invoices.c.total)).fetchall():
        cap = max(Decimal(str(inv.total or 0)), Decimal("0"))
        cred = min(credited.get(inv.id, Decimal("0")), cap)
        ref = min(refunded_by_key.get((inv.organization_id, inv.stripe_invoice_id), Decimal("0")), cap - cred)
        if cred or ref:
            bind.execute(invoices.update().where(invoices.c.id == inv.id).values(
                amount_credited=cred, amount_refunded=ref))


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    inv_cols = {c["name"] for c in insp.get_columns("billing_invoices")}
    if "amount_credited" not in inv_cols:
        with op.batch_alter_table("billing_invoices") as b:
            b.add_column(sa.Column("amount_credited", sa.Numeric(12, 2), nullable=False, server_default="0"))
            b.add_column(sa.Column("amount_refunded", sa.Numeric(12, 2), nullable=False, server_default="0"))
        _backfill(bind)
        with op.batch_alter_table("billing_invoices") as b:
            b.create_check_constraint("ck_billing_invoice_credited_range", _CHECK)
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
        b.drop_column("amount_refunded")
        b.drop_column("amount_credited")
