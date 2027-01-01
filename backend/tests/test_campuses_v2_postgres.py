"""Provide test campuses v2 postgres functionality and tests."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.auth_v2 import create_access_token
from app.core.config import settings
from app.database.session import get_db
from app.main import app
from app.models.campus import Campus
from app.models.identity import AuthSession, User, UserRole, UserStatus
from app.modules.campuses.postgres_service import PostgresCampusService


RUN_POSTGRES_TESTS = os.environ.get("RUN_POSTGRES_MODEL_TESTS") == "1"
DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:55435/campusloop_test",
)
pytestmark = pytest.mark.skipif(
    not RUN_POSTGRES_TESTS,
    reason="Set RUN_POSTGRES_MODEL_TESTS=1 with a disposable PostgreSQL database.",
)

CAMPUS_PAYLOAD = {
    "name": "North Campus",
    "code": "NORTH-01",
    "description": "North campus test fixture",
    "address": {
        "address_line1": "10 University Road",
        "address_line2": "Block A",
        "city": "Test City",
        "state": "Test State",
        "postal_code": "100001",
        "country": "Testland",
    },
    "contact_email": "north@example.com",
    "contact_phone": "+12345678901",
}


def _campus(code: str, name: str) -> Campus:
    """Perform the campus operation."""
    return Campus(
        name=name,
        code=code,
        address_line1="10 University Road",
        city="Test City",
        state="Test State",
        postal_code="100001",
        country="Testland",
        is_active=True,
    )


@pytest.fixture(scope="module", name="db_engine")
def _db_engine_fixture():
    """Perform the db engine operation."""
    original = (
        settings.AUTH_V2_ACCESS_TOKEN_SECRET,
        settings.AUTH_V2_REFRESH_TOKEN_SECRET,
        settings.AUTH_V2_PASSWORD_RESET_SECRET,
        settings.AUTH_V2_ISSUER,
        settings.AUTH_V2_AUDIENCE,
    )
    settings.AUTH_V2_ACCESS_TOKEN_SECRET = "phase5-access-secret-" + ("a" * 32)
    settings.AUTH_V2_REFRESH_TOKEN_SECRET = "phase5-refresh-secret-" + ("b" * 32)
    settings.AUTH_V2_PASSWORD_RESET_SECRET = "phase5-reset-secret-" + ("c" * 32)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    yield engine
    asyncio.run(engine.dispose())
    (
        settings.AUTH_V2_ACCESS_TOKEN_SECRET,
        settings.AUTH_V2_REFRESH_TOKEN_SECRET,
        settings.AUTH_V2_PASSWORD_RESET_SECRET,
        settings.AUTH_V2_ISSUER,
        settings.AUTH_V2_AUDIENCE,
    ) = original


@pytest.fixture(scope="module", name="campus_client")
def _campus_client_fixture(db_engine):
    """Perform the campus client operation."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False)

    async def override_db():
        """Perform the override db operation."""
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture(name="seeded")
def _seeded_fixture(db_engine, campus_client):
    """Perform the seeded operation."""
    del campus_client

    async def setup():
        """Perform the setup operation."""
        async with db_engine.begin() as connection:
            await connection.execute(text("TRUNCATE TABLE campuses CASCADE"))
            await connection.execute(text("TRUNCATE TABLE users CASCADE"))
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            campus_a = _campus("NORTH-01", "North Campus")
            campus_b = _campus("SOUTH-01", "South Campus")
            admin = User(
                email=f"admin-{uuid4().hex}@example.com",
                password_hash="unused-test-hash",
                display_name="Campus Admin",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
            )
            student_a = User(
                email=f"student-a-{uuid4().hex}@example.com",
                password_hash="unused-test-hash",
                display_name="Student A",
                role=UserRole.STUDENT,
                status=UserStatus.ACTIVE,
            )
            student_b = User(
                email=f"student-b-{uuid4().hex}@example.com",
                password_hash="unused-test-hash",
                display_name="Student B",
                role=UserRole.STUDENT,
                status=UserStatus.ACTIVE,
            )
            faculty = User(
                email=f"faculty-{uuid4().hex}@example.com",
                password_hash="unused-test-hash",
                display_name="Campus Faculty",
                role=UserRole.FACULTY,
                status=UserStatus.ACTIVE,
            )
            session.add_all([campus_a, campus_b, admin, student_a, student_b, faculty])
            await session.flush()
            student_a.campus_id = campus_a.id
            faculty.campus_id = campus_a.id
            admin_access: str | None = None
            student_a_access: str | None = None
            student_b_access: str | None = None
            faculty_access: str | None = None
            for user in (admin, student_a, student_b, faculty):
                auth_session = AuthSession(
                    user_id=user.id,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                )
                session.add(auth_session)
                await session.flush()
                user_token = create_access_token(
                    user.id,
                    user.role.value,
                    auth_session.id,
                    settings,
                )
                if user is admin:
                    admin_access = user_token
                elif user is student_a:
                    student_a_access = user_token
                elif user is student_b:
                    student_b_access = user_token
                else:
                    faculty_access = user_token
            await session.commit()
            assert admin_access is not None
            assert student_a_access is not None
            assert student_b_access is not None
            assert faculty_access is not None
            return {
                "campus_a": campus_a,
                "campus_b": campus_b,
                "admin": admin,
                "student_a": student_a,
                "student_b": student_b,
                "admin_token": admin_access,
                "student_a_token": student_a_access,
                "student_b_token": student_b_access,
                "faculty_token": faculty_access,
            }

    return asyncio.run(setup())


def _auth(token: str) -> dict[str, str]:
    """Perform the auth operation."""
    return {"Authorization": f"Bearer {token}"}


def test_admin_campus_crud_and_duplicate_code(campus_client, seeded):
    """Verify admin campus crud and duplicate code."""
    admin = _auth(seeded["admin_token"])
    create_payload = {**CAMPUS_PAYLOAD, "code": "CENTRAL-01"}
    created = campus_client.post(
        "/api/v1/auth-v2/campuses", json=create_payload, headers=admin
    )
    assert created.status_code == 201, created.text
    assert created.json()["code"] == "CENTRAL-01"
    assert created.json()["address"]["city"] == "Test City"

    duplicate = campus_client.post(
        "/api/v1/auth-v2/campuses", json=create_payload, headers=admin
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "CAMPUS_CODE_ALREADY_EXISTS"

    campus_id = created.json()["id"]
    updated = campus_client.patch(
        f"/api/v1/auth-v2/campuses/{campus_id}",
        json={"name": "North Campus Updated", "is_active": False},
        headers=admin,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "North Campus Updated"
    assert updated.json()["is_active"] is False


def test_invalid_campus_data_returns_validation_error(campus_client, seeded):
    """Verify invalid campus data returns validation error."""
    invalid_payload = {**CAMPUS_PAYLOAD, "code": "NOT/VALID"}
    response = campus_client.post(
        "/api/v1/auth-v2/campuses",
        json=invalid_payload,
        headers=_auth(seeded["admin_token"]),
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_admin_member_search_assignment_and_history(campus_client, seeded):
    """Verify admin member search assignment and history."""
    admin = _auth(seeded["admin_token"])
    members = campus_client.get(
        "/api/v1/auth-v2/campuses/members",
        params={"role": "STUDENT", "unassigned": "true"},
        headers=admin,
    )
    assert members.status_code == 200
    target = next(
        user for user in members.json() if user["email"] == seeded["student_b"].email
    )
    result = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_b'].id}/members/{target['uid']}",
        headers=admin,
    )
    assert result.status_code == 200
    assert result.json() == {
        "uid": target["uid"],
        "campus_id": str(seeded["campus_b"].id),
        "campus_name": "South Campus",
    }

    history = campus_client.get(
        f"/api/v1/auth-v2/campuses/members/{target['uid']}/assignments",
        headers=admin,
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["previous_campus_id"] is None
    assert history.json()[0]["campus_id"] == str(seeded["campus_b"].id)

    repeat = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_b'].id}/members/{target['uid']}",
        headers=admin,
    )
    assert repeat.status_code == 200
    history_again = campus_client.get(
        f"/api/v1/auth-v2/campuses/members/{target['uid']}/assignments",
        headers=admin,
    )
    assert len(history_again.json()) == 1


def test_student_campus_list_and_detail_are_scoped(campus_client, seeded):
    """Verify student campus list and detail are scoped."""
    student = _auth(seeded["student_a_token"])
    campuses = campus_client.get("/api/v1/auth-v2/campuses", headers=student)
    assert campuses.status_code == 200
    assert [campus["id"] for campus in campuses.json()] == [str(seeded["campus_a"].id)]

    own = campus_client.get(
        f"/api/v1/auth-v2/campuses/{seeded['campus_a'].id}",
        headers=student,
    )
    other = campus_client.get(
        f"/api/v1/auth-v2/campuses/{seeded['campus_b'].id}",
        headers=student,
    )
    assert own.status_code == 200
    assert other.status_code == 404

    unassigned = campus_client.get(
        "/api/v1/auth-v2/campuses",
        headers=_auth(seeded["student_b_token"]),
    )
    assert unassigned.status_code == 200
    assert unassigned.json() == []

    faculty = campus_client.get(
        "/api/v1/auth-v2/campuses", headers=_auth(seeded["faculty_token"])
    )
    assert faculty.status_code == 200
    assert [campus["id"] for campus in faculty.json()] == [str(seeded["campus_a"].id)]


def test_invalid_campus_cursor_returns_400(campus_client, seeded):
    """Verify invalid campus cursor returns 400."""
    response = campus_client.get(
        "/api/v1/auth-v2/campuses?start_after=not-a-uuid",
        headers=_auth(seeded["admin_token"]),
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_PAGINATION_CURSOR"


def test_authz_missing_token_student_admin_and_self_assignment(campus_client, seeded):
    """Verify authz missing token student admin and self assignment."""
    assert campus_client.get("/api/v1/auth-v2/campuses").status_code == 401

    create_denied = campus_client.post(
        "/api/v1/auth-v2/campuses",
        json=CAMPUS_PAYLOAD,
        headers=_auth(seeded["student_a_token"]),
    )
    assert create_denied.status_code == 403

    assign_denied = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_a'].id}/members/{seeded['student_b'].id}",
        headers=_auth(seeded["student_a_token"]),
    )
    assert assign_denied.status_code == 403

    self_assign = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_a'].id}/members/{seeded['admin'].id}",
        headers=_auth(seeded["admin_token"]),
    )
    assert self_assign.status_code == 403
    assert self_assign.json()["detail"]["code"] == "SELF_CAMPUS_ASSIGNMENT"


def test_invalid_uuid_and_inactive_assignment_are_safe(
    campus_client, seeded, db_engine
):
    """Verify invalid uuid and inactive assignment are safe."""
    admin = _auth(seeded["admin_token"])
    invalid = campus_client.get("/api/v1/auth-v2/campuses/not-a-uuid", headers=admin)
    assert invalid.status_code == 404

    async def deactivate():
        """Perform the deactivate operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            campus = await session.get(Campus, seeded["campus_b"].id)
            campus.is_active = False
            await session.commit()

    asyncio.run(deactivate())
    response = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_b'].id}/members/{seeded['student_b'].id}",
        headers=admin,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "CAMPUS_INACTIVE"


def test_assignment_transaction_rolls_back_on_audit_foreign_key_failure(
    db_engine, seeded
):
    """Verify assignment transaction rolls back on audit foreign key failure."""

    async def exercise():
        """Perform the exercise operation."""
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            campus = await session.get(Campus, seeded["campus_b"].id)
            target = await session.get(User, seeded["student_b"].id)
            invalid_actor = User(
                id=uuid4(),
                email=f"missing-actor-{uuid4().hex}@example.com",
                password_hash="unused",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
            )
            service = PostgresCampusService(session)
            with pytest.raises(IntegrityError):
                await service.repository.assign(
                    user=target, campus=campus, actor=invalid_actor
                )
            await session.rollback()

        async with async_sessionmaker(
            db_engine, expire_on_commit=False
        )() as verify_session:
            target = await verify_session.get(User, seeded["student_b"].id)
            assert target.campus_id is None

    asyncio.run(exercise())


def test_reassignment_history_records_previous_campus(campus_client, seeded):
    """Verify reassignment history records previous campus."""
    response = campus_client.put(
        f"/api/v1/auth-v2/campuses/{seeded['campus_b'].id}/members/{seeded['student_a'].id}",
        headers=_auth(seeded["admin_token"]),
    )
    assert response.status_code == 200
    history = campus_client.get(
        f"/api/v1/auth-v2/campuses/members/{seeded['student_a'].id}/assignments",
        headers=_auth(seeded["student_a_token"]),
    )
    assert history.status_code == 200
    assert history.json()[0]["previous_campus_id"] == str(seeded["campus_a"].id)
