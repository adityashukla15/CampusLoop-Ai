"""Provide test campus service functionality and tests."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.campuses.service import (
    CampusCodeAlreadyExistsError,
    CampusNotFoundError,
    create_campus,
    get_campus,
    list_campuses,
    update_campus,
)


VALID_CAMPUS = {
    "name": "Techno India University",
    "code": "TIU-001",
    "description": "Engineering university",
    "address": {
        "address_line1": "Techno India University",
        "city": "Kolkata",
        "state": "West Bengal",
        "postal_code": "700091",
        "country": "India",
    },
    "contact_email": "admin@tiu.edu",
    "contact_phone": "+919876543210",
}

NOW = datetime.now(timezone.utc)


def make_campus_document():
    """Perform the make campus document operation."""
    return {
        "name": "Techno India University",
        "code": "TIU-001",
        "description": "Engineering university",
        "address": VALID_CAMPUS["address"],
        "contactEmail": "admin@tiu.edu",
        "contactPhone": "+919876543210",
        "isActive": True,
        "createdAt": NOW,
        "updatedAt": NOW,
    }


@pytest.fixture
def mock_firestore():
    """Perform the mock firestore operation."""
    db = MagicMock()

    campus_collection = MagicMock()
    code_collection = MagicMock()

    campus_ref = MagicMock()
    campus_ref.id = "campus-123"

    campus_collection.document.return_value = campus_ref
    code_collection.document.return_value = MagicMock()

    def get_collection(name):
        """Return collection."""
        if name == "campuses":
            return campus_collection
        if name == "campus_codes":
            return code_collection
        raise ValueError(f"Unexpected collection: {name}")

    db.collection.side_effect = get_collection

    with (
        patch(
            "app.modules.campuses.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.campuses.service.firestore.transactional",
            new=lambda function: function,
        ),
    ):
        yield db, campus_collection, code_collection, campus_ref


def test_create_campus_successfully(mock_firestore):
    """Verify create campus successfully."""
    db, _, code_collection, campus_ref = mock_firestore

    code_ref = code_collection.document.return_value

    code_snapshot = MagicMock()
    code_snapshot.exists = False
    code_ref.get.return_value = code_snapshot

    campus_snapshot = MagicMock()
    campus_snapshot.exists = True
    campus_snapshot.id = "campus-123"
    campus_snapshot.to_dict.return_value = make_campus_document()
    campus_ref.get.return_value = campus_snapshot

    result = create_campus(VALID_CAMPUS)

    assert result["id"] == "campus-123"
    assert result["name"] == "Techno India University"
    assert result["code"] == "TIU-001"
    assert result["is_active"] is True

    transaction = db.transaction.return_value
    assert transaction.set.call_count == 2


def test_create_rejects_duplicate_campus_code(mock_firestore):
    """Verify create rejects duplicate campus code."""
    db, _, code_collection, _ = mock_firestore

    code_ref = code_collection.document.return_value

    code_snapshot = MagicMock()
    code_snapshot.exists = True
    code_ref.get.return_value = code_snapshot

    with pytest.raises(CampusCodeAlreadyExistsError):
        create_campus(VALID_CAMPUS)

    transaction = db.transaction.return_value
    transaction.set.assert_not_called()


def test_get_existing_campus(mock_firestore):
    """Verify get existing campus."""
    _, _, _, campus_ref = mock_firestore

    snapshot = MagicMock()
    snapshot.exists = True
    snapshot.id = "campus-123"
    snapshot.to_dict.return_value = make_campus_document()
    campus_ref.get.return_value = snapshot

    result = get_campus("campus-123")

    assert result["id"] == "campus-123"
    assert result["code"] == "TIU-001"


def test_get_missing_campus(mock_firestore):
    """Verify get missing campus."""
    _, _, _, campus_ref = mock_firestore

    snapshot = MagicMock()
    snapshot.exists = False
    campus_ref.get.return_value = snapshot

    assert get_campus("missing-campus") is None


def test_list_active_campuses(mock_firestore):
    """Verify list active campuses."""
    _, campus_collection, _, _ = mock_firestore

    query = campus_collection
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query

    snapshot = MagicMock()
    snapshot.id = "campus-123"
    snapshot.to_dict.return_value = make_campus_document()
    query.stream.return_value = [snapshot]

    result = list_campuses(active_only=True, limit=10)

    assert len(result) == 1
    assert result[0]["id"] == "campus-123"
    query.where.assert_called_once_with("isActive", "==", True)
    query.limit.assert_called_once_with(10)


def test_update_campus_successfully(mock_firestore):
    """Verify update campus successfully."""
    db, _, _, campus_ref = mock_firestore

    existing_snapshot = MagicMock()
    existing_snapshot.exists = True
    existing_snapshot.to_dict.return_value = make_campus_document()

    updated_data = make_campus_document()
    updated_data["name"] = "Updated University"

    updated_snapshot = MagicMock()
    updated_snapshot.exists = True
    updated_snapshot.id = "campus-123"
    updated_snapshot.to_dict.return_value = updated_data

    campus_ref.get.side_effect = [
        existing_snapshot,
        updated_snapshot,
    ]

    result = update_campus(
        "campus-123",
        {"name": "Updated University"},
    )

    assert result["name"] == "Updated University"

    transaction = db.transaction.return_value
    transaction.update.assert_called_once()


def test_update_rejects_duplicate_campus_code(mock_firestore):
    """Verify update rejects duplicate campus code."""
    db, _, code_collection, campus_ref = mock_firestore

    existing_snapshot = MagicMock()
    existing_snapshot.exists = True
    existing_snapshot.to_dict.return_value = make_campus_document()
    campus_ref.get.return_value = existing_snapshot

    new_code_ref = MagicMock()
    new_code_snapshot = MagicMock()
    new_code_snapshot.exists = True
    new_code_ref.get.return_value = new_code_snapshot

    code_collection.document.return_value = new_code_ref

    with pytest.raises(CampusCodeAlreadyExistsError):
        update_campus(
            "campus-123",
            {"code": "OTHER-001"},
        )

    transaction = db.transaction.return_value
    transaction.update.assert_not_called()


def test_update_missing_campus(mock_firestore):
    """Verify update missing campus."""
    _, _, _, campus_ref = mock_firestore

    snapshot = MagicMock()
    snapshot.exists = False
    campus_ref.get.return_value = snapshot

    with pytest.raises(CampusNotFoundError):
        update_campus("missing-campus", {"name": "Updated University"})


def test_update_rejects_empty_data():
    """Verify update rejects empty data."""
    with pytest.raises(ValueError):
        update_campus("campus-123", {})


def test_update_changes_campus_code(mock_firestore):
    """Verify update changes campus code."""
    db, _, code_collection, campus_ref = mock_firestore

    existing_snapshot = MagicMock()
    existing_snapshot.exists = True
    existing_snapshot.to_dict.return_value = make_campus_document()

    updated_data = make_campus_document()
    updated_data["code"] = "TIU-NEW"

    updated_snapshot = MagicMock()
    updated_snapshot.exists = True
    updated_snapshot.id = "campus-123"
    updated_snapshot.to_dict.return_value = updated_data

    campus_ref.get.side_effect = [
        existing_snapshot,
        updated_snapshot,
    ]

    new_code_ref = MagicMock()
    new_code_snapshot = MagicMock()
    new_code_snapshot.exists = False
    new_code_ref.get.return_value = new_code_snapshot

    code_collection.document.side_effect = [
        new_code_ref,
        MagicMock(),
    ]

    result = update_campus(
        "campus-123",
        {"code": "TIU-NEW"},
    )

    assert result["code"] == "TIU-NEW"

    transaction = db.transaction.return_value
    transaction.delete.assert_called_once()
    assert transaction.set.call_count == 1
    transaction.update.assert_called_once()


@pytest.fixture
def mock_assignment_firestore():
    """Perform the mock assignment firestore operation."""
    db = MagicMock()

    campus_ref = MagicMock()
    user_ref = MagicMock()

    def get_collection(name):
        """Return collection."""
        collection = MagicMock()

        if name == "campuses":
            collection.document.return_value = campus_ref
        elif name == "users":
            collection.document.return_value = user_ref
        elif name == "campus_assignment_audit":
            collection.document.return_value = MagicMock()
        else:
            raise ValueError(f"Unexpected collection: {name}")

        return collection

    db.collection.side_effect = get_collection

    with (
        patch(
            "app.modules.campuses.service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.campuses.service.firestore.transactional",
            new=lambda function: function,
        ),
    ):
        yield db, campus_ref, user_ref


def test_assign_user_to_campus_successfully(mock_assignment_firestore):
    """Verify assign user to campus successfully."""
    from app.modules.campuses.service import assign_user_to_campus

    db, campus_ref, user_ref = mock_assignment_firestore

    campus_snapshot = MagicMock()
    campus_snapshot.exists = True
    campus_snapshot.to_dict.return_value = {
        "name": "Techno India University",
        "isActive": True,
    }

    user_snapshot = MagicMock()
    user_snapshot.exists = True
    user_snapshot.to_dict.return_value = {"campusId": "old-campus"}

    campus_ref.get.return_value = campus_snapshot
    user_ref.get.return_value = user_snapshot

    result = assign_user_to_campus(
        campus_id="campus-123",
        uid="student-456",
        actor_uid="admin-123",
    )

    assert result == {
        "uid": "student-456",
        "campus_id": "campus-123",
        "campus_name": "Techno India University",
    }

    transaction = db.transaction.return_value

    transaction.update.assert_called_once()
    update_args = transaction.update.call_args

    assert update_args.args[0] == user_ref
    assert update_args.args[1]["campusId"] == "campus-123"
    assert "updatedAt" in update_args.args[1]

    audit_sets = [call for call in transaction.set.call_args_list]
    assert audit_sets
    audit_payload = audit_sets[0].args[1]
    assert audit_payload["action"] == "CAMPUS_ASSIGNED"
    assert audit_payload["actorUid"] == "admin-123"
    assert audit_payload["targetUid"] == "student-456"
    assert audit_payload["previousCampusId"] == "old-campus"
    assert audit_payload["newCampusId"] == "campus-123"


def test_assign_user_to_missing_campus(mock_assignment_firestore):
    """Verify assign user to missing campus."""
    from app.modules.campuses.service import (
        CampusNotFoundError,
        assign_user_to_campus,
    )

    _, campus_ref, user_ref = mock_assignment_firestore

    campus_snapshot = MagicMock()
    campus_snapshot.exists = False
    campus_ref.get.return_value = campus_snapshot

    with pytest.raises(CampusNotFoundError):
        assign_user_to_campus("missing-campus", "student-456")

    user_ref.get.assert_not_called()


def test_assign_user_to_inactive_campus(mock_assignment_firestore):
    """Verify assign user to inactive campus."""
    from app.modules.campuses.service import (
        CampusInactiveError,
        assign_user_to_campus,
    )

    _, campus_ref, user_ref = mock_assignment_firestore

    campus_snapshot = MagicMock()
    campus_snapshot.exists = True
    campus_snapshot.to_dict.return_value = {
        "name": "Inactive University",
        "isActive": False,
    }

    campus_ref.get.return_value = campus_snapshot

    with pytest.raises(CampusInactiveError):
        assign_user_to_campus("campus-123", "student-456")

    user_ref.get.assert_not_called()


def test_assign_missing_user(mock_assignment_firestore):
    """Verify assign missing user."""
    from app.modules.campuses.service import (
        UserNotFoundError,
        assign_user_to_campus,
    )

    db, campus_ref, user_ref = mock_assignment_firestore

    campus_snapshot = MagicMock()
    campus_snapshot.exists = True
    campus_snapshot.to_dict.return_value = {
        "name": "Techno India University",
        "isActive": True,
    }

    user_snapshot = MagicMock()
    user_snapshot.exists = False

    campus_ref.get.return_value = campus_snapshot
    user_ref.get.return_value = user_snapshot

    with pytest.raises(UserNotFoundError):
        assign_user_to_campus("campus-123", "missing-user")

    db.transaction.return_value.update.assert_not_called()
