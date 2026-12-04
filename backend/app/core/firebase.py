from functools import lru_cache
import os
from pathlib import Path

import firebase_admin
from firebase_admin import credentials
from google.auth.credentials import AnonymousCredentials
from google.auth.exceptions import DefaultCredentialsError

from app.core.config import settings


class _AnonymousFirebaseCredential(credentials.Base):
    def get_credential(self):
        return AnonymousCredentials()


@lru_cache
def get_firebase_app():
    """
    Initialize Firebase Admin SDK once and return the Firebase app.
    """

    emulator_enabled = (
        settings.USE_FIREBASE_EMULATORS
        or bool(settings.FIRESTORE_EMULATOR_HOST)
        or bool(settings.FIREBASE_AUTH_EMULATOR_HOST)
    )

    if emulator_enabled:
        firestore_host = (
            settings.FIRESTORE_EMULATOR_HOST
            or "127.0.0.1:8080"
        )
        auth_host = (
            settings.FIREBASE_AUTH_EMULATOR_HOST
            or "127.0.0.1:9099"
        )
        os.environ["FIRESTORE_EMULATOR_HOST"] = firestore_host
        os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = auth_host

    project_id = settings.FIREBASE_PROJECT_ID
    if emulator_enabled and not project_id:
        project_id = "demo-campusloop-emulator"

    if not project_id:
        raise RuntimeError(
            "FIREBASE_PROJECT_ID is missing from environment configuration."
        )

    if emulator_enabled:
        firebase_credential = _AnonymousFirebaseCredential()
    elif settings.GOOGLE_APPLICATION_CREDENTIALS:
        credential_path = Path(settings.GOOGLE_APPLICATION_CREDENTIALS)
        if not credential_path.is_absolute():
            backend_root = Path(__file__).resolve().parents[2]
            credential_path = backend_root / credential_path

        if not credential_path.is_file():
            raise RuntimeError(
                "Firebase service account credentials file was not found."
            )
        firebase_credential = credentials.Certificate(str(credential_path))
    else:
        try:
            firebase_credential = credentials.ApplicationDefault()
        except (ValueError, OSError, DefaultCredentialsError) as exc:
            raise RuntimeError(
                "Firebase ADC credentials are unavailable."
            ) from exc

    options = {"projectId": project_id}

    try:
        return firebase_admin.get_app()
    except ValueError:
        return firebase_admin.initialize_app(
            firebase_credential,
            options,
        )