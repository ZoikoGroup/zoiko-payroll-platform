"""enterprise order forms: acceptance lifecycle (DRAFT -> SENT -> ACCEPTED)

Existing forms were recorded as already signed, so they are backfilled as
ACCEPTED (accepted_at = created_at); nothing about them changes.

Revision ID: e9c5a3b7d1f2
Revises: d8b4f2a6c1e3
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "e9c5a3b7d1f2"
down_revision = "d8b4f2a6c1e3"
branch_labels = None
depends_on = None


def upgrade():
    if "acceptance_status" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("enterprise_order_forms")}:
        return
    with op.batch_alter_table("enterprise_order_forms") as b:
        b.add_column(sa.Column("acceptance_status", sa.String(12), nullable=False, server_default="ACCEPTED"))
        b.add_column(sa.Column("sent_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("accepted_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE enterprise_order_forms SET accepted_at = created_at")


def downgrade():
    with op.batch_alter_table("enterprise_order_forms") as b:
        for name in ("accepted_at", "sent_at", "acceptance_status"):
            b.drop_column(name)
