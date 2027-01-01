"""Provide test announcements service functionality and tests."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.announcements.enums import (
    AnnouncementCategory,
    AnnouncementPriority,
    AnnouncementStatus,
    AudienceRole,
)
from app.modules.announcements import service


NOW = datetime.now(timezone.utc)


def make_snapshot(data, document_id="announcement-1", exists=True):
    """Perform the make snapshot operation."""
    item = MagicMock()
    item.exists = exists
    item.id = document_id
    item.to_dict.return_value = data
    return item


def manager_user(uid="faculty-1", role="FACULTY", campus_id="campus-1"):
    """Perform the manager user operation."""
    return {
        "firebase_user": {"uid": uid},
        "profile": {
            "uid": uid,
            "role": role,
            "campusId": campus_id,
        },
    }


def announcement_data(**overrides):
    """Perform the announcement data operation."""
    data = {
        "campusId": "campus-1",
        "title": "Semester examination",
        "body": "The examination timetable is available.",
        "category": "ACADEMIC",
        "priority": "NORMAL",
        "targetRoles": ["STUDENT", "FACULTY"],
        "status": "DRAFT",
        "createdBy": "faculty-1",
        "updatedBy": "faculty-1",
        "publishedAt": None,
        "expiresAt": NOW + timedelta(days=5),
        "createdAt": NOW,
        "updatedAt": NOW,
    }
    data.update(overrides)
    return data


def setup_firestore(announcement_ref=None, audit_ref=None):
    """Perform the setup firestore operation."""
    db = MagicMock()
    announcement_collection = MagicMock()
    audit_collection = MagicMock()

    announcement_ref = announcement_ref or MagicMock()
    audit_ref = audit_ref or MagicMock()

    announcement_collection.document.return_value = announcement_ref
    audit_collection.document.return_value = audit_ref

    db.collection.side_effect = lambda name: (
        announcement_collection
        if name == service.ANNOUNCEMENTS_COLLECTION
        else audit_collection
    )

    return (
        db,
        announcement_ref,
        audit_ref,
        announcement_collection,
        audit_collection,
    )


def transactional_identity(function):
    """Perform the transactional identity operation."""
    return function


# CREATE TESTS


def test_create_announcement_sets_server_owned_fields_and_audit():
    """Verify create announcement sets server owned fields and audit."""
    db, announcement_ref, audit_ref, _, _ = setup_firestore()

    announcement_ref.id = "new-announcement"
    announcement_ref.get.return_value = make_snapshot(
        announcement_data(),
        document_id="new-announcement",
    )

    payload = {
        "title": "  Semester examination  ",
        "body": "  The examination timetable is available.  ",
        "category": AnnouncementCategory.ACADEMIC,
        "priority": AnnouncementPriority.NORMAL,
        "target_roles": [AudienceRole.STUDENT, AudienceRole.FACULTY],
        "expires_at": NOW + timedelta(days=5),
    }

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        result = service.create_announcement(manager_user(), payload)

    writes = db.transaction.return_value
    assert writes.set.call_count == 2

    created_document = writes.set.call_args_list[0].args[1]
    audit_document = writes.set.call_args_list[1].args[1]

    assert created_document["campusId"] == "campus-1"
    assert created_document["createdBy"] == "faculty-1"
    assert created_document["updatedBy"] == "faculty-1"
    assert created_document["title"] == "Semester examination"
    assert created_document["status"] == "DRAFT"

    assert audit_document["campusId"] == "campus-1"
    assert audit_document["actorUid"] == "faculty-1"
    assert audit_document["action"] == "ANNOUNCEMENT_CREATED"

    assert result["id"] == "new-announcement"
    assert result["campus_id"] == "campus-1"


def test_create_announcement_rejects_student_before_firestore_access():
    """Verify create announcement rejects student before firestore access."""
    with patch("app.modules.announcements.service.get_firestore_client") as get_db:
        with pytest.raises(service.AnnouncementPermissionError):
            service.create_announcement(
                manager_user(role="STUDENT"),
                {},
            )

    get_db.assert_not_called()


def test_create_announcement_rejects_profile_without_campus():
    """Verify create announcement rejects profile without campus."""
    user = manager_user(campus_id=None)

    with patch("app.modules.announcements.service.get_firestore_client") as get_db:
        with pytest.raises(service.AnnouncementCampusRequiredError):
            service.create_announcement(user, {})

    get_db.assert_not_called()


# UPDATE TESTS


def test_update_announcement_allows_creator_and_writes_audit():
    """Verify update announcement allows creator and writes audit."""
    db, announcement_ref, audit_ref, _, _ = setup_firestore()

    announcement_ref.get.side_effect = [
        make_snapshot(announcement_data()),
        make_snapshot(announcement_data(title="Updated examination notice")),
    ]

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        result = service.update_announcement(
            "announcement-1",
            manager_user(),
            {"title": "Updated examination notice"},
        )

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()
    transaction.set.assert_called_once()

    update_payload = transaction.update.call_args.args[1]
    audit_payload = transaction.set.call_args.args[1]

    assert update_payload["title"] == "Updated examination notice"
    assert update_payload["updatedBy"] == "faculty-1"
    assert audit_payload["action"] == "ANNOUNCEMENT_UPDATED"
    assert audit_payload["actorUid"] == "faculty-1"
    assert result["title"] == "Updated examination notice"


def test_update_announcement_rejects_another_facultys_record():
    """Verify update announcement rejects another facultys record."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.return_value = make_snapshot(
        announcement_data(createdBy="another-faculty")
    )

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        with pytest.raises(service.AnnouncementPermissionError):
            service.update_announcement(
                "announcement-1",
                manager_user(uid="faculty-1", role="FACULTY"),
                {"title": "Unauthorized edit"},
            )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


def test_admin_can_update_another_creators_draft():
    """Verify admin can update another creators draft."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.side_effect = [
        make_snapshot(announcement_data(createdBy="faculty-2")),
        make_snapshot(
            announcement_data(
                createdBy="faculty-2",
                title="Admin updated notice",
                updatedBy="admin-1",
            )
        ),
    ]

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        result = service.update_announcement(
            "announcement-1",
            manager_user(uid="admin-1", role="ADMIN"),
            {"title": "Admin updated notice"},
        )

    assert result["title"] == "Admin updated notice"
    db.transaction.return_value.update.assert_called_once()


def test_update_announcement_rejects_cross_campus_record_without_writes():
    """Verify update announcement rejects cross campus record without writes."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.return_value = make_snapshot(
        announcement_data(campusId="another-campus")
    )

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        with pytest.raises(service.AnnouncementCampusMismatchError):
            service.update_announcement(
                "announcement-1",
                manager_user(),
                {"title": "Cross-campus edit"},
            )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


# STATUS TRANSITION TESTS


def test_publish_announcement_updates_status_and_audit():
    """Verify publish announcement updates status and audit."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.side_effect = [
        make_snapshot(announcement_data(status="DRAFT")),
        make_snapshot(
            announcement_data(
                status="PUBLISHED",
                publishedAt=NOW,
            )
        ),
    ]

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        result = service.publish_announcement(
            "announcement-1",
            manager_user(),
        )

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()
    transaction.set.assert_called_once()

    update_payload = transaction.update.call_args.args[1]
    audit_payload = transaction.set.call_args.args[1]

    assert update_payload["status"] == "PUBLISHED"
    assert "publishedAt" in update_payload
    assert audit_payload["action"] == "ANNOUNCEMENT_PUBLISHED"
    assert result["status"] == "PUBLISHED"


def test_publish_announcement_rejects_expired_draft_without_writes():
    """Verify publish announcement rejects expired draft without writes."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.return_value = make_snapshot(
        announcement_data(
            status="DRAFT",
            expiresAt=NOW - timedelta(hours=1),
        )
    )

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        with pytest.raises(service.AnnouncementStateError):
            service.publish_announcement(
                "announcement-1",
                manager_user(),
            )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()
    transaction.set.assert_not_called()


def test_archive_announcement_updates_status_and_audit():
    """Verify archive announcement updates status and audit."""
    db, announcement_ref, _, _, _ = setup_firestore()

    announcement_ref.get.side_effect = [
        make_snapshot(announcement_data(status="PUBLISHED")),
        make_snapshot(announcement_data(status="ARCHIVED")),
    ]

    with (
        patch(
            "app.modules.announcements.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.announcements.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        result = service.archive_announcement(
            "announcement-1",
            manager_user(),
        )

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()
    transaction.set.assert_called_once()

    assert transaction.update.call_args.args[1]["status"] == "ARCHIVED"
    assert transaction.set.call_args.args[1]["action"] == "ANNOUNCEMENT_ARCHIVED"
    assert result["status"] == "ARCHIVED"


# FEED TESTS


def test_list_announcements_filters_expired_results():
    """Verify list announcements filters expired results."""
    db = MagicMock()
    collection = db.collection.return_value
    query = MagicMock()

    collection.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query

    valid = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW + timedelta(days=1),
        publishedAt=NOW,
    )
    expired = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW - timedelta(days=1),
        publishedAt=NOW,
    )

    query.stream.return_value = [
        make_snapshot(valid, "valid-announcement"),
        make_snapshot(expired, "expired-announcement"),
    ]

    with patch(
        "app.modules.announcements.service.get_firestore_client",
        return_value=db,
    ):
        results = service.list_announcements(
            "campus-1",
            "STUDENT",
            limit=20,
        )

    assert len(results) == 1
    assert results[0]["id"] == "valid-announcement"

    assert collection.where.call_args.args == ("campusId", "==", "campus-1")

    filters = [call.args for call in query.where.call_args_list]
    assert ("status", "==", "PUBLISHED") in filters
    assert ("targetRoles", "array_contains", "STUDENT") in filters
    query.order_by.assert_any_call(
        "publishedAt",
        direction=service.firestore.Query.DESCENDING,
    )
    query.order_by.assert_any_call(
        "__name__",
        direction=service.firestore.Query.ASCENDING,
    )
    query.limit.assert_called_once_with(100)


def test_list_announcements_rejects_invalid_limit():
    """Verify list announcements rejects invalid limit."""
    with pytest.raises(ValueError):
        service.list_announcements("campus-1", "STUDENT", limit=0)

    with pytest.raises(ValueError):
        service.list_announcements("campus-1", "STUDENT", limit=101)


def test_list_announcements_applies_limit_after_expiry_filtering():
    """Verify list announcements applies limit after expiry filtering."""
    db = MagicMock()
    collection = db.collection.return_value
    query = MagicMock()

    collection.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query

    expired_one = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW - timedelta(days=2),
        publishedAt=NOW,
    )
    expired_two = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW - timedelta(days=1),
        publishedAt=NOW,
    )
    valid_one = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW + timedelta(days=1),
        publishedAt=NOW,
    )
    valid_two = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW + timedelta(days=2),
        publishedAt=NOW - timedelta(hours=1),
    )

    query.stream.return_value = [
        make_snapshot(expired_one, "expired-1"),
        make_snapshot(expired_two, "expired-2"),
        make_snapshot(valid_one, "valid-1"),
        make_snapshot(valid_two, "valid-2"),
    ]

    with patch(
        "app.modules.announcements.service.get_firestore_client",
        return_value=db,
    ):
        results = service.list_announcements(
            "campus-1",
            "STUDENT",
            limit=2,
        )

    assert len(results) == 2
    assert {item["id"] for item in results} == {"valid-1", "valid-2"}
    query.limit.assert_called_once_with(100)


def test_list_announcements_fetches_next_page_when_first_page_is_expired():
    """Verify list announcements fetches next page when first page is expired."""
    db = MagicMock()
    collection = db.collection.return_value
    query = MagicMock()

    collection.where.return_value = query
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query

    expired_data = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW - timedelta(days=1),
        publishedAt=NOW,
    )
    first_page = [
        make_snapshot(expired_data, f"expired-{index}") for index in range(100)
    ]

    valid_one = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW + timedelta(days=1),
        publishedAt=NOW,
    )
    valid_two = announcement_data(
        status="PUBLISHED",
        targetRoles=["STUDENT"],
        expiresAt=NOW + timedelta(days=2),
        publishedAt=NOW - timedelta(hours=1),
    )
    second_page = [
        make_snapshot(valid_one, "valid-1"),
        make_snapshot(valid_two, "valid-2"),
    ]

    query.stream.side_effect = [first_page, second_page]

    with patch(
        "app.modules.announcements.service.get_firestore_client",
        return_value=db,
    ):
        results = service.list_announcements(
            "campus-1",
            "STUDENT",
            limit=2,
        )

    assert [item["id"] for item in results] == ["valid-1", "valid-2"]
    assert query.stream.call_count == 2
    query.start_after.assert_called_once_with(first_page[-1])
