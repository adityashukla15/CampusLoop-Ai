from functools import lru_cache
import logging
import os
from pathlib import Path

import firebase_admin
from firebase_admin import credentials
from google.auth.credentials import AnonymousCredentials
from google.auth.exceptions import GoogleAuthError
from firebase_admin.exceptions import FirebaseError

from app.core.config import settings


logger = logging.getLogger(__name__)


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

        credential_exists = credential_path.is_file()
        credential_readable = bool(
            credential_exists and os.access(credential_path, os.R_OK)
        )
        logger.info(
            "Firebase credential file diagnostics exists=%s readable=%s",
            credential_exists,
            credential_readable,
        )
        if not credential_exists or not credential_readable:
            raise RuntimeError(
                "Firebase service account credentials file was not found or is unreadable."
            )
        try:
            firebase_credential = credentials.Certificate(str(credential_path))
        except (ValueError, OSError) as exc:
            logger.warning(
                "Firebase service account credentials could not be loaded."
            )
            raise RuntimeError(
                "Firebase service account credentials are invalid or unreadable."
            ) from exc

        credential_project_id = getattr(
            firebase_credential,
            "project_id",
            None,
        )
        project_matches = bool(
            credential_project_id
            and credential_project_id == project_id
        )
        logger.info(
            "Firebase credential project matches configuration=%s",
            project_matches,
        )
        if credential_project_id and not project_matches:
            raise RuntimeError(
                "Firebase credential project does not match configuration."
            )
    else:
        try:
            firebase_credential = credentials.ApplicationDefault()
        except (ValueError, OSError, GoogleAuthError) as exc:
            raise RuntimeError(
                "Firebase ADC credentials are unavailable."
            ) from exc

    options = {"projectId": project_id}

    try:
        existing_app = firebase_admin.get_app()
    except ValueError:
        existing_app = None

    if existing_app is not None:
        existing_project_id = getattr(existing_app, "project_id", None)
        if existing_project_id and existing_project_id != project_id:
            logger.warning("Firebase Admin project mismatch detected.")
            raise RuntimeError(
                "Firebase Admin is initialized for a different project."
            )
        return existing_app

    try:
        return firebase_admin.initialize_app(
            firebase_credential,
            options,
        )
    except (ValueError, OSError, FirebaseError) as exc:
        logger.warning("Firebase Admin initialization failed.")
        raise RuntimeError(
            "Firebase Admin could not be initialized with the configured credentials."
        ) from exc