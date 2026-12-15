"""maker-checker: author/approver/publisher on plan versions and price items

Revision ID: a5d1f7c3e9b2
Revises: f3c9e5a7b1d4
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "a5d1f7c3e9b2"
down_revision = "f3c9e5a7b1d4"
branch_labels = None
depends_on = None

_CHECK = ("(approved_by_user_id IS NULL OR created_by_user_id IS NULL OR approved_by_user_id <> created_by_user_id)"
          " AND (published_by_user_id IS NULL OR created_by_user_id IS NULL OR published_by_user_id <> created_by_user_id)")


def _user_cols():
    return [
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("published_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    ]


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "created_by_user_id" not in {c["name"] for c in insp.get_columns("billing_plan_versions")}:
        with op.batch_alter_table("billing_plan_versions") as b:
            for c in _user_cols():
                b.add_column(c)
            b.create_check_constraint("ck_plan_version_maker_checker", _CHECK)
    if "created_by_user_id" not in {c["name"] for c in insp.get_columns("billing_price_catalog_items")}:
        with op.batch_alter_table("billing_price_catalog_items") as b:
            for c in _user_cols():
                b.add_column(c)
            b.add_column(sa.Column("replaces_item_id", sa.Integer(),
                                   sa.ForeignKey("billing_price_catalog_items.id"), nullable=True))
            b.create_check_constraint("ck_price_item_maker_checker", _CHECK)


def downgrade():
    with op.batch_alter_table("billing_price_catalog_items") as b:
        b.drop_constraint("ck_price_item_maker_checker", type_="check")
        for name in ("replaces_item_id", "published_by_user_id", "approved_at", "approved_by_user_id", "created_by_user_id"):
            b.drop_column(name)
    with op.batch_alter_table("billing_plan_versions") as b:
        b.drop_constraint("ck_plan_version_maker_checker", type_="check")
        for name in ("published_by_user_id", "approved_at", "approved_by_user_id", "created_by_user_id"):
            b.drop_column(name)
