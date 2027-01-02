"""Provide seed campus e2e admin functionality and tests."""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# pylint: disable=wrong-import-position
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.auth_v2 import hash_password
from app.models.campus import Campus
from app.models.identity import User, UserRole, UserStatus
# pylint: enable=wrong-import-position


ROLE_NAMES = ("admin", "faculty", "staff", "student")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _validated_database_url() -> str:
    """Perform the validated database url operation."""
    if os.environ.get("APP_ENV") != "testing":
        raise RuntimeError("E2E seeding requires APP_ENV=testing.")
    if os.environ.get("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE") != "1":
        raise RuntimeError("E2E seeding requires explicit disposable-database opt-in.")

    raw_url = os.environ.get("CAMPUS_E2E_DATABASE_URL", "")
    run_id = os.environ.get("CAMPUS_E2E_RUN_ID", "")
    if not raw_url or not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise RuntimeError("E2E database identity is missing or invalid.")

    url = make_url(raw_url)
    if (
        url.drivername != "postgresql+asyncpg"
        or url.host not in LOOPBACK_HOSTS
        or url.database != f"campusloop_e2e_{run_id}"
        or os.environ.get("DATABASE_URL") != raw_url
    ):
        raise RuntimeError("Refusing to seed a database not created for this E2E run.")
    return raw_url


async def seed_roles() -> dict[str, object]:
    """Perform the seed roles operation."""
    database_url = _validated_database_url()
    run_id = os.environ["CAMPUS_E2E_RUN_ID"]
    credentials = {}
    for role in ROLE_NAMES:
        email = os.environ.get(f"CAMPUS_E2E_{role.upper()}_EMAIL", "").strip().lower()
        password = os.environ.get(f"CAMPUS_E2E_{role.upper()}_PASSWORD", "")
        if email != f"{role}-{run_id}@example.com" or len(password) < 32:
            raise RuntimeError(
                f"Synthetic E2E {role} credentials are missing or invalid."
            )
        credentials[role] = (email, password)

    engine = create_async_engine(database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            existing_campus = await session.scalar(
                select(Campus.id).where(Campus.code == "E2E-TEST")
            )
            existing_users = await session.scalar(
                select(User.id).where(
                    User.email.in_([email for email, _ in credentials.values()])
                )
            )
            if existing_campus is not None or existing_users is not None:
                raise RuntimeError(
                    "Fresh E2E database unexpectedly contains test records."
                )

            campus = Campus(
                name="E2E Test Campus",
                code="E2E-TEST",
                address_line1="1 Test Road",
                city="Test City",
                state="Test State",
                postal_code="100001",
                country="Testland",
                is_active=True,
            )
            session.add(campus)
            await session.flush()

            role_by_name = {
                "admin": UserRole.ADMIN,
                "faculty": UserRole.FACULTY,
                "staff": UserRole.STAFF,
                "student": UserRole.STUDENT,
            }
            users = {}
            for name, role in role_by_name.items():
                email, password = credentials[name]
                user = User(
                    email=email,
                    password_hash=hash_password(password),
                    display_name=f"E2E {name.title()}",
                    role=role,
                    status=UserStatus.ACTIVE,
                    email_verified=True,
                    campus_id=campus.id,
                )
                session.add(user)
                users[name] = user

            await session.commit()
            return {
                "campus_id": str(campus.id),
                "accounts": {
                    name: {
                        "id": str(user.id),
                        "role": user.role.value,
                        "campus_id": str(user.campus_id),
                    }
                    for name, user in users.items()
                },
            }
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import asyncio

    if os.environ.get("CAMPUS_E2E_SEED_ALL_ROLES") != "1":
        raise SystemExit("Use the disposable Playwright E2E runner to seed accounts.")
    asyncio.run(seed_roles())
