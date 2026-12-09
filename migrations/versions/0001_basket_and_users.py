"""Create basket tables and authenticated users, adopting existing basket data.

Revision ID: 0001_basket_users
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0001_basket_users"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(inspect(bind).get_table_names())

    if "members" not in existing_tables:
        op.create_table(
            "members",
            sa.Column("member_number", sa.Integer(), primary_key=True),
        )
    if "items" not in existing_tables:
        op.create_table(
            "items",
            sa.Column("item_id", sa.Integer(), primary_key=True),
            sa.Column("item_name", sa.String(), nullable=False, unique=True),
        )
    if "transactions" not in existing_tables:
        op.create_table(
            "transactions",
            sa.Column("transaction_id", sa.Integer(), primary_key=True),
            sa.Column(
                "member_number",
                sa.Integer(),
                sa.ForeignKey("members.member_number"),
                nullable=False,
            ),
            sa.Column("purchase_date", sa.Text(), nullable=False),
            sa.UniqueConstraint("member_number", "purchase_date"),
        )
    if "basket_items" not in existing_tables:
        op.create_table(
            "basket_items",
            sa.Column(
                "transaction_id",
                sa.Integer(),
                sa.ForeignKey("transactions.transaction_id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "item_id",
                sa.Integer(),
                sa.ForeignKey("items.item_id"),
                primary_key=True,
            ),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.CheckConstraint("quantity > 0", name="ck_basket_items_positive_quantity"),
        )
    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.current_timestamp(),
            ),
            sa.UniqueConstraint("username", name="uq_users_username"),
            sa.UniqueConstraint("email", name="uq_users_email"),
        )

    existing_indexes = {
        index["name"] for table_name in inspect(bind).get_table_names()
        for index in inspect(bind).get_indexes(table_name)
    }
    indexes = (
        ("ix_transactions_member", "transactions", ["member_number"]),
        ("ix_transactions_date", "transactions", ["purchase_date"]),
        ("ix_basket_items_item", "basket_items", ["item_id"]),
    )
    for name, table_name, columns in indexes:
        if name not in existing_indexes:
            op.create_index(name, table_name, columns)


def downgrade() -> None:
    op.drop_table("users")
    op.drop_index("ix_basket_items_item", table_name="basket_items")
    op.drop_index("ix_transactions_date", table_name="transactions")
    op.drop_index("ix_transactions_member", table_name="transactions")
    op.drop_table("basket_items")
    op.drop_table("transactions")
    op.drop_table("items")
    op.drop_table("members")
