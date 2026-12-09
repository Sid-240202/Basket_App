"""Create collaborative lists, memberships, tasks and task comments."""

from alembic import op
import sqlalchemy as sa


revision = "0004_shared_tasks"
down_revision = "0003_private_datasets"
branch_labels = None
depends_on = None
TABLES = ("task_lists", "task_list_members", "todos", "todo_comments")


def upgrade() -> None:
    op.create_table(
        "task_lists",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
    )
    op.create_table(
        "task_list_members",
        sa.Column("list_id", sa.Integer(), sa.ForeignKey("task_lists.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role", sa.String(10), nullable=False),
        sa.CheckConstraint("role IN ('viewer', 'editor')", name="ck_task_list_members_role"),
    )
    op.create_table(
        "todos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("list_id", sa.Integer(), sa.ForeignKey("task_lists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assignee_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("completed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "todo_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("todo_id", sa.Integer(), sa.ForeignKey("todos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_task_lists_owner", "task_lists", ["owner_id"])
    op.create_index("ix_task_list_members_user", "task_list_members", ["user_id"])
    op.create_index("ix_todos_list", "todos", ["list_id", "id"])
    op.create_index("ix_todos_assignee", "todos", ["list_id", "assignee_id"])
    op.create_index("ix_todos_creator", "todos", ["list_id", "creator_id"])
    op.create_index("ix_todo_comments_task", "todo_comments", ["todo_id", "id"])
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM task_lists)")):
        raise RuntimeError("Preserve existing task lists before downgrading.")
    for table in reversed(TABLES):
        op.drop_table(table)
