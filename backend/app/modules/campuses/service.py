"""Provide service application functionality."""

from typing import Any

from firebase_admin import firestore

from app.database.firestore import get_firestore_client
from app.core.firestore_pagination import apply_document_id_cursor


CAMPUSES_COLLECTION = "campuses"
CAMPUS_CODES_COLLECTION = "campus_codes"
USERS_COLLECTION = "users"
AUDIT_COLLECTION = "campus_assignment_audit"


class CampusNotFoundError(Exception):
    """Represent CampusNotFoundError data and behavior."""

    pass


class CampusCodeAlreadyExistsError(Exception):
    """Represent CampusCodeAlreadyExistsError data and behavior."""

    pass


class UserNotFoundError(Exception):
    """Represent UserNotFoundError data and behavior."""

    pass


class CampusInactiveError(Exception):
    """Represent CampusInactiveError data and behavior."""

    pass


def serialize_campus(campus_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Convert Firestore campus document into API-friendly data."""

    return {
        "id": campus_id,
        "name": data["name"],
        "code": data["code"],
        "description": data.get("description"),
        "address": data["address"],
        "contact_email": data.get("contactEmail"),
        "contact_phone": data.get("contactPhone"),
        "is_active": data.get("isActive", True),
        "created_at": data["createdAt"],
        "updated_at": data["updatedAt"],
    }


def create_campus(campus_data: dict[str, Any]) -> dict[str, Any]:
    """Create a campus while enforcing globally unique campus codes."""

    db = get_firestore_client()

    campus_ref = db.collection(CAMPUSES_COLLECTION).document()
    code_ref = db.collection(CAMPUS_CODES_COLLECTION).document(campus_data["code"])

    document_data = {
        "name": campus_data["name"],
        "code": campus_data["code"],
        "description": campus_data.get("description"),
        "address": campus_data["address"],
        "contactEmail": campus_data.get("contact_email"),
        "contactPhone": campus_data.get("contact_phone"),
        "isActive": True,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }

    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(transaction):
        """Create transaction."""
        existing_code = code_ref.get(transaction=transaction)

        if existing_code.exists:
            raise CampusCodeAlreadyExistsError(
                "A campus with this code already exists."
            )

        transaction.set(code_ref, {"campus_id": campus_ref.id})
        transaction.set(campus_ref, document_data)

    create_transaction(transaction)

    snapshot = campus_ref.get()

    if not snapshot.exists:
        raise RuntimeError("Campus creation could not be verified.")

    return serialize_campus(snapshot.id, snapshot.to_dict())


def get_campus(campus_id: str) -> dict[str, Any] | None:
    """Retrieve a campus using its document ID."""

    db = get_firestore_client()

    snapshot = db.collection(CAMPUSES_COLLECTION).document(campus_id).get()

    if not snapshot.exists:
        return None

    return serialize_campus(snapshot.id, snapshot.to_dict())


def list_campuses(
    active_only: bool = True,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List campuses with a bounded result size."""

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Campus limit must be between 1 and 100.")

    db = get_firestore_client()

    query = db.collection(CAMPUSES_COLLECTION)

    if active_only:
        query = query.where("isActive", "==", True)

    query = apply_document_id_cursor(
        query,
        db,
        CAMPUSES_COLLECTION,
        start_after,
        lambda data: not active_only or data.get("isActive", True) is True,
    )
    snapshots = query.limit(limit).stream()

    return [serialize_campus(snapshot.id, snapshot.to_dict()) for snapshot in snapshots]


def update_campus(
    campus_id: str,
    update_data: dict[str, Any],
) -> dict[str, Any]:
    """Update a campus and maintain campus-code uniqueness."""

    if not update_data:
        raise ValueError("At least one campus field must be provided.")

    db = get_firestore_client()

    campus_ref = db.collection(CAMPUSES_COLLECTION).document(campus_id)

    transaction = db.transaction()

    @firestore.transactional
    def update_transaction(transaction):
        """Update transaction."""
        campus_snapshot = campus_ref.get(transaction=transaction)

        if not campus_snapshot.exists:
            raise CampusNotFoundError("Campus does not exist.")

        current_data = campus_snapshot.to_dict()
        old_code = current_data["code"]
        new_code = update_data.get("code", old_code)

        new_code_ref = db.collection(CAMPUS_CODES_COLLECTION).document(new_code)

        if new_code != old_code:
            existing_code = new_code_ref.get(transaction=transaction)

            if existing_code.exists:
                raise CampusCodeAlreadyExistsError(
                    "A campus with this code already exists."
                )

        field_mapping = {
            "name": "name",
            "code": "code",
            "description": "description",
            "address": "address",
            "contact_email": "contactEmail",
            "contact_phone": "contactPhone",
            "is_active": "isActive",
        }

        payload = {field_mapping[key]: value for key, value in update_data.items()}

        payload["updatedAt"] = firestore.SERVER_TIMESTAMP

        if new_code != old_code:
            old_code_ref = db.collection(CAMPUS_CODES_COLLECTION).document(old_code)

            transaction.delete(old_code_ref)
            transaction.set(
                new_code_ref,
                {"campus_id": campus_id},
            )

        transaction.update(campus_ref, payload)

    update_transaction(transaction)

    updated_snapshot = campus_ref.get()

    if not updated_snapshot.exists:
        raise RuntimeError("Updated campus could not be retrieved.")

    return serialize_campus(
        updated_snapshot.id,
        updated_snapshot.to_dict(),
    )


def assign_user_to_campus(
    campus_id: str,
    uid: str,
    actor_uid: str | None = None,
) -> dict[str, Any]:
    """Assign an existing user to an active campus transactionally."""

    db = get_firestore_client()

    campus_ref = db.collection(CAMPUSES_COLLECTION).document(campus_id)

    user_ref = db.collection(USERS_COLLECTION).document(uid)

    transaction = db.transaction()

    @firestore.transactional
    def assign_transaction(transaction):
        """Perform the assign transaction operation."""
        campus_snapshot = campus_ref.get(transaction=transaction)

        if not campus_snapshot.exists:
            raise CampusNotFoundError("Campus does not exist.")

        campus_data = campus_snapshot.to_dict()

        if not campus_data.get("isActive", True):
            raise CampusInactiveError("Campus is inactive.")

        user_snapshot = user_ref.get(transaction=transaction)

        if not user_snapshot.exists:
            raise UserNotFoundError("User does not exist.")

        previous_campus_id = user_snapshot.to_dict().get("campusId")

        if previous_campus_id == campus_id:
            return campus_data["name"]

        transaction.update(
            user_ref,
            {
                "campusId": campus_id,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )

        if actor_uid:
            transaction.set(
                db.collection(AUDIT_COLLECTION).document(),
                {
                    "action": "CAMPUS_ASSIGNED",
                    "actorUid": actor_uid,
                    "targetUid": uid,
                    "previousCampusId": previous_campus_id,
                    "newCampusId": campus_id,
                    "campusId": campus_id,
                    "createdAt": firestore.SERVER_TIMESTAMP,
                },
            )

        return campus_data["name"]

    campus_name = assign_transaction(transaction)

    return {
        "uid": uid,
        "campus_id": campus_id,
        "campus_name": campus_name,
    }
