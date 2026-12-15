"""billing_dunning_notices: ledger of dunning emails per cycle

Revision ID: e2b8d4f6a1c3
Revises: d1a7c3e9b5f2
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "e2b8d4f6a1c3"
down_revision = "d1a7c3e9b5f2"
branch_labels = None
depends_on = None


def upgrade():
    if "billing_dunning_notices" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "billing_dunning_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cycle_started_at", sa.DateTime(), nullable=False),
        sa.Column("kind", sa.String(60), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("recipients", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("organization_id", "cycle_started_at", "kind", name="uq_dunning_notice_cycle_kind"),
    )
    op.create_index("ix_billing_dunning_notices_id", "billing_dunning_notices", ["id"])
    op.create_index("ix_billing_dunning_notices_organization_id", "billing_dunning_notices", ["organization_id"])


def downgrade():
    op.drop_table("billing_dunning_notices")
