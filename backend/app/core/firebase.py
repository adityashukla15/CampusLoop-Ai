from functools import lru_cache
from pathlib import Path

import firebase_admin
from firebase_admin import credentials

from app.core.config import settings


@lru_cache
def get_firebase_app():
    """
    Initialize Firebase Admin SDK once and return the Firebase app.
    """

    if not settings.FIREBASE_PROJECT_ID:
        raise RuntimeError(
            "FIREBASE_PROJECT_ID is missing from environment configuration."
        )

    credential_path = Path(
        settings.GOOGLE_APPLICATION_CREDENTIALS
    )

    # Resolve relative paths from the backend root.
    if not credential_path.is_absolute():
        backend_root = Path(__file__).resolve().parents[2]
        credential_path = backend_root / credential_path

    if not credential_path.is_file():
        raise RuntimeError(
            "Firebase service account credentials file was not found."
        )

    firebase_credential = credentials.Certificate(
        str(credential_path)
    )

    return firebase_admin.initialize_app(
        firebase_credential,
        {
            "projectId": settings.FIREBASE_PROJECT_ID,
        },
    )