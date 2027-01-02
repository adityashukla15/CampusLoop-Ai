"""Provide test phase10 schemas functionality and tests."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.api.v1.postgres_features import (
    AnnouncementCreate as PostgresAnnouncementCreate,
    AnnouncementUpdate as PostgresAnnouncementUpdate,
)
from app.modules.announcements.enums import (
    AnnouncementPriority,
    AudienceRole,
)
from app.modules.announcements.schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
)
from app.modules.events.enums import EventCategory
from app.modules.events.schemas import EventCreate, EventUpdate
from app.models.identity import UserRole


def future_datetime(hours=2):
    """Perform the future datetime operation."""
    return datetime.now(timezone.utc) + timedelta(hours=hours)


# ANNOUNCEMENT TESTS


def test_announcement_create_defaults():
    """Verify announcement create defaults."""
    data = AnnouncementCreate(
        title="Semester examination",
        body="Examination timetable has been published.",
    )

    assert data.category.value == "GENERAL"
    assert data.priority == AnnouncementPriority.NORMAL
    assert set(data.target_roles) == {
        AudienceRole.STUDENT,
        AudienceRole.FACULTY,
        AudienceRole.STAFF,
    }


@pytest.mark.parametrize(
    "category",
    [
        "GENERAL",
        "ACADEMIC",
        "EXAMINATION",
        "PLACEMENT",
        "HOLIDAY",
        "EMERGENCY",
        "OTHER",
        "EXAM",
        "EVENT",
        "SAFETY",
        "MAINTENANCE",
    ],
)
def test_announcement_create_accepts_current_and_legacy_categories(category):
    """Verify announcement create accepts current and legacy categories."""
    data = AnnouncementCreate(
        title="Important Notice",
        body="Please check the campus portal.",
        category=category,
    )

    assert data.category.value == category


def test_announcement_create_accepts_admin_as_a_target_role():
    """Verify announcement create accepts admin as a target role."""
    data = AnnouncementCreate(
        title="Administrator Notice",
        body="This notice includes administrators.",
        target_roles=[AudienceRole.ADMIN],
    )

    assert data.target_roles == [AudienceRole.ADMIN]


def test_announcement_create_normalizes_text():
    """Verify announcement create normalizes text."""
    data = AnnouncementCreate(
        title="  Important Notice  ",
        body="  Please check the portal.  ",
    )

    assert data.title == "Important Notice"
    assert data.body == "Please check the portal."


def test_announcement_create_rejects_empty_target_roles():
    """Verify announcement create rejects empty target roles."""
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            target_roles=[],
        )


def test_announcement_create_rejects_naive_expiry():
    """Verify announcement create rejects naive expiry."""
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            expires_at=datetime.now() + timedelta(days=1),
        )


def test_announcement_create_rejects_past_expiry():
    """Verify announcement create rejects past expiry."""
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )


def test_announcement_create_rejects_unknown_fields():
    """Verify announcement create rejects unknown fields."""
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            campus_id="client-controlled-campus",
        )


def test_announcement_update_rejects_empty_payload():
    """Verify announcement update rejects empty payload."""
    with pytest.raises(ValidationError):
        AnnouncementUpdate()


def test_announcement_update_rejects_null_title():
    """Verify announcement update rejects null title."""
    with pytest.raises(ValidationError):
        AnnouncementUpdate(title=None)


def test_announcement_update_rejects_empty_target_roles():
    """Verify announcement update rejects empty target roles."""
    with pytest.raises(ValidationError):
        AnnouncementUpdate(target_roles=[])


def test_announcement_update_allows_clearing_expiry():
    """Verify announcement update allows clearing expiry."""
    data = AnnouncementUpdate(expires_at=None)
    assert "expires_at" in data.model_fields_set
    assert data.expires_at is None


def test_postgres_announcement_schemas_preserve_validation_contracts():
    """Verify PostgreSQL announcement schemas normalize text, roles, and expiry."""
    expiry = datetime.now(timezone(timedelta(hours=5))) + timedelta(days=1)
    data = PostgresAnnouncementCreate(
        title="  Important Notice  ",
        body="  Please check the portal.  ",
        target_roles=[UserRole.ADMIN, UserRole.ADMIN],
        expires_at=expiry,
    )
    update = PostgresAnnouncementUpdate(title="  Updated Notice  ")

    assert data.title == "Important Notice"
    assert data.body == "Please check the portal."
    assert data.target_roles == [UserRole.ADMIN]
    assert data.expires_at is not None
    assert data.expires_at.utcoffset() == timedelta(0)
    assert update.title == "Updated Notice"


# EVENT TESTS


def test_event_create_valid_payload():
    """Verify event create valid payload."""
    data = EventCreate(
        title="AI Workshop",
        description="A practical AI workshop for students.",
        category=EventCategory.WORKSHOP,
        location="Main Auditorium",
        starts_at=future_datetime(3),
        ends_at=future_datetime(5),
        registration_deadline=future_datetime(2),
        capacity=100,
    )

    assert data.capacity == 100
    assert data.status if hasattr(data, "status") else True
    assert len(data.target_roles) == 3


def test_event_create_rejects_end_before_start():
    """Verify event create rejects end before start."""
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=future_datetime(5),
            ends_at=future_datetime(3),
        )


def test_event_create_rejects_registration_deadline_after_start():
    """Verify event create rejects registration deadline after start."""
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=future_datetime(3),
            ends_at=future_datetime(5),
            registration_deadline=future_datetime(4),
        )


def test_event_create_rejects_past_start():
    """Verify event create rejects past start."""
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=datetime.now(timezone.utc) - timedelta(hours=1),
            ends_at=future_datetime(2),
        )


def test_event_create_rejects_naive_datetime():
    """Verify event create rejects naive datetime."""
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=datetime.now() + timedelta(hours=2),
            ends_at=datetime.now() + timedelta(hours=4),
        )


def test_event_create_rejects_zero_capacity():
    """Verify event create rejects zero capacity."""
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=future_datetime(2),
            ends_at=future_datetime(4),
            capacity=0,
        )


def test_event_update_rejects_empty_payload():
    """Verify event update rejects empty payload."""
    with pytest.raises(ValidationError):
        EventUpdate()


def test_event_update_rejects_null_start():
    """Verify event update rejects null start."""
    with pytest.raises(ValidationError):
        EventUpdate(starts_at=None)


def test_event_update_rejects_unknown_fields():
    """Verify event update rejects unknown fields."""
    with pytest.raises(ValidationError):
        EventUpdate(created_by="attacker")


def test_event_update_allows_clearing_capacity():
    """Verify event update allows clearing capacity."""
    data = EventUpdate(capacity=None)
    assert "capacity" in data.model_fields_set
    assert data.capacity is None
