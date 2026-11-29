"""Operator CLI. The ONLY way to grant or revoke admin rights (never via the web app).

    uv run python -m app.cli admin grant someone@example.com
    uv run python -m app.cli admin revoke someone@example.com
    uv run python -m app.cli admin list

Whoever can run this has shell + database access already; that is the trust boundary.
Every change is written to audit_logs (`cli.admin_granted` / `cli.admin_revoked`).
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.models  # noqa: F401  (register every model for FK resolution)
from app.core.config import get_settings
from app.core.db import Database
from app.modules.audit import service as audit
from app.modules.auth.models import UserSession
from app.modules.users.models import User


class CLIError(Exception):
    pass


async def set_admin(db: AsyncSession, email: str, *, grant: bool, operator: str) -> User:
    user = await db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise CLIError(f"No account with email {email!r}. The person must register first.")
    if grant and not user.is_active:
        raise CLIError("That account is suspended; reactivate it before granting admin.")
    new_role = "admin" if grant else "user"
    if user.role == new_role:
        raise CLIError(f"{user.email} is already {'an admin' if grant else 'not an admin'}.")
    user.role = new_role
    # Force a fresh sign-in so the new role is picked up everywhere (and old sessions end).
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=UserSession.last_seen_at)
    )
    audit.record(
        db,
        "cli.admin_granted" if grant else "cli.admin_revoked",
        user_id=None,
        target_user_id=str(user.id),
        operator=operator,
    )
    await db.commit()
    return user


async def list_admins(db: AsyncSession) -> list[User]:
    return list((await db.scalars(select(User).where(User.role == "admin"))).all())


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="group", required=True)
    admin = sub.add_parser("admin", help="Manage admin accounts")
    admin_sub = admin.add_subparsers(dest="action", required=True)
    for action in ("grant", "revoke"):
        p = admin_sub.add_parser(action)
        p.add_argument("email")
        p.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    admin_sub.add_parser("list")
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    db = Database(get_settings().database_url)
    try:
        async with db.session_factory() as session:
            if args.action == "list":
                for u in await list_admins(session):
                    print(f"{u.email}\t{u.display_name}\tactive={u.is_active}")
                return 0
            try:
                user = await set_admin(
                    session, args.email, grant=args.action == "grant", operator=getpass.getuser()
                )
            except CLIError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            print(f"OK: {user.email} is now role={user.role}. Their sessions were signed out.")
            return 0
    finally:
        await db.dispose()


def main(argv: list[str]) -> int:
    args = parse(argv)
    if args.action in ("grant", "revoke") and not args.yes:
        verb = "GRANT admin rights to" if args.action == "grant" else "REVOKE admin from"
        if input(f"{verb} {args.email}? Type 'yes' to continue: ").strip() != "yes":
            print("Cancelled.")
            return 1
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
