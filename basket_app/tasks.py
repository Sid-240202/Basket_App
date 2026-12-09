from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from .auth import get_current_user
from .database import get_db
from .models import User
from .schemas import Username
from .task_service import TaskFilter, TaskService


router = APIRouter(prefix="/api/task-lists", tags=["shared tasks"])


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListCreate(TaskRequest):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$")]


class MemberAccess(TaskRequest):
    username: Username
    role: Literal["editor", "viewer"]


class TaskEdit(TaskRequest):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$")]
    assignee_id: int | None = Field(default=None, gt=0)
    completed: bool = False


class CommentCreate(TaskRequest):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\x00]+$")]


def task_service(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> TaskService:
    return TaskService(db, user)


Service = Annotated[TaskService, Depends(task_service)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("")
def list_workspaces(service: Service) -> list[dict]:
    return service.lists()


@router.post("", status_code=201)
def create_list(payload: ListCreate, service: Service) -> dict:
    return service.create_list(payload.name)


@router.get("/{list_id}")
def list_detail(list_id: int, service: Service, scope: TaskFilter = "all",
                offset: Offset = 0, limit: Limit = 20) -> dict:
    return service.list_detail(list_id, scope, offset, limit)


@router.put("/{list_id}/members", status_code=204)
def invite_or_change_access(list_id: int, payload: MemberAccess, service: Service) -> Response:
    service.set_member(list_id, payload.username, payload.role)
    return Response(status_code=204)


@router.delete("/{list_id}/members/{user_id}", status_code=204)
def remove_member(list_id: int, user_id: int, service: Service) -> Response:
    service.remove_member(list_id, user_id)
    return Response(status_code=204)


@router.post("/{list_id}/tasks", status_code=201)
def create_task(list_id: int, payload: TaskEdit, service: Service) -> dict[str, int]:
    return {"id": service.save_task(list_id, payload.title, payload.assignee_id, payload.completed)}


@router.put("/{list_id}/tasks/{task_id}")
def edit_task(list_id: int, task_id: int, payload: TaskEdit, service: Service) -> dict[str, int]:
    return {"id": service.save_task(list_id, payload.title, payload.assignee_id, payload.completed, task_id)}


@router.delete("/{list_id}/tasks/{task_id}", status_code=204)
def delete_task(list_id: int, task_id: int, service: Service) -> Response:
    service.delete_task(list_id, task_id)
    return Response(status_code=204)


@router.get("/{list_id}/tasks/{task_id}/comments")
def list_comments(list_id: int, task_id: int, service: Service, offset: Offset = 0, limit: Limit = 20) -> dict:
    return service.comments(list_id, task_id, offset, limit)


@router.post("/{list_id}/tasks/{task_id}/comments", status_code=201)
def add_comment(list_id: int, task_id: int, payload: CommentCreate, service: Service) -> dict[str, int]:
    return {"id": service.add_comment(list_id, task_id, payload.body)}
