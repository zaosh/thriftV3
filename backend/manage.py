#!/usr/bin/env python
"""
ThriftOS management commands. Run without the FastAPI app or prior auth.

Usage:
    python manage.py create_superuser --username admin --password <pw>
    python manage.py change_password  --username admin --password <new_pw>
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))


async def create_superuser(db, username: str, password: str):
    """
    Create a superadmin user in the given session.

    Does NOT commit — caller is responsible for committing.
    Raises ValueError if the username already exists.
    """
    from sqlalchemy import select
    from auth import hash_password
    from models.user import User, UserRole

    result = await db.execute(select(User).where(User.username == username))
    if result.scalar_one_or_none() is not None:
        raise ValueError(f"User '{username}' already exists")

    user = User(
        username=username,
        password_hash=hash_password(password),
        role=UserRole.superadmin,
        is_active=True,
    )
    db.add(user)
    return user


async def change_password(db, username: str, password: str):
    """
    Reset an existing user's password. Does NOT commit — caller commits.
    Raises ValueError if the user does not exist.
    """
    from sqlalchemy import select
    from auth import hash_password
    from models.user import User

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is None:
        raise ValueError(f"User '{username}' not found")

    user.password_hash = hash_password(password)
    return user


async def _run_change_password(username: str, password: str) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
    from config import settings

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with factory() as session:
            user = await change_password(session, username, password)
            await session.commit()
            print(f"Password updated for '{user.username}' (id={user.id}).")
    except ValueError as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    finally:
        await engine.dispose()


async def _run_create_superuser(username: str, password: str) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
    from config import settings

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with factory() as session:
            user = await create_superuser(session, username, password)
            await session.commit()
            await session.refresh(user)
            print(f"Superadmin '{user.username}' created (id={user.id}).")
    except ValueError as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="ThriftOS management commands")
    sub = parser.add_subparsers(dest="command")

    cs = sub.add_parser("create_superuser", help="Create a superadmin user")
    cs.add_argument("--username", required=True)
    cs.add_argument("--password", required=True)

    cp = sub.add_parser("change_password", help="Reset an existing user's password")
    cp.add_argument("--username", required=True)
    cp.add_argument("--password", required=True)

    args = parser.parse_args()

    if args.command == "create_superuser":
        if len(args.password) < 8:
            print("Error: password must be at least 8 characters")
            sys.exit(1)
        asyncio.run(_run_create_superuser(args.username, args.password))
    elif args.command == "change_password":
        if len(args.password) < 8:
            print("Error: password must be at least 8 characters")
            sys.exit(1)
        asyncio.run(_run_change_password(args.username, args.password))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
