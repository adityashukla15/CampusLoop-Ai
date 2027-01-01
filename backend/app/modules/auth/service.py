"""Provide service application functionality."""

from typing import Any

from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists

from app.core.firestore_pagination import apply_document_id_cursor
from app.database.firestore import get_firestore_client


USERS_COLLECTION = "users"
AUDIT_COLLECTION = "audit_logs"


class AdminTargetNotFoundError(Exception):
    """Represent AdminTargetNotFoundError data and behavior."""

    pass


class AdminSelfRoleChangeError(Exception):
    """Represent AdminSelfRoleChangeError data and behavior."""

    pass


def sync_user_profile(firebase_user: dict[str, Any]) -> dict[str, Any]:
    """
    Create a Firestore profile if it does not already exist.

    Existing profiles are never overwritten during synchronization.
    """

    uid = firebase_user["uid"]
    db = get_firestore_client()
    user_ref = db.collection(USERS_COLLECTION).document(uid)

    profile_data = {
        "uid": uid,
        "email": firebase_user.get("email"),
        "displayName": firebase_user.get("name"),
        "photoURL": firebase_user.get("picture"),
        "role": "STUDENT",
        "status": "ACTIVE",
        "emailVerified": bool(firebase_user.get("email_verified", False)),
        "department": None,
        "year": None,
        "campusId": None,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }

    try:
        user_ref.create(profile_data)
    except AlreadyExists:
        pass

    snapshot = user_ref.get()

    if not snapshot.exists:
        raise RuntimeError("User profile could not be created or retrieved.")

    return snapshot.to_dict()


def get_user_profile(uid: str) -> dict[str, Any] | None:
    """
    Retrieve a user profile using its Firebase UID.
    """

    db = get_firestore_client()
    snapshot = db.collection(USERS_COLLECTION).document(uid).get()

    if not snapshot.exists:
        return None

    return snapshot.to_dict()


def update_user_profile(
    uid: str,
    update_data: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Update explicitly allowed profile fields.
    """

    if not update_data:
        raise ValueError("At least one profile field must be provided.")

    db = get_firestore_client()
    user_ref = db.collection(USERS_COLLECTION).document(uid)

    snapshot = user_ref.get()

    if not snapshot.exists:
        return None

    update_data["updatedAt"] = firestore.SERVER_TIMESTAMP
    user_ref.update(update_data)

    updated_snapshot = user_ref.get()

    return updated_snapshot.to_dict()


def list_admin_users(
    limit: int = 50,
    role: str | None = None,
    status: str | None = None,
    search: str | None = None,
    unassigned: bool = False,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List admin users."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("User limit must be between 1 and 100.")

    db = get_firestore_client()
    query = db.collection(USERS_COLLECTION)
    needle = search.strip().lower() if search else None
    query = apply_document_id_cursor(
        query,
        db,
        USERS_COLLECTION,
        start_after,
        lambda profile: (
            (role is None or profile.get("role") == role)
            and (status is None or profile.get("status") == status)
            and (not unassigned or not profile.get("campusId"))
            and (
                needle is None
                or needle
                in " ".join(
                    str(profile.get(field, ""))
                    for field in ("uid", "email", "displayName", "department")
                ).lower()
            )
        ),
    )
    snapshots = query.limit(limit).stream()
    users: list[dict[str, Any]] = []

    for snapshot in snapshots:
        profile = snapshot.to_dict() or {}
        if role and profile.get("role") != role:
            continue
        if status and profile.get("status") != status:
            continue
        if unassigned and profile.get("campusId"):
            continue
        if needle:
            searchable = " ".join(
                [
                    str(profile.get("uid", "")),
                    str(profile.get("email", "")),
                    str(profile.get("displayName", "")),
                    str(profile.get("department", "")),
                ]
            ).lower()
            if needle not in searchable:
                continue
        users.append(profile)

    return users


def get_admin_user(target_uid: str) -> dict[str, Any] | None:
    """Return admin user."""
    db = get_firestore_client()
    snapshot = db.collection(USERS_COLLECTION).document(target_uid).get()
    if not snapshot.exists:
        return None
    return snapshot.to_dict()


def update_admin_user(
    target_uid: str,
    actor_uid: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """Update admin user."""
    db = get_firestore_client()
    user_ref = db.collection(USERS_COLLECTION).document(target_uid)
    snapshot = user_ref.get()

    if not snapshot.exists:
        raise AdminTargetNotFoundError("Target user does not exist.")

    current = snapshot.to_dict() or {}

    if "role" in updates and target_uid == actor_uid:
        raise AdminSelfRoleChangeError("Administrators cannot change their own role.")

    firestore_updates = {"updatedAt": firestore.SERVER_TIMESTAMP}
    if "role" in updates:
        firestore_updates["role"] = updates["role"]
    if "status" in updates:
        firestore_updates["status"] = updates["status"]

    if len(firestore_updates) == 1:
        return current

    user_ref.update(firestore_updates)

    db.collection(AUDIT_COLLECTION).document().set(
        {
            "action": "ADMIN_USER_UPDATED",
            "actorUid": actor_uid,
            "targetUid": target_uid,
            "changes": updates,
            "previous": {
                "role": current.get("role"),
                "status": current.get("status"),
            },
            "createdAt": firestore.SERVER_TIMESTAMP,
        }
    )

    updated = user_ref.get()
    return updated.to_dict() or current
