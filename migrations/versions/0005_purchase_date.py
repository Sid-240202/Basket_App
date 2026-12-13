"""Require a valid calendar date in the existing sortable ISO text column."""

from alembic import op


revision = "0005_purchase_date"
down_revision = "0004_shared_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_transactions_iso_date",
        "transactions",
        "CASE WHEN purchase_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' "
        "THEN CAST(purchase_date AS DATE) IS NOT NULL ELSE FALSE END",
    )


def downgrade() -> None:
    op.drop_constraint("ck_transactions_iso_date", "transactions", type_="check")
