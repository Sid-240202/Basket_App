"""Add private CSV datasets and allow audit events without an account target."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0003_private_datasets"
down_revision = "0002_account_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("account_audit_events", "target_id", existing_type=sa.Integer(), nullable=True)
    op.create_table(
        "private_datasets",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("rows", JSONB(), nullable=False),
        sa.Column("source_rows", sa.Integer(), nullable=False),
        sa.Column("rejected_rows", sa.Integer(), nullable=False),
        sa.Column("repeated_rows", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("ALTER TABLE private_datasets ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM private_datasets)")) or bind.scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM account_audit_events WHERE target_id IS NULL)"
    )):
        raise RuntimeError("Export new datasets and preserve audit history before downgrading.")
    op.drop_table("private_datasets")
    op.alter_column("account_audit_events", "target_id", existing_type=sa.Integer(), nullable=False)
