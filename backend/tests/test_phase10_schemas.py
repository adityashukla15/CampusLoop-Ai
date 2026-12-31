from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.modules.announcements.enums import (
    AnnouncementPriority,
    AnnouncementStatus,
    AudienceRole,
)
from app.modules.announcements.schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
)
from app.modules.events.enums import EventCategory, EventStatus
from app.modules.events.schemas import EventCreate, EventUpdate


def future_datetime(hours=2):
    return datetime.now(timezone.utc) + timedelta(hours=hours)


# ANNOUNCEMENT TESTS

def test_announcement_create_defaults():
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
    data = AnnouncementCreate(
        title="Important Notice",
        body="Please check the campus portal.",
        category=category,
    )

    assert data.category.value == category


def test_announcement_create_accepts_admin_as_a_target_role():
    data = AnnouncementCreate(
        title="Administrator Notice",
        body="This notice includes administrators.",
        target_roles=[AudienceRole.ADMIN],
    )

    assert data.target_roles == [AudienceRole.ADMIN]


def test_announcement_create_normalizes_text():
    data = AnnouncementCreate(
        title="  Important Notice  ",
        body="  Please check the portal.  ",
    )

    assert data.title == "Important Notice"
    assert data.body == "Please check the portal."


def test_announcement_create_rejects_empty_target_roles():
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            target_roles=[],
        )


def test_announcement_create_rejects_naive_expiry():
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            expires_at=datetime.now() + timedelta(days=1),
        )


def test_announcement_create_rejects_past_expiry():
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )


def test_announcement_create_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        AnnouncementCreate(
            title="Important Notice",
            body="Please check the portal.",
            campus_id="client-controlled-campus",
        )


def test_announcement_update_rejects_empty_payload():
    with pytest.raises(ValidationError):
        AnnouncementUpdate()


def test_announcement_update_rejects_null_title():
    with pytest.raises(ValidationError):
        AnnouncementUpdate(title=None)


def test_announcement_update_rejects_empty_target_roles():
    with pytest.raises(ValidationError):
        AnnouncementUpdate(target_roles=[])


def test_announcement_update_allows_clearing_expiry():
    data = AnnouncementUpdate(expires_at=None)
    assert "expires_at" in data.model_fields_set
    assert data.expires_at is None


# EVENT TESTS

def test_event_create_valid_payload():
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
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=future_datetime(5),
            ends_at=future_datetime(3),
        )


def test_event_create_rejects_registration_deadline_after_start():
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
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=datetime.now(timezone.utc) - timedelta(hours=1),
            ends_at=future_datetime(2),
        )


def test_event_create_rejects_naive_datetime():
    with pytest.raises(ValidationError):
        EventCreate(
            title="AI Workshop",
            description="A practical AI workshop.",
            location="Main Auditorium",
            starts_at=datetime.now() + timedelta(hours=2),
            ends_at=datetime.now() + timedelta(hours=4),
        )


def test_event_create_rejects_zero_capacity():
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
    with pytest.raises(ValidationError):
        EventUpdate()


def test_event_update_rejects_null_start():
    with pytest.raises(ValidationError):
        EventUpdate(starts_at=None)


def test_event_update_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        EventUpdate(created_by="attacker")


def test_event_update_allows_clearing_capacity():
    data = EventUpdate(capacity=None)
    assert "capacity" in data.model_fields_set
    assert data.capacity is None
