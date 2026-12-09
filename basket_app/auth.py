import logging

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import ALLOW_REGISTRATION
from .database import get_db
from .models import User
from .repositories import UserRepository
from .schemas import (
    AccountAction, AccountAuditResponse, AccountOverview, AuditAction, PasswordChange,
    TokenResponse, UserCreate, UserResponse,
)
from .security import (
    ACCESS_TOKEN_MINUTES,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
    verify_unknown_account_password,
)


auth_router = APIRouter(prefix="/auth", tags=["authentication"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
logger = logging.getLogger("uvicorn.error")


@auth_router.get("/options")
def registration_options() -> dict[str, bool]:
    return {"allow_registration": ALLOW_REGISTRATION}


@auth_router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    if not ALLOW_REGISTRATION:
        raise HTTPException(status_code=403, detail="Account registration is closed.")
    users = UserRepository(db)
    if users.get_by_username_or_email(payload.username, str(payload.email)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That username or email is already registered.",
        )
    try:
        return users.create(
            username=payload.username,
            email=str(payload.email),
            password_hash=hash_password(payload.password),
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That username or email is already registered.",
        ) from exc


@auth_router.post("/login", response_model=TokenResponse)
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> TokenResponse:
    users = UserRepository(db)
    user = users.get_by_identifier(form.username)
    if user is None:
        verify_unknown_account_password(form.password)
        logger.info("Sign-in rejected for an unknown account")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username/email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    password_is_valid = verify_password(form.password, user.password_hash)
    if not password_is_valid or not user.is_active:
        users.record_login_failure(user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username/email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(
        access_token=create_access_token(user.id, user.session_version),
        expires_in=ACCESS_TOKEN_MINUTES * 60,
    )


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = decode_access_token(token)
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise ValueError("Token subject is missing.")
        user_id = int(subject)
        token_version = payload.get("version", 0)
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active or token_version != user.session_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


@auth_router.get("/me", response_model=UserResponse)
def get_profile(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@auth_router.put("/me/password", status_code=204)
def change_password(
    payload: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    users = UserRepository(db)
    version = current_user.session_version
    account = users.lock(current_user.id)
    if account is None or not account.is_active or account.session_version != version:
        raise HTTPException(status_code=401, detail="Sign in again to change your password.")
    if not verify_password(payload.current_password, account.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="Choose a different password.")
    account.password_hash = hash_password(payload.new_password)
    users.record_account_change(account, "password_changed", "Self-service password change", account.id)
    return Response(status_code=204)


@auth_router.get("/admin/users", response_model=list[UserResponse], dependencies=[Depends(require_admin)])
def list_accounts(
    search: str = Query(default="", max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[User]:
    return UserRepository(db).accounts(search, limit, offset)


@auth_router.get("/admin/overview", response_model=AccountOverview, dependencies=[Depends(require_admin)])
def account_overview(db: Session = Depends(get_db)) -> dict[str, int]:
    return UserRepository(db).account_overview()


@auth_router.get("/admin/audit", response_model=list[AccountAuditResponse], dependencies=[Depends(require_admin)])
def list_account_audit(
    target_id: int | None = Query(default=None, gt=0),
    action: AuditAction | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return UserRepository(db).audit_events(limit, target_id=target_id, action=action)


@auth_router.post("/admin/users/{user_id}/actions", response_model=UserResponse)
def moderate_account(
    user_id: int,
    payload: AccountAction,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    users = UserRepository(db)
    actor_id, actor_version = admin.id, admin.session_version
    users.serialize_moderation()
    actor = users.lock(actor_id)
    if actor is None or not actor.is_active or actor.role != "admin" or actor.session_version != actor_version:
        raise HTTPException(status_code=403, detail="Administrator access required.")
    if user_id == actor_id:
        raise HTTPException(status_code=403, detail="You cannot moderate your own account.")
    target = users.lock(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if target.role == "admin" and payload.action == "revoke_admin":
        target.role = "user"
        users.record_account_change(target, "admin_revoked", payload.reason, actor_id)
        return target
    if target.role != "user":
        raise HTTPException(status_code=403, detail="Only analyst accounts can be moderated here.")
    if payload.action == "revoke_admin":
        raise HTTPException(status_code=409, detail="The account is already an analyst.")
    audit_action = payload.action
    if payload.action == "grant_admin":
        if not target.is_active:
            raise HTTPException(status_code=409, detail="Only active analysts can be granted administrator access.")
        target.role = "admin"
        audit_action = "admin_granted"
    elif payload.action != "revoke_sessions":
        next_status = payload.action == "unblock"
        if next_status == target.is_active:
            raise HTTPException(status_code=409, detail="Account already has that status.")
        target.is_active = next_status
    users.record_account_change(target, audit_action, payload.reason, actor_id)
    return target
