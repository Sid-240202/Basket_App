from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator


Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=3,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Username
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr
    is_active: bool
    created_at: datetime
    role: Literal["user", "admin"]


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class AccountAction(BaseModel):
    action: Literal["block", "unblock", "revoke_sessions", "grant_admin", "revoke_admin"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=240)]


class AccountAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    actor_id: int | None
    target_id: int | None
    action: str
    reason: str
    created_at: datetime


AuditAction = Literal[
    "block", "unblock", "revoke_sessions", "password_changed", "admin_granted",
    "admin_revoked", "login_failed", "basket_item_deleted",
]


class AccountOverview(BaseModel):
    active_analysts: int
    blocked_analysts: int
    moderation_actions_last_7_days: int


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class SummaryResponse(BaseModel):
    records: int
    members: int
    items: int
    baskets: int


class BasketRecordResponse(BaseModel):
    transaction_id: int
    member_number: int
    purchase_date: date
    item_id: int
    item_name: str
    quantity: int


class PurchaseCreate(BaseModel):
    member_number: int = Field(gt=0)
    purchase_date: date
    item_name: str = Field(min_length=1, max_length=200)
    quantity: int = Field(gt=0)

    @field_validator("item_name")
    @classmethod
    def item_name_must_not_be_blank(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Item description cannot be empty.")
        return cleaned


class PurchaseUpdate(BaseModel):
    quantity: int = Field(gt=0)


class ImportResponse(BaseModel):
    source_rows: int
    imported_rows: int
    rejected_rows: int
    repeated_rows: int
    summary: SummaryResponse
