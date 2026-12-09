"""Promote a registered account using the trusted database operator's CLI."""

import argparse

from .database import SessionLocal
from .repositories import UserRepository


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username", help="Registered account username")
    args = parser.parse_args()
    with SessionLocal() as db:
        users = UserRepository(db)
        users.serialize_moderation()
        account = users.get_by_identifier(args.username)
        target = users.lock(account.id) if account else None
        if target is None or not target.is_active:
            parser.error("Register an active account before granting administrator access.")
        if target.role == "admin":
            print("Account already has administrator access.")
            return
        target.role = "admin"
        users.record_account_change(target, "admin_granted", "Trusted operator promotion", None)
        print(f"Administrator access granted to {target.username}. Sign in again.")


if __name__ == "__main__":
    main()
