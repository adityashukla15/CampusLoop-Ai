"""Provide image service application functionality."""

from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from imagekitio import ImageKit

from app.core.config import settings


REPORTS_COLLECTION = "lost_found_reports"
AUDIT_COLLECTION = "lost_found_audit_logs"
IMAGE_FOLDER = "/campusloop/lost-found/"
MAX_IMAGE_SIZE = 5 * 1024 * 1024
logger = logging.getLogger(__name__)


class _LazyFirestore:
    """Represent LazyFirestore data and behavior."""

    def __getattr__(self, name):
        from firebase_admin import (  # pylint: disable=import-outside-toplevel
            firestore as firebase_firestore,
        )

        return getattr(firebase_firestore, name)


firestore = _LazyFirestore()


def get_firestore_client():
    """Return firestore client."""
    from app.database.firestore import (  # pylint: disable=import-outside-toplevel
        get_firestore_client as get_client,
    )

    return get_client()


def _get_legacy_firestore():
    """Return legacy firestore."""
    return firestore, get_firestore_client()


class ImageKitConfigurationError(RuntimeError):
    """Represent ImageKitConfigurationError data and behavior."""



class InvalidImageError(ValueError):
    """Represent InvalidImageError data and behavior."""



class ImageKitUploadError(RuntimeError):
    """Represent ImageKitUploadError data and behavior."""



class ImageKitSigningError(RuntimeError):
    """Represent ImageKitSigningError data and behavior."""



class ImageKitFileNotFoundError(ImageKitSigningError):
    """Represent ImageKitFileNotFoundError data and behavior."""



class ImageKitDeleteError(RuntimeError):
    """Represent ImageKitDeleteError data and behavior."""



def detect_image_format(content: bytes) -> tuple[str, str] | None:
    """Return a supported image MIME type and extension from its file signature."""
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "gif"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def get_imagekit_client() -> ImageKit:
    """Return imagekit client."""
    missing = [
        name
        for name, value in (
            ("IMAGEKIT_PUBLIC_KEY", settings.IMAGEKIT_PUBLIC_KEY),
            ("IMAGEKIT_PRIVATE_KEY", settings.IMAGEKIT_PRIVATE_KEY),
            ("IMAGEKIT_URL_ENDPOINT", settings.IMAGEKIT_URL_ENDPOINT),
        )
        if not value
    ]
    if missing:
        raise ImageKitConfigurationError(
            "ImageKit is not configured. Missing: " + ", ".join(missing)
        )
    return ImageKit(private_key=settings.IMAGEKIT_PRIVATE_KEY)


def build_signed_url(file_id: str) -> str:
    """Build signed url."""
    if not settings.IMAGEKIT_URL_ENDPOINT:
        raise ImageKitConfigurationError(
            "ImageKit is not configured. Set IMAGEKIT_URL_ENDPOINT."
        )
    if not isinstance(file_id, str) or not file_id.strip():
        raise ImageKitSigningError("Stored ImageKit file ID is invalid.")
    expiry = settings.IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS
    if expiry < 1 or expiry > 3600:
        raise ImageKitConfigurationError(
            "IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS must be between 1 and 3600."
        )
    client = get_imagekit_client()
    try:
        provider_file = client.files.get(file_id)
    except Exception as exc:
        if getattr(exc, "status_code", None) == 404:
            raise ImageKitFileNotFoundError(
                "The ImageKit file is no longer available."
            ) from exc
        raise ImageKitSigningError(
            "Could not retrieve ImageKit file metadata."
        ) from exc

    provider_file_id = _sdk_value(provider_file, "file_id") or _sdk_value(
        provider_file, "fileId"
    )
    file_path = _sdk_value(provider_file, "file_path") or _sdk_value(
        provider_file, "filePath"
    )
    is_private_file = _sdk_value(
        provider_file,
        "is_private_file",
        _sdk_value(provider_file, "isPrivateFile"),
    )
    if (
        provider_file_id != file_id
        or not isinstance(file_path, str)
        or not file_path.startswith(IMAGE_FOLDER)
        or is_private_file is not True
    ):
        raise ImageKitSigningError("ImageKit returned invalid private-file metadata.")

    try:
        return client.helper.build_url(
            src=file_path,
            signed=True,
            expires_in=expiry,
            url_endpoint=settings.IMAGEKIT_URL_ENDPOINT,
        )
    except Exception as exc:
        raise ImageKitSigningError("Could not generate signed ImageKit URL.") from exc


def _sdk_value(response: Any, name: str, default: Any = None) -> Any:
    """Perform the sdk value operation."""
    if isinstance(response, dict):
        return response.get(name, default)
    return getattr(response, name, default)


def _safe_delete(
    file_id: str,
    db,
    report_id: str,
    image_id: str,
    uploader_uid: str,
    campus_id: str,
) -> bool:
    """Perform the safe delete operation."""
    try:
        get_imagekit_client().files.delete(file_id)
        return True
    except Exception:  # pylint: disable=broad-exception-caught
        logger.error(
            "ImageKit cleanup failed after an upload error "
            "(report_id=%s, image_id=%s); manual provider cleanup may be required.",
            report_id,
            image_id,
        )
        try:
            db.collection(AUDIT_COLLECTION).document().set(
                {
                    "claimId": None,
                    "reportId": report_id,
                    "actorUid": uploader_uid,
                    "action": "IMAGE_UPLOAD_CLEANUP_REQUIRED",
                    "campusId": campus_id,
                    "details": {
                        "imageId": image_id,
                        "fileId": file_id,
                    },
                    "createdAt": firestore.SERVER_TIMESTAMP,
                }
            )
        except Exception:  # pylint: disable=broad-exception-caught
            logger.error(
                "ImageKit upload cleanup recovery record could not be saved "
                "(report_id=%s, image_id=%s).",
                report_id,
                image_id,
            )
        return False


def upload_report_image(
    report_id: str,
    uploader_uid: str,
    campus_id: str,
    content: bytes,
) -> dict[str, Any]:
    """Perform the upload report image operation."""
    if len(content) > MAX_IMAGE_SIZE:
        raise InvalidImageError("Image exceeds the 5 MB size limit.")
    detected = detect_image_format(content)
    if detected is None:
        raise InvalidImageError("Unsupported or invalid image content.")
    mime_type, extension = detected

    _, db = _get_legacy_firestore()
    report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
    snapshot = report_ref.get()
    if not snapshot.exists:
        raise FileNotFoundError("Report does not exist.")
    report_data = snapshot.to_dict()
    if report_data.get("campusId") != campus_id:
        raise PermissionError("Report belongs to another campus.")

    image_id = uuid4().hex
    file_name = f"{uuid4().hex}.{extension}"
    client = get_imagekit_client()
    try:
        upload_args = {
            "file": content,
            "file_name": file_name,
            "folder": IMAGE_FOLDER,
            "use_unique_file_name": True,
            "is_private_file": True,
        }
        if settings.IMAGEKIT_PUBLIC_KEY:
            upload_args["public_key"] = settings.IMAGEKIT_PUBLIC_KEY
        response = client.files.upload(**upload_args)
    except Exception as exc:
        raise ImageKitUploadError("ImageKit upload failed.") from exc

    file_id = _sdk_value(response, "file_id") or _sdk_value(response, "fileId")
    url = _sdk_value(response, "url")
    file_size = _sdk_value(response, "size", len(content))
    if not file_id:
        raise ImageKitUploadError("ImageKit returned no file ID.")
    if not url:
        _safe_delete(file_id, db, report_id, image_id, uploader_uid, campus_id)
        raise ImageKitUploadError("ImageKit returned no delivery URL.")

    try:
        signed_url = build_signed_url(file_id)
    except (ImageKitConfigurationError, ImageKitSigningError):
        _safe_delete(file_id, db, report_id, image_id, uploader_uid, campus_id)
        raise

    metadata = {
        "image_id": image_id,
        "file_id": file_id,
        "file_name": file_name,
        "url": url,
        "file_size": int(file_size),
        "mime_type": mime_type,
        "uploaded_by": uploader_uid,
        "uploaded_at": datetime.now(timezone.utc),
    }
    audit_ref = db.collection(AUDIT_COLLECTION).document()
    try:
        transaction = db.transaction()

        @firestore.transactional
        def persist(transaction):
            """Perform the persist operation."""
            latest = report_ref.get(transaction=transaction)
            if not latest.exists:
                raise FileNotFoundError("Report does not exist.")
            latest_data = latest.to_dict()
            if latest_data.get("campusId") != campus_id:
                raise PermissionError("Report belongs to another campus.")
            latest_images = list(latest_data.get("images", []))
            if any(
                image.get("image_id") == metadata["image_id"] for image in latest_images
            ):
                return
            latest_images.append(metadata)
            transaction.update(
                report_ref,
                {
                    "images": latest_images,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )
            transaction.set(
                audit_ref,
                {
                    "claimId": None,
                    "reportId": report_id,
                    "actorUid": uploader_uid,
                    "action": "IMAGE_UPLOADED",
                    "campusId": campus_id,
                    "details": {"imageId": metadata["image_id"], "mimeType": mime_type},
                    "createdAt": firestore.SERVER_TIMESTAMP,
                },
            )

        persist(transaction)
    except (FileNotFoundError, PermissionError):
        _safe_delete(file_id, db, report_id, image_id, uploader_uid, campus_id)
        raise
    except Exception as exc:
        _safe_delete(file_id, db, report_id, image_id, uploader_uid, campus_id)
        raise RuntimeError("Report image metadata could not be saved.") from exc
    return {
        "image_id": metadata["image_id"],
        "signed_url": signed_url,
        "file_size": metadata["file_size"],
        "mime_type": metadata["mime_type"],
        "uploaded_at": metadata["uploaded_at"],
    }


def list_report_images(report_id: str, campus_id: str) -> list[dict[str, Any]]:
    """List report images."""
    _, db = _get_legacy_firestore()
    snapshot = db.collection(REPORTS_COLLECTION).document(report_id).get()
    if not snapshot.exists:
        raise FileNotFoundError("Report does not exist.")
    data = snapshot.to_dict()
    if data.get("campusId") != campus_id:
        raise PermissionError("Report belongs to another campus.")
    public_images = []
    for image in data.get("images", []):
        image_id, file_id, file_size, mime_type, uploaded_at = (
            _validated_image_metadata(image)
        )
        public_images.append(
            {
                "image_id": image_id,
                "signed_url": build_signed_url(file_id),
                "file_size": file_size,
                "mime_type": mime_type,
                "uploaded_at": uploaded_at,
            }
        )
    return public_images


def _validated_image_metadata(
    image: dict[str, Any],
) -> tuple[str, str, int, str, Any]:
    """Validate persisted image fields and return their normalized values."""
    image_id = image.get("image_id")
    file_id = image.get("file_id")
    file_size = image.get("file_size", 0)
    mime_type = image.get("mime_type")
    uploaded_at = image.get("uploaded_at")
    if not all(
        (
            isinstance(image_id, str) and bool(image_id),
            isinstance(file_id, str) and bool(file_id),
            not isinstance(file_size, bool)
            and isinstance(file_size, int)
            and file_size >= 0,
            isinstance(mime_type, str) and bool(mime_type),
            uploaded_at is not None,
        )
    ):
        raise ImageKitSigningError("Stored image metadata is invalid.")
    return image_id, file_id, file_size, mime_type, uploaded_at


def delete_report_image(
    report_id: str,
    image_id: str,
    campus_id: str,
    actor_uid: str | None = None,
) -> None:
    """Delete report image."""
    _, db = _get_legacy_firestore()
    report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
    snapshot = report_ref.get()
    if not snapshot.exists:
        raise FileNotFoundError("Report does not exist.")
    data = snapshot.to_dict()
    if data.get("campusId") != campus_id:
        raise PermissionError("Report belongs to another campus.")
    images = list(data.get("images", []))
    target = next(
        (image for image in images if image.get("image_id") == image_id), None
    )
    if target is None:
        return

    client = get_imagekit_client()
    transaction = db.transaction()
    audit_ref = db.collection(AUDIT_COLLECTION).document()
    removed_metadata = []

    @firestore.transactional
    def remove_metadata(transaction):
        """Remove metadata."""
        removed_metadata.clear()
        latest = report_ref.get(transaction=transaction)
        if not latest.exists:
            raise FileNotFoundError("Report does not exist.")
        latest_data = latest.to_dict()
        if latest_data.get("campusId") != campus_id:
            raise PermissionError("Report belongs to another campus.")
        latest_images = list(latest_data.get("images", []))
        latest_target = next(
            (image for image in latest_images if image.get("image_id") == image_id),
            None,
        )
        if latest_target is None:
            return False
        removed_metadata.append(latest_target)
        remaining = [
            image for image in latest_images if image.get("image_id") != image_id
        ]
        transaction.update(
            report_ref,
            {
                "images": remaining,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.set(
            audit_ref,
            {
                "claimId": None,
                "reportId": report_id,
                "actorUid": actor_uid or "SYSTEM",
                "action": "IMAGE_DELETE_STARTED",
                "campusId": campus_id,
                "details": {
                    "imageId": image_id,
                    "fileId": latest_target["file_id"],
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )
        return True

    if not remove_metadata(transaction):
        return

    try:
        client.files.delete(removed_metadata[0]["file_id"])
    except Exception as exc:
        restoration_failed = False
        try:
            restore_transaction = db.transaction()

            @firestore.transactional
            def restore_metadata(transaction):
                """Perform the restore metadata operation."""
                latest = report_ref.get(transaction=transaction)
                if not latest.exists:
                    raise FileNotFoundError(
                        "Report disappeared during image deletion recovery."
                    )
                latest_data = latest.to_dict()
                latest_images = list(latest_data.get("images", []))
                if not any(
                    image.get("image_id") == image_id for image in latest_images
                ):
                    latest_images.append(removed_metadata[0])
                    transaction.update(
                        report_ref,
                        {
                            "images": latest_images,
                            "updatedAt": firestore.SERVER_TIMESTAMP,
                        },
                    )
                transaction.update(
                    audit_ref,
                    {
                        "action": "IMAGE_DELETE_FAILED",
                        "details": {
                            "imageId": image_id,
                            "metadataRestored": True,
                        },
                    },
                )

            restore_metadata(restore_transaction)
        except Exception:  # pylint: disable=broad-exception-caught
            restoration_failed = True
            logger.error(
                "Image metadata restoration failed after provider deletion failure "
                "(report_id=%s, image_id=%s); manual reconciliation is required.",
                report_id,
                image_id,
            )
            try:
                audit_ref.update(
                    {
                        "action": "IMAGE_DELETE_RECOVERY_REQUIRED",
                        "details": {
                            "imageId": image_id,
                            "fileId": removed_metadata[0]["file_id"],
                            "metadataRestored": False,
                        },
                    }
                )
            except Exception:  # pylint: disable=broad-exception-caught
                logger.error(
                    "Could not update the image deletion audit record "
                    "(report_id=%s, image_id=%s).",
                    report_id,
                    image_id,
                )
        message = (
            "Image deletion failed and metadata recovery requires attention."
            if restoration_failed
            else "ImageKit deletion failed."
        )
        raise ImageKitDeleteError(message) from exc

    try:
        audit_ref.update(
            {
                "action": "IMAGE_DELETED",
                "details": {"imageId": image_id},
            }
        )
    except Exception:  # pylint: disable=broad-exception-caught
        logger.error(
            "Image deletion succeeded but its audit record could not be finalized "
            "(report_id=%s, image_id=%s).",
            report_id,
            image_id,
        )
