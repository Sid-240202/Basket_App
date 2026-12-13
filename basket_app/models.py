from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    role: Mapped[str] = mapped_column(String(10), server_default="user", nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)


class AccountAuditEvent(Base):
    __tablename__ = "account_audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    target_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PrivateDataset(Base):
    __tablename__ = "private_datasets"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    source_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    repeated_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TaskList(Base):
    __tablename__ = "task_lists"
    __table_args__ = (Index("ix_task_lists_owner", "owner_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class TaskListMember(Base):
    __tablename__ = "task_list_members"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'editor')", name="ck_task_list_members_role"),
        Index("ix_task_list_members_user", "user_id"),
    )

    list_id: Mapped[int] = mapped_column(ForeignKey("task_lists.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(10), nullable=False)


class Todo(Base):
    __tablename__ = "todos"
    __table_args__ = (
        Index("ix_todos_list", "list_id", "id"),
        Index("ix_todos_assignee", "list_id", "assignee_id"),
        Index("ix_todos_creator", "list_id", "creator_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("task_lists.id", ondelete="CASCADE"), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class TodoComment(Base):
    __tablename__ = "todo_comments"
    __table_args__ = (Index("ix_todo_comments_task", "todo_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    todo_id: Mapped[int] = mapped_column(ForeignKey("todos.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    body: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class Member(Base):
    __tablename__ = "members"

    member_number: Mapped[int] = mapped_column(Integer, primary_key=True)


class Item(Base):
    __tablename__ = "items"

    item_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_name: Mapped[str] = mapped_column(String, unique=True, nullable=False)


class BasketTransaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("member_number", "purchase_date"),
        CheckConstraint(
            "CASE WHEN purchase_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' "
            "THEN CAST(purchase_date AS DATE) IS NOT NULL ELSE FALSE END",
            name="ck_transactions_iso_date",
        ),
        Index("ix_transactions_member", "member_number"),
        Index("ix_transactions_date", "purchase_date"),
    )

    transaction_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    member_number: Mapped[int] = mapped_column(
        ForeignKey("members.member_number"), nullable=False
    )
    purchase_date: Mapped[str] = mapped_column(Text, nullable=False)


class BasketItem(Base):
    __tablename__ = "basket_items"
    __table_args__ = (
        CheckConstraint("quantity > 0"),
        Index("ix_basket_items_item", "item_id"),
    )

    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.transaction_id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[int] = mapped_column(ForeignKey("items.item_id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
