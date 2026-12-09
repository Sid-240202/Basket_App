import os
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash


ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = 30
_password_hash = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = _password_hash.hash("not-a-real-account-password")


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _password_hash.verify(password, password_hash)


def verify_unknown_account_password(password: str) -> None:
    _password_hash.verify(password, _DUMMY_PASSWORD_HASH)


def create_access_token(user_id: int, session_version: int) -> str:
    secret_key = os.getenv("PAI_SECRET_KEY")
    if not secret_key or len(secret_key) < 32:
        raise RuntimeError(
            "Set PAI_SECRET_KEY to a secret of at least 32 characters before using authentication."
        )
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "version": session_version,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_MINUTES),
    }
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    secret_key = os.getenv("PAI_SECRET_KEY")
    if not secret_key or len(secret_key) < 32:
        raise RuntimeError(
            "Set PAI_SECRET_KEY to a secret of at least 32 characters before using authentication."
        )
    return jwt.decode(token, secret_key, algorithms=[ALGORITHM])
