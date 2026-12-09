import re
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session, aliased

from .models import TaskList, TaskListMember, Todo, TodoComment, User


ListRole = Literal["owner", "editor", "viewer", "reviewer"]
TaskFilter = Literal["all", "assigned", "created"]
MENTION = re.compile(r"(?<![\w@-])@([A-Za-z0-9_-]{3,64})(?![\w-])")


class TaskService:
    """Enforce access to shared tasks independently of the browser."""

    def __init__(self, db: Session, user: User) -> None:
        self.db = db
        self.user = user

    def _access(self, list_id: int, *, write: bool = False) -> tuple[TaskList, ListRole]:
        statement = select(TaskList).where(TaskList.id == list_id)
        if write:
            # Role changes and task mutations on a list use the same lock.
            statement = statement.with_for_update()
        task_list = self.db.scalar(statement)
        if task_list is not None:
            if task_list.owner_id == self.user.id:
                return task_list, "owner"
            member = self.db.get(TaskListMember, (list_id, self.user.id))
            if member:
                return task_list, member.role
            if self.user.role == "admin":
                return task_list, "reviewer"
        raise HTTPException(404, "Task list not found.")

    def _require(self, list_id: int, *allowed: ListRole) -> TaskList:
        task_list, role = self._access(list_id, write=True)
        if role not in allowed:
            raise HTTPException(403, "Your list role does not allow that action.")
        return task_list

    def lists(self) -> list[dict]:
        membership = TaskListMember
        statement = select(TaskList, membership.role).outerjoin(
            membership, (membership.list_id == TaskList.id) & (membership.user_id == self.user.id)
        ).order_by(TaskList.id.desc())
        if self.user.role != "admin":
            statement = statement.where((TaskList.owner_id == self.user.id) | membership.user_id.is_not(None))
        return [self._list_summary(task_list, "owner" if task_list.owner_id == self.user.id else role or "reviewer")
                for task_list, role in self.db.execute(statement)]

    @staticmethod
    def _list_summary(task_list: TaskList, role: ListRole) -> dict:
        return {"id": task_list.id, "name": task_list.name, "role": role}

    def create_list(self, name: str) -> dict:
        task_list = TaskList(name=name, owner_id=self.user.id)
        self.db.add(task_list)
        self.db.commit()
        return self._list_summary(task_list, "owner")

    def _participants(self, task_list: TaskList) -> list[dict]:
        member = TaskListMember
        statement = select(User.id, User.username, User.is_active, member.role).outerjoin(
            member, (member.user_id == User.id) & (member.list_id == task_list.id)
        ).where((User.id == task_list.owner_id) | member.user_id.is_not(None)).order_by(User.username)
        return [{"id": identifier, "username": username, "active": active, "role": role or "owner"}
                for identifier, username, active, role in self.db.execute(statement)]

    def list_detail(self, list_id: int, scope: TaskFilter, offset: int, limit: int) -> dict:
        task_list, role = self._access(list_id)
        creator, assignee = aliased(User), aliased(User)
        statement = (
            select(Todo, creator.username, assignee.username)
            .join(creator, Todo.creator_id == creator.id)
            .outerjoin(assignee, Todo.assignee_id == assignee.id)
            .where(Todo.list_id == list_id)
            .order_by(Todo.id.desc()).offset(offset).limit(limit + 1)
        )
        if scope == "assigned":
            statement = statement.where(Todo.assignee_id == self.user.id)
        if scope == "created":
            statement = statement.where(Todo.creator_id == self.user.id)
        records = self.db.execute(statement).all()
        return self._list_summary(task_list, role) | {
            "members": self._participants(task_list),
            "tasks": [{"id": todo.id, "title": todo.title, "completed": todo.completed,
                       "assignee_id": todo.assignee_id, "assignee": assigned, "creator": created}
                      for todo, created, assigned in records[:limit]],
            "has_more": len(records) > limit,
        }

    def set_member(self, list_id: int, username: str, role: Literal["viewer", "editor"]) -> None:
        task_list = self._require(list_id, "owner")
        invitee = self.db.scalar(select(User).where(User.username == username.lower(), User.is_active.is_(True)))
        if invitee is None:
            raise HTTPException(404, "No active account has that username.")
        if invitee.id == task_list.owner_id:
            raise HTTPException(409, "The list owner already has access.")
        member = self.db.get(TaskListMember, (list_id, invitee.id))
        if member is None:
            self.db.add(TaskListMember(list_id=list_id, user_id=invitee.id, role=role))
        else:
            member.role = role
        self.db.commit()

    def remove_member(self, list_id: int, user_id: int) -> None:
        self._require(list_id, "owner")
        member = self.db.get(TaskListMember, (list_id, user_id))
        if member is None:
            raise HTTPException(404, "List member not found.")
        self.db.execute(
            update(Todo).where(Todo.list_id == list_id, Todo.assignee_id == user_id).values(assignee_id=None)
        )
        self.db.delete(member)
        self.db.commit()

    def _task(self, list_id: int, task_id: int) -> Todo:
        task = self.db.scalar(select(Todo).where(Todo.list_id == list_id, Todo.id == task_id))
        if task is None:
            raise HTTPException(404, "Task not found.")
        return task

    def save_task(self, list_id: int, title: str, assignee_id: int | None, completed: bool,
                  task_id: int | None = None) -> int:
        task_list = self._require(list_id, "owner", "editor")
        task = self._task(list_id, task_id) if task_id is not None else None
        if assignee_id is not None and (task is None or task.assignee_id != assignee_id):
            if not any(member["id"] == assignee_id and member["active"] for member in self._participants(task_list)):
                raise HTTPException(422, "Choose an active member of this list as the assignee.")
        if task is None:
            task = Todo(list_id=list_id, creator_id=self.user.id)
            self.db.add(task)
        task.title, task.assignee_id, task.completed = title, assignee_id, completed
        self.db.commit()
        return task.id

    def delete_task(self, list_id: int, task_id: int) -> None:
        self._require(list_id, "owner", "editor")
        self.db.delete(self._task(list_id, task_id))
        self.db.commit()

    def comments(self, list_id: int, task_id: int, offset: int, limit: int) -> dict:
        self._access(list_id)
        self._task(list_id, task_id)
        statement = (select(TodoComment, User.username).join(User, User.id == TodoComment.author_id)
                     .where(TodoComment.todo_id == task_id).order_by(TodoComment.id.desc())
                     .offset(offset).limit(limit + 1))
        comments = self.db.execute(statement).all()
        return {
            "comments": [{"id": comment.id, "author": username, "body": comment.body, "created_at": comment.created_at}
                         for comment, username in comments[:limit]],
            "has_more": len(comments) > limit,
        }

    def add_comment(self, list_id: int, task_id: int, body: str) -> int:
        task_list = self._require(list_id, "owner", "editor", "reviewer")
        self._task(list_id, task_id)
        mentions = {name.lower() for name in MENTION.findall(body)}
        if mentions:
            active_names = {member["username"].lower() for member in self._participants(task_list) if member["active"]}
            if not mentions <= active_names:
                raise HTTPException(422, "Mention active list members by their username.")
        comment = TodoComment(todo_id=task_id, author_id=self.user.id, body=body)
        self.db.add(comment)
        self.db.commit()
        return comment.id
