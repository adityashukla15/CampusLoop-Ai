from typing import Any

from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists

from app.database.firestore import get_firestore_client


USERS_COLLECTION = "users"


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
