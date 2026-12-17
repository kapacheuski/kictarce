"""Command line user management for KicTarce.

Usage inside the Docker container:
    docker compose exec kictarce python -m app.auth_cli list-users

Locally:
    cd backend && ../.venv/bin/python -m app.auth_cli list-users
"""

from __future__ import annotations

import argparse
import getpass
import sys

from .auth import (
    AuthError,
    AuthStore,
    hash_password,
    validate_role,
)
from .config import load_settings, resolve_auth_db


def _read_password(provided: str | None, *, confirm: bool = True) -> str:
    if provided:
        return provided
    if not sys.stdin.isatty():
        raise AuthError("Password is required; pass --password when not running interactively")
    first = getpass.getpass("Password: ")
    if confirm:
        second = getpass.getpass("Repeat password: ")
        if first != second:
            raise AuthError("Passwords do not match")
    return first


def _store() -> AuthStore:
    settings = load_settings()
    store = AuthStore(resolve_auth_db(settings), session_days=settings.session_days)
    store.init()
    return store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.auth_cli", description="Manage KicTarce users")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-users", help="List all users")

    add = sub.add_parser("add-user", help="Create a new user")
    add.add_argument("username")
    add.add_argument("--password", help="Password (prompted if omitted)")
    add.add_argument("--role", choices=["admin", "viewer"], default="viewer")
    add.add_argument("--display-name", default="")

    passwd = sub.add_parser("set-password", help="Reset a user's password")
    passwd.add_argument("username")
    passwd.add_argument("--password", help="New password (prompted if omitted)")

    role = sub.add_parser("set-role", help="Change a user's role")
    role.add_argument("username")
    role.add_argument("role", choices=["admin", "viewer"])

    for name, help_text in (("disable-user", "Disable a user"), ("enable-user", "Enable a user")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("username")

    delete = sub.add_parser("delete-user", help="Delete a user")
    delete.add_argument("username")

    hp = sub.add_parser("hash-password", help="Print a scrypt hash for KICTARCE_ADMIN_PASSWORD_HASH")
    hp.add_argument("--password", help="Password (prompted if omitted)")

    args = parser.parse_args(argv)

    try:
        if args.command == "hash-password":
            password = _read_password(args.password, confirm=True)
            print(hash_password(password))
            return 0

        store = _store()

        if args.command == "list-users":
            users = store.list_users()
            if not users:
                print("No users.")
                return 0
            print(f"{'ID':<5} {'USERNAME':<24} {'ROLE':<8} {'STATUS':<9} DISPLAY NAME")
            for u in users:
                status = "disabled" if u["disabled"] else "active"
                print(f"{u['id']:<5} {u['username']:<24} {u['role']:<8} {status:<9} {u['displayName']}")
            return 0

        if args.command == "add-user":
            password = _read_password(args.password, confirm=True)
            user = store.create_user(
                args.username,
                password,
                role=validate_role(args.role),
                display_name=args.display_name,
            )
            print(f"Created {user['role']} user '{user['username']}' (id {user['id']})")
            return 0

        user = store.get_user_by_username(args.username)
        if user is None:
            raise AuthError(f"User '{args.username}' not found")

        if args.command == "set-password":
            password = _read_password(args.password, confirm=True)
            store.update_user(user["id"], password=password)
            print(f"Password updated for '{user['username']}'")
            return 0

        if args.command == "set-role":
            updated = store.update_user(user["id"], role=args.role)
            print(f"Role for '{updated['username']}' is now '{updated['role']}'")
            return 0

        if args.command in ("disable-user", "enable-user"):
            updated = store.update_user(user["id"], disabled=args.command == "disable-user")
            print(f"User '{updated['username']}' is {'disabled' if updated['disabled'] else 'enabled'}")
            return 0

        if args.command == "delete-user":
            store.delete_user(user["id"])
            print(f"Deleted user '{user['username']}'")
            return 0

    except AuthError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
