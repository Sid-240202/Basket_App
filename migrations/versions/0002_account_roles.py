"""Add account roles, session revocation and administrative audit events."""

from alembic import op
import sqlalchemy as sa


revision = "0002_account_roles"
down_revision = "0001_basket_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(10), nullable=False, server_default="user"))
    op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))
    op.create_check_constraint("ck_users_role", "users", "role IN ('user', 'admin')")
    op.create_table(
        "account_audit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("target_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # Supabase can expose public-schema tables through its Data API. The app
    # connects as the table owner; browser-facing roles receive no RLS policies.
    for table in ("users", "account_audit_events", "members", "items", "transactions", "basket_items"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("account_audit_events")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_column("users", "session_version")
    op.drop_column("users", "role")
    # Retain RLS on existing tables so rollbacks do not reopen API access.
