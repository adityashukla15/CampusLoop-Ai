"""Provide test events service functionality and tests."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from app.modules.events import service
from app.modules.events.enums import EventCategory, EventStatus
from app.modules.events.schemas import EventCreate


NOW = datetime.now(timezone.utc)


def event_document(**overrides):
    """Perform the event document operation."""
    data = {
        "campusId": "campus-1",
        "title": "AI Workshop",
        "description": "A practical AI workshop for students.",
        "category": "WORKSHOP",
        "location": "Main Auditorium",
        "startsAt": NOW + timedelta(days=2),
        "endsAt": NOW + timedelta(days=2, hours=2),
        "registrationDeadline": NOW + timedelta(days=1),
        "capacity": 100,
        "targetRoles": ["STUDENT", "FACULTY"],
        "status": "DRAFT",
        "createdBy": "faculty-1",
        "registeredCount": 0,
        "createdAt": NOW,
        "updatedAt": NOW,
    }
    data.update(overrides)
    return data


def event_payload(**overrides):
    """Perform the event payload operation."""
    data = {
        "title": "AI Workshop",
        "description": "A practical AI workshop for students.",
        "category": EventCategory.WORKSHOP,
        "location": "Main Auditorium",
        "starts_at": NOW + timedelta(days=2),
        "ends_at": NOW + timedelta(days=2, hours=2),
        "registration_deadline": NOW + timedelta(days=1),
        "capacity": 100,
    }
    data.update(overrides)
    return data


def campus_user(uid="faculty-1", role="FACULTY", campus_id="campus-1"):
    """Perform the campus user operation."""
    return {
        "firebase_user": {"uid": uid},
        "profile": {
            "uid": uid,
            "role": role,
            "campusId": campus_id,
            "status": "ACTIVE",
        },
    }


def snapshot(data=None, document_id="event-1", exists=True):
    """Perform the snapshot operation."""
    item = MagicMock()
    item.exists = exists
    item.id = document_id
    item.to_dict.return_value = data
    return item


def setup_firestore(event_ref=None, audit_ref=None):
    """Perform the setup firestore operation."""
    db = MagicMock()
    events = MagicMock()
    audit = MagicMock()
    event_ref = event_ref or MagicMock()
    audit_ref = audit_ref or MagicMock()
    events.document.return_value = event_ref
    audit.document.return_value = audit_ref
    db.collection.side_effect = lambda name: (
        events if name == service.EVENTS_COLLECTION else audit
    )
    return db, event_ref, audit_ref, events, audit


def transactional_identity(function):
    """Perform the transactional identity operation."""
    return function


@pytest.fixture(autouse=True)
def patch_firestore():
    """Perform the patch firestore operation."""
    with (
        patch(
            "app.modules.events.service.firestore.transactional",
            new=transactional_identity,
        ),
        patch(
            "app.modules.events.service.firestore.SERVER_TIMESTAMP",
            NOW,
        ),
        patch(
            "app.modules.events.service.create_notification_safely"
        ) as notification_mock,
    ):
        yield notification_mock


def test_create_event_uses_authenticated_fields_and_writes_audit():
    """Verify create event uses authenticated fields and writes audit."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.id = "new-event"
    event_ref.get.return_value = snapshot(
        event_document(),
        document_id="new-event",
    )

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.create_event(
            campus_user(),
            event_payload(),
        )

    transaction = db.transaction.return_value
    assert transaction.set.call_count == 2
    created = transaction.set.call_args_list[0].args[1]
    audit = transaction.set.call_args_list[1].args[1]
    assert created["campusId"] == "campus-1"
    assert created["createdBy"] == "faculty-1"
    assert created["registeredCount"] == 0
    assert created["status"] == "DRAFT"
    assert created["createdAt"] == NOW
    assert created["updatedAt"] == NOW
    assert audit["action"] == "EVENT_CREATED"
    assert audit["actorUid"] == "faculty-1"
    assert result["id"] == "new-event"
    assert result["campus_id"] == "campus-1"


def test_create_event_rejects_student_without_firestore_access():
    """Verify create event rejects student without firestore access."""
    with (
        patch("app.modules.events.service.get_firestore_client") as get_db,
        pytest.raises(service.EventPermissionError),
    ):
        service.create_event(campus_user(role="STUDENT"), event_payload())
    get_db.assert_not_called()


def test_create_event_rejects_client_owned_fields():
    """Verify create event rejects client owned fields."""
    with pytest.raises(ValidationError):
        EventCreate.model_validate(
            event_payload(campus_id="campus-attacker", created_by="attacker")
        )


def test_get_event_enforces_campus_isolation():
    """Verify get event enforces campus isolation."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(campusId="another-campus"))
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCampusMismatchError),
    ):
        service.get_event("event-1", campus_user())


def test_get_event_reports_missing_event():
    """Verify get event reports missing event."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(exists=False)
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventNotFoundError),
    ):
        service.get_event("missing-event", campus_user())


def test_list_events_filters_by_campus_published_end_time_and_role():
    """Verify list events filters by campus published end time and role."""
    db = MagicMock()
    events = db.collection.return_value
    query = MagicMock()
    events.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [
        snapshot(
            event_document(
                status="PUBLISHED",
                targetRoles=["STUDENT"],
            )
        )
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.list_events(campus_user(role="STUDENT"), limit=10)

    filters = [call.args for call in query.where.call_args_list]
    assert events.where.call_args.args == ("campusId", "==", "campus-1")
    assert ("status", "==", "PUBLISHED") in filters
    end_filter = next(item for item in filters if item[0] == "endsAt")
    assert end_filter[0:2] == ("endsAt", ">")
    assert end_filter[2].tzinfo is not None
    assert ("targetRoles", "array_contains", "STUDENT") in filters
    assert result[0]["id"] == "event-1"
    assert query.order_by.call_args_list[0].args == ("endsAt",)
    assert query.order_by.call_args_list[1].args == ("__name__",)
    query.limit.assert_called_once_with(10)


def test_admin_event_feed_does_not_filter_audience_role():
    """Verify admin event feed does not filter audience role."""
    db = MagicMock()
    query = db.collection.return_value
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = []

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.list_events(campus_user(role="ADMIN"))

    filters = [call.args[0] for call in query.where.call_args_list]
    assert "targetRoles" not in filters
    query.limit.assert_called_once_with(service.DEFAULT_EVENT_LIMIT)


def test_list_events_uses_cursor_for_next_page():
    """Verify list events uses cursor for next page."""
    db = MagicMock()
    events = db.collection.return_value
    query = MagicMock()
    cursor = snapshot(event_document())
    events.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query
    query.stream.return_value = []

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.list_events(
            campus_user(role="ADMIN"),
            limit=10,
            start_after=cursor,
        )

    query.start_after.assert_called_once_with(cursor)


def test_list_events_resolves_visible_cursor_id():
    """Verify list events resolves visible cursor id."""
    db = MagicMock()
    collection = db.collection.return_value
    query = MagicMock()
    cursor = snapshot(
        event_document(
            status="PUBLISHED",
            targetRoles=["STUDENT"],
        ),
        document_id="cursor-event",
    )
    collection.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query
    query.stream.return_value = []
    collection.document.return_value.get.return_value = cursor

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.list_events(
            campus_user(role="STUDENT"),
            limit=10,
            start_after="cursor-event",
        )

    query.start_after.assert_called_once_with(cursor)


def test_list_events_rejects_cursor_from_another_campus():
    """Verify list events rejects cursor from another campus."""
    db = MagicMock()
    collection = db.collection.return_value
    query = MagicMock()
    collection.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    collection.document.return_value.get.return_value = snapshot(
        event_document(
            campusId="another-campus",
            status="PUBLISHED",
            targetRoles=["STUDENT"],
        ),
        document_id="other-campus-event",
    )

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventNotFoundError),
    ):
        service.list_events(
            campus_user(role="STUDENT"),
            start_after="other-campus-event",
        )


def test_list_events_rejects_unbounded_or_invalid_limit():
    """Verify list events rejects unbounded or invalid limit."""
    with pytest.raises(ValueError):
        service.list_events(campus_user(), limit=0)
    with pytest.raises(ValueError):
        service.list_events(campus_user(), limit=service.MAX_EVENT_LIMIT + 1)


def test_update_event_merges_current_state_and_audits_fields():
    """Verify update event merges current state and audits fields."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document()),
        snapshot(event_document(title="Updated AI Workshop")),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.update_event(
            "event-1",
            campus_user(),
            {"title": "Updated AI Workshop"},
        )

    transaction = db.transaction.return_value
    updated = transaction.update.call_args.args[1]
    audit = transaction.set.call_args.args[1]
    assert updated["title"] == "Updated AI Workshop"
    assert "createdAt" not in updated
    assert updated["updatedAt"] == NOW
    assert audit["action"] == "EVENT_UPDATED"
    assert audit["details"]["fields"] == ["title"]
    assert result["title"] == "Updated AI Workshop"


@pytest.mark.parametrize(
    ("current_overrides", "update_data"),
    [
        ({}, {"ends_at": NOW + timedelta(days=1)}),
        ({}, {"starts_at": NOW + timedelta(hours=12)}),
        (
            {},
            {
                "starts_at": NOW - timedelta(hours=1),
                "registration_deadline": None,
            },
        ),
        (
            {"startsAt": NOW.replace(tzinfo=None)},
            {"title": "Changed title"},
        ),
    ],
)
def test_update_event_rejects_invalid_merged_state_without_writes(
    current_overrides,
    update_data,
):
    """Verify update event rejects invalid merged state without writes."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(**current_overrides))

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventStateError),
    ):
        service.update_event(
            "event-1",
            campus_user(),
            update_data,
        )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


@pytest.mark.parametrize(
    "protected_field",
    ["registered_count", "campus_id", "created_by", "status"],
)
def test_update_event_rejects_server_owned_fields(protected_field):
    """Verify update event rejects server owned fields."""
    with pytest.raises(ValidationError):
        service.EventUpdate.model_validate({protected_field: "modified"})


def test_update_event_rejects_another_creators_event():
    """Verify update event rejects another creators event."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(createdBy="other"))

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventPermissionError),
    ):
        service.update_event(
            "event-1",
            campus_user(),
            {"title": "Unauthorized"},
        )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()


def test_update_event_only_edits_drafts():
    """Verify update event only edits drafts."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(status="PUBLISHED"))
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventStateError),
    ):
        service.update_event(
            "event-1",
            campus_user(),
            {"title": "No longer editable"},
        )


def test_publish_event_changes_state_and_audits():
    """Verify publish event changes state and audits."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="DRAFT")),
        snapshot(event_document(status="PUBLISHED")),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.publish_event("event-1", campus_user())

    transaction = db.transaction.return_value
    assert transaction.update.call_args.args[1]["status"] == "PUBLISHED"
    assert transaction.set.call_args.args[1]["action"] == "EVENT_PUBLISHED"
    assert result["status"] == EventStatus.PUBLISHED


def test_cancel_event_allows_published_event():
    """Verify cancel event allows published event."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="PUBLISHED")),
        snapshot(event_document(status="CANCELLED")),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.cancel_event("event-1", campus_user())

    assert result["status"] == EventStatus.CANCELLED


def test_complete_event_rejects_event_that_has_not_ended():
    """Verify complete event rejects event that has not ended."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(status="PUBLISHED"))

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventStateError, match="before it has ended"),
    ):
        service.complete_event("event-1", campus_user())

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


def test_complete_event_succeeds_after_end():
    """Verify complete event succeeds after end."""
    db, event_ref, _, _, _ = setup_firestore()
    ended = NOW - timedelta(days=1)
    event_ref.get.side_effect = [
        snapshot(
            event_document(
                status="PUBLISHED",
                startsAt=ended - timedelta(hours=2),
                endsAt=ended,
                registrationDeadline=ended - timedelta(days=1),
            )
        ),
        snapshot(
            event_document(
                status="COMPLETED",
                startsAt=ended - timedelta(hours=2),
                endsAt=ended,
                registrationDeadline=ended - timedelta(days=1),
            )
        ),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.complete_event("event-1", campus_user())

    assert result["status"] == EventStatus.COMPLETED


def test_invalid_transition_does_not_write_audit():
    """Verify invalid transition does not write audit."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.return_value = snapshot(event_document(status="COMPLETED"))

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventStateError),
    ):
        service.publish_event("event-1", campus_user())

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


def test_serializer_normalizes_naive_datetime_and_keeps_optional_values():
    """Verify serializer normalizes naive datetime and keeps optional values."""
    data = event_document(
        registrationDeadline=None,
        capacity=None,
        startsAt=NOW.replace(tzinfo=None),
    )
    result = service.serialize_event("event-1", data)
    assert result["starts_at"].tzinfo == timezone.utc
    assert result["registration_deadline"] is None
    assert result["capacity"] is None


def setup_registration_firestore(
    event_data=None,
    registration_exists=False,
    registration_data=None,
):
    """Perform the setup registration firestore operation."""
    db, event_ref, audit_ref, events, audit = setup_firestore()
    registrations = MagicMock()
    registration_ref = MagicMock()
    registration_ref.get.return_value = snapshot(
        registration_data or {"registeredAt": NOW},
        exists=registration_exists,
        document_id="student-1",
    )
    registrations.document.return_value = registration_ref
    event_ref.collection.return_value = registrations
    event_ref.get.return_value = snapshot(event_data or event_document())
    return (
        db,
        event_ref,
        audit_ref,
        events,
        audit,
        registrations,
        registration_ref,
    )


def published_event(**overrides):
    """Perform the published event operation."""
    data = {
        "status": "PUBLISHED",
        "startsAt": NOW + timedelta(days=1),
        "endsAt": NOW + timedelta(days=1, hours=2),
        "registrationDeadline": NOW + timedelta(hours=12),
    }
    data.update(overrides)
    return event_document(**data)


def test_register_event_creates_uid_registration_updates_count_and_audits():
    """Verify register event creates uid registration updates count and audits."""
    (
        db,
        event_ref,
        _,
        _,
        _,
        registrations,
        registration_ref,
    ) = setup_registration_firestore(event_data=published_event())
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="student-1"),
        snapshot(
            {"registeredAt": NOW},
            document_id="student-1",
        ),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    registrations.document.assert_called_once_with("student-1")
    transaction = db.transaction.return_value
    registration_write = transaction.set.call_args_list[0]
    audit_write = transaction.set.call_args_list[1]
    assert registration_write.args[0] is registration_ref
    assert registration_write.args[1]["campusId"] == "campus-1"
    assert transaction.update.call_args.args == (
        event_ref,
        {"registeredCount": 1, "updatedAt": NOW},
    )
    assert audit_write.args[1]["actorUid"] == "student-1"
    assert audit_write.args[1]["action"] == "EVENT_REGISTERED"
    assert result == {
        "event_id": "event-1",
        "registered": True,
        "user_id": "student-1",
        "registered_at": NOW,
    }


def test_register_event_rejects_duplicate_registration():
    """Verify register event rejects duplicate registration."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(),
        registration_exists=True,
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.DuplicateRegistrationError),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    assert db.transaction.return_value.set.call_count == 0
    db.transaction.return_value.update.assert_not_called()


def test_register_event_requires_published_event():
    """Verify register event requires published event."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(status="DRAFT"),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.InvalidEventStateError),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    db.transaction.return_value.set.assert_not_called()


def test_register_event_rejects_full_capacity():
    """Verify register event rejects full capacity."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(capacity=1, registeredCount=1),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCapacityReachedError),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    db.transaction.return_value.set.assert_not_called()
    db.transaction.return_value.update.assert_not_called()


def test_register_event_rejects_passed_deadline():
    """Verify register event rejects passed deadline."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(
            registrationDeadline=NOW - timedelta(seconds=1),
        ),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.RegistrationClosedError, match="deadline"),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )


def test_register_event_rejects_event_that_has_started():
    """Verify register event rejects event that has started."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(
            startsAt=NOW - timedelta(seconds=1),
            endsAt=NOW + timedelta(hours=1),
        ),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.RegistrationClosedError, match="started"),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )


def test_register_event_rejects_wrong_campus():
    """Verify register event rejects wrong campus."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(campusId="another-campus"),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCampusMismatchError),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )


def test_register_event_rejects_role_outside_audience():
    """Verify register event rejects role outside audience."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(targetRoles=["FACULTY"]),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventPermissionError, match="audience"),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )


def test_register_event_requires_active_campus_user():
    """Verify register event requires active campus user."""
    user = campus_user(uid="student-1", role="STUDENT")
    user["profile"]["status"] = "SUSPENDED"
    with (
        patch("app.modules.events.service.get_firestore_client") as get_db,
        pytest.raises(service.EventPermissionError, match="active"),
    ):
        service.register_for_event("event-1", user)
    get_db.assert_not_called()


def test_cancel_registration_deletes_record_decrements_count_and_audits():
    """Verify cancel registration deletes record decrements count and audits."""
    db, event_ref, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(registeredCount=1),
        registration_exists=True,
    )
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    transaction = db.transaction.return_value
    transaction.delete.assert_called_once_with(registration_ref)
    assert transaction.update.call_args.args == (
        event_ref,
        {"registeredCount": 0, "updatedAt": NOW},
    )
    audit = transaction.set.call_args.args[1]
    assert audit["action"] == "EVENT_REGISTRATION_CANCELLED"
    assert audit["actorUid"] == "student-1"
    assert result == {
        "event_id": "event-1",
        "user_id": "student-1",
        "registered": False,
    }


def test_cancel_registration_rejects_double_cancellation():
    """Verify cancel registration rejects double cancellation."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(registeredCount=0),
        registration_exists=False,
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.RegistrationNotFoundError),
    ):
        service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    transaction = db.transaction.return_value
    transaction.delete.assert_not_called()
    transaction.update.assert_not_called()


def test_cancel_registration_never_decrements_count_below_zero():
    """Verify cancel registration never decrements count below zero."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(registeredCount=0),
        registration_exists=True,
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.InvalidEventStateError, match="inconsistent"),
    ):
        service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    transaction = db.transaction.return_value
    transaction.delete.assert_not_called()
    transaction.update.assert_not_called()


def test_cancel_registration_rejects_after_registration_closes():
    """Verify cancel registration rejects after registration closes."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(
            registrationDeadline=NOW - timedelta(seconds=1),
            registeredCount=1,
        ),
        registration_exists=True,
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.RegistrationClosedError),
    ):
        service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )
    db.transaction.return_value.delete.assert_not_called()


def test_cancel_registration_rejects_after_event_starts():
    """Verify cancel registration rejects after event starts."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(
            startsAt=NOW - timedelta(seconds=1),
            endsAt=NOW + timedelta(hours=1),
            registeredCount=1,
        ),
        registration_exists=True,
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.RegistrationClosedError, match="started"),
    ):
        service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )
    db.transaction.return_value.delete.assert_not_called()


def test_registration_status_is_scoped_and_uses_authenticated_uid():
    """Verify registration status is scoped and uses authenticated uid."""
    db, event_ref, _, _, _, registrations, registration_ref = (
        setup_registration_firestore(event_data=published_event())
    )
    registration_ref.get.return_value = snapshot(
        exists=True,
        document_id="student-1",
    )
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.get_event_registration_status(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )
    assert result == {"event_id": "event-1", "registered": True}
    registrations.document.assert_called_once_with("student-1")
    event_ref.get.assert_called_once()


def test_registration_status_rejects_wrong_campus():
    """Verify registration status rejects wrong campus."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(campusId="another-campus"),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCampusMismatchError),
    ):
        service.get_event_registration_status(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )


def test_attendee_listing_denies_non_creator_staff():
    """Verify attendee listing denies non creator staff."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(createdBy="another-faculty"),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventPermissionError),
    ):
        service.list_event_attendees(
            "event-1",
            campus_user(uid="staff-1", role="STAFF"),
        )


def test_attendee_listing_rejects_different_campus():
    """Verify attendee listing rejects different campus."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(campusId="another-campus"),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCampusMismatchError),
    ):
        service.list_event_attendees(
            "event-1",
            campus_user(),
        )


def test_attendee_listing_requires_management_role():
    """Verify attendee listing requires management role."""
    with (
        patch("app.modules.events.service.get_firestore_client") as get_db,
        pytest.raises(service.EventPermissionError),
    ):
        service.list_event_attendees(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )
    get_db.assert_not_called()


def test_attendee_listing_returns_only_uid_and_registration_time():
    """Verify attendee listing returns only uid and registration time."""
    (
        db,
        event_ref,
        _,
        _,
        _,
        registrations,
        _,
    ) = setup_registration_firestore(
        event_data=published_event(createdBy="faculty-1"),
    )
    query = MagicMock()
    registrations.order_by.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [
        snapshot(
            {
                "registeredAt": NOW,
                "email": "private@example.test",
                "phone": "private",
            },
            document_id="student-1",
        )
    ]
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.list_event_attendees(
            "event-1",
            campus_user(),
            limit=10,
        )

    assert result == [{"user_id": "student-1", "registered_at": NOW}]
    query.limit.assert_called_once_with(10)
    query.order_by.assert_called_once_with(
        "__name__",
        direction=service.firestore.Query.ASCENDING,
    )
    event_ref.get.assert_called_once()


def test_attendee_listing_resolves_cursor_id():
    """Verify attendee listing resolves cursor id."""
    (
        db,
        _,
        _,
        _,
        _,
        registrations,
        _,
    ) = setup_registration_firestore(
        event_data=published_event(createdBy="faculty-1"),
    )
    query = MagicMock()
    cursor = snapshot(
        {"registeredAt": NOW},
        document_id="attendee-cursor",
    )
    registrations.order_by.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query
    query.stream.return_value = []
    registrations.document.return_value.get.return_value = cursor

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.list_event_attendees(
            "event-1",
            campus_user(),
            start_after="attendee-cursor",
        )

    query.start_after.assert_called_once_with(cursor)


def test_registration_transaction_reads_both_documents_before_writes():
    """Verify registration transaction reads both documents before writes."""
    db, event_ref, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(capacity=2, registeredCount=1),
    )
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="student-1"),
        snapshot({"registeredAt": NOW}, document_id="student-1"),
    ]
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    transaction = db.transaction.return_value
    assert event_ref.get.call_args.kwargs == {"transaction": transaction}
    assert registration_ref.get.call_args_list[0].kwargs == {"transaction": transaction}
    assert registration_ref.get.call_args_list[1].kwargs == {}
    assert transaction.set.call_count == 2
    assert transaction.update.call_args.args[1]["registeredCount"] == 2


def test_capacity_is_checked_against_transactional_event_snapshot():
    """Verify capacity is checked against transactional event snapshot."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(capacity=2, registeredCount=2),
    )
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(service.EventCapacityReachedError),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="concurrent-student", role="STUDENT"),
        )

    transaction = db.transaction.return_value
    transaction.set.assert_not_called()
    transaction.update.assert_not_called()


def test_registration_notifies_creator_with_stable_private_minimal_payload(
    patch_firestore,
):
    """Verify registration notifies creator with stable private minimal payload."""
    db, _, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(createdBy="faculty-owner"),
    )
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="student-1"),
        snapshot({"registeredAt": NOW}, document_id="student-1"),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    notification = patch_firestore.call_args.args[0]
    assert notification.user_id == "faculty-owner"
    assert notification.type.value == "SYSTEM"
    assert notification.event_key == "event-registration:event-1:student-1"
    assert notification.data == {
        "event_id": "event-1",
        "action": "EVENT_REGISTERED",
    }
    assert notification.body == "A user registered for AI Workshop."
    assert patch_firestore.call_count == 1


def test_creator_registration_does_not_notify_creator(patch_firestore):
    """Verify creator registration does not notify creator."""
    db, _, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(createdBy="faculty-1"),
    )
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="faculty-1"),
        snapshot({"registeredAt": NOW}, document_id="faculty-1"),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="faculty-1", role="FACULTY"),
        )

    patch_firestore.assert_not_called()


def test_registration_notification_failure_does_not_fail_registration():
    """Verify registration notification failure does not fail registration."""
    db, _, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(),
    )
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="student-1"),
        snapshot({"registeredAt": NOW}, document_id="student-1"),
    ]

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.events.service.create_notification_safely",
            side_effect=RuntimeError("notification provider unavailable"),
        ),
        patch("app.modules.events.service.logger.exception") as log_exception,
    ):
        result = service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    assert result["registered"] is True
    assert db.transaction.return_value.update.called
    log_exception.assert_called_once()


def test_registration_notifications_are_not_sent_on_transaction_failure(
    patch_firestore,
):
    """Verify registration notifications are not sent on transaction failure."""
    db, event_ref, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(),
    )
    transaction = db.transaction.return_value

    def fail_transactional_read(transaction=None):
        """Perform the fail transactional read operation."""
        if transaction is not None:
            raise RuntimeError("transaction read failed")
        raise AssertionError("verification read should not occur")

    event_ref.get.side_effect = fail_transactional_read
    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(RuntimeError, match="transaction read failed"),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    patch_firestore.assert_not_called()


def test_registration_notification_precedes_failed_verification_read(
    patch_firestore,
):
    """Verify registration notification precedes failed verification read."""
    db, event_ref, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(createdBy="faculty-owner"),
    )
    transaction = db.transaction.return_value

    def event_get(transaction=None):
        """Perform the event get operation."""
        assert transaction is db.transaction.return_value
        return snapshot(published_event(createdBy="faculty-owner"))

    def registration_get(transaction=None):
        """Perform the registration get operation."""
        if transaction is db.transaction.return_value:
            return snapshot(exists=False, document_id="student-1")
        raise RuntimeError("registration verification read failed")

    event_ref.get.side_effect = event_get
    registration_ref.get.side_effect = registration_get

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(
            RuntimeError,
            match="registration verification read failed",
        ),
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    assert transaction.update.called
    patch_firestore.assert_called_once()
    notification = patch_firestore.call_args.args[0]
    assert notification.user_id == "faculty-owner"
    assert notification.event_key == "event-registration:event-1:student-1"


def test_registration_notification_idempotency_key_is_stable(patch_firestore):
    """Verify registration notification idempotency key is stable."""
    db, _, _, _, _, _, registration_ref = setup_registration_firestore(
        event_data=published_event(),
    )
    registration_ref.get.side_effect = [
        snapshot(exists=False, document_id="student-1"),
        snapshot({"registeredAt": NOW}, document_id="student-1"),
    ]
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.register_for_event(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    first_key = patch_firestore.call_args.args[0].event_key
    assert first_key == "event-registration:event-1:student-1"


def test_registration_cancellation_notifies_creator(patch_firestore):
    """Verify registration cancellation notifies creator."""
    db, _, _, _, _, _, _ = setup_registration_firestore(
        event_data=published_event(
            createdBy="faculty-owner",
            registeredCount=1,
        ),
        registration_exists=True,
    )
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.cancel_event_registration(
            "event-1",
            campus_user(uid="student-1", role="STUDENT"),
        )

    notification = patch_firestore.call_args.args[0]
    assert notification.user_id == "faculty-owner"
    assert notification.type.value == "SYSTEM"
    assert notification.event_key == ("event-registration-cancelled:event-1:student-1")
    assert notification.data["action"] == "EVENT_REGISTRATION_CANCELLED"


def test_event_cancellation_notifies_registrants_after_commit(
    patch_firestore,
):
    """Verify event cancellation notifies registrants after commit."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="PUBLISHED")),
        snapshot(
            event_document(
                status="CANCELLED",
                registeredCount=2,
            )
        ),
    ]
    registrations = MagicMock()
    query = MagicMock()
    event_ref.collection.return_value = registrations
    registrations.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [
        snapshot({"registeredAt": NOW}, document_id="student-1"),
        snapshot({"registeredAt": NOW}, document_id="student-2"),
    ]

    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        result = service.cancel_event("event-1", campus_user())

    assert result["status"] == EventStatus.CANCELLED
    assert db.transaction.return_value.update.called
    assert patch_firestore.call_count == 2
    payloads = [call.args[0] for call in patch_firestore.call_args_list]
    assert {item.user_id for item in payloads} == {
        "student-1",
        "student-2",
    }
    assert {item.event_key for item in payloads} == {
        "event-cancelled:event-1:student-1",
        "event-cancelled:event-1:student-2",
    }
    assert all(item.type.value == "SYSTEM" for item in payloads)


def test_event_cancellation_notifications_precede_failed_verification_read(
    patch_firestore,
):
    """Verify event cancellation notifications precede failed verification read."""
    db, event_ref, _, _, _ = setup_firestore()
    transaction = db.transaction.return_value

    def event_get(transaction=None):
        """Perform the event get operation."""
        if transaction is transaction_ref:
            return snapshot(
                event_document(status="PUBLISHED", title="Cancelled workshop")
            )
        raise RuntimeError("event verification read failed")

    transaction_ref = transaction
    event_ref.get.side_effect = event_get
    registrations = MagicMock()
    query = MagicMock()
    event_ref.collection.return_value = registrations
    registrations.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [
        snapshot({"registeredAt": NOW}, document_id="student-1")
    ]

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        pytest.raises(RuntimeError, match="event verification read failed"),
    ):
        service.cancel_event("event-1", campus_user())

    assert transaction.update.call_args.args[1]["status"] == "CANCELLED"
    registrations.order_by.assert_called_once()
    patch_firestore.assert_called_once()
    notification = patch_firestore.call_args.args[0]
    assert notification.user_id == "student-1"
    assert notification.event_key == "event-cancelled:event-1:student-1"
    assert notification.body == "Cancelled workshop has been cancelled."


def test_event_cancellation_notifications_are_not_attempted_on_transaction_failure():
    """Verify event cancellation notifications are not attempted on transaction failure."""
    db, event_ref, _, _, _ = setup_firestore()
    transaction = db.transaction.return_value

    def fail_transactional_read(transaction=None):
        """Perform the fail transactional read operation."""
        if transaction is not None:
            raise RuntimeError("transaction read failed")
        raise AssertionError("verification read should not occur")

    event_ref.get.side_effect = fail_transactional_read

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.events.service._notify_event_registrants"
        ) as notify_registrants,
        pytest.raises(RuntimeError, match="transaction read failed"),
    ):
        service.cancel_event("event-1", campus_user())

    transaction.update.assert_not_called()
    notify_registrants.assert_not_called()


def test_event_cancellation_notification_failure_does_not_fail_cancellation():
    """Verify event cancellation notification failure does not fail cancellation."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="PUBLISHED")),
        snapshot(event_document(status="CANCELLED")),
    ]
    registrations = MagicMock()
    query = MagicMock()
    event_ref.collection.return_value = registrations
    registrations.order_by.return_value = query
    query.limit.return_value = query
    query.stream.side_effect = RuntimeError("registration query failed")

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        patch("app.modules.events.service.logger.exception") as log_exception,
    ):
        result = service.cancel_event("event-1", campus_user())

    assert result["status"] == EventStatus.CANCELLED
    assert db.transaction.return_value.update.called
    log_exception.assert_called_once()


def test_event_cancellation_delivery_failure_does_not_fail_cancellation(
    patch_firestore,
):
    """Verify event cancellation delivery failure does not fail cancellation."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="PUBLISHED")),
        snapshot(event_document(status="CANCELLED")),
    ]
    registrations = MagicMock()
    query = MagicMock()
    event_ref.collection.return_value = registrations
    registrations.order_by.return_value = query
    query.limit.return_value = query
    query.stream.return_value = [
        snapshot({"registeredAt": NOW}, document_id="student-1")
    ]
    patch_firestore.side_effect = RuntimeError("notification unavailable")

    with (
        patch(
            "app.modules.events.service.get_firestore_client",
            return_value=db,
        ),
        patch("app.modules.events.service.logger.exception") as log_exception,
    ):
        result = service.cancel_event("event-1", campus_user())

    assert result["status"] == EventStatus.CANCELLED
    assert db.transaction.return_value.update.called
    assert patch_firestore.call_count == 1
    log_exception.assert_called_once()


def test_publish_event_does_not_send_unbounded_notifications(patch_firestore):
    """Verify publish event does not send unbounded notifications."""
    db, event_ref, _, _, _ = setup_firestore()
    event_ref.get.side_effect = [
        snapshot(event_document(status="DRAFT")),
        snapshot(event_document(status="PUBLISHED")),
    ]
    with patch(
        "app.modules.events.service.get_firestore_client",
        return_value=db,
    ):
        service.publish_event("event-1", campus_user())

    patch_firestore.assert_not_called()
    event_ref.collection.assert_not_called()
