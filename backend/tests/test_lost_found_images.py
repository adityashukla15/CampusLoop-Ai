"""Provide test lost found images functionality and tests."""

import inspect
from unittest.mock import MagicMock, patch

from imagekitio import ImageKit
import pytest

from app.modules.lost_found.image_service import (
    build_signed_url,
    get_imagekit_client,
    IMAGE_FOLDER,
    ImageKitConfigurationError,
    ImageKitDeleteError,
    ImageKitFileNotFoundError,
    ImageKitSigningError,
    InvalidImageError,
    _safe_delete,
    delete_report_image,
    list_report_images,
    upload_report_image,
)


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def test_missing_imagekit_credentials_raise_configuration_error():
    """Verify missing imagekit credentials raise configuration error."""
    with (
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PUBLIC_KEY",
            None,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PRIVATE_KEY",
            None,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            None,
        ),
        pytest.raises(ImageKitConfigurationError, match="Missing:"),
    ):
        get_imagekit_client()


def test_imagekit_client_initializes_with_configured_credentials():
    """Verify imagekit client initializes with configured credentials."""
    with (
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PUBLIC_KEY",
            "public-test-value",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PRIVATE_KEY",
            "private-test-value",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        patch(
            "app.modules.lost_found.image_service.ImageKit",
        ) as imagekit,
    ):
        get_imagekit_client()

    imagekit.assert_called_once_with(private_key="private-test-value")


def test_installed_imagekit_sdk_client_and_upload_signature_are_compatible():
    """Verify installed imagekit sdk client and upload signature are compatible."""
    with (
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PUBLIC_KEY",
            "public-test-value",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PRIVATE_KEY",
            "private-test-value",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
    ):
        client = get_imagekit_client()

    assert isinstance(client, ImageKit)
    inspect.signature(client.files.upload).bind(
        file=PNG,
        file_name="test.png",
        folder=IMAGE_FOLDER,
        use_unique_file_name=True,
        is_private_file=True,
        public_key="public-test-value",
    )
    inspect.signature(client.files.get).bind("provider-file-id")
    inspect.signature(client.helper.build_url).bind(
        src="/campusloop/lost-found/provider-name.png",
        signed=True,
        expires_in=120,
        url_endpoint="https://ik.imagekit.io/test",
    )


def test_signed_url_uses_canonical_provider_file_path_and_expiry():
    """Verify signed url uses canonical provider file path and expiry."""
    client = MagicMock()
    client.files.get.return_value = {
        "file_id": "provider-file-id",
        "file_path": "/campusloop/lost-found/canonical-name.png",
        "is_private_file": True,
    }
    client.helper.build_url.return_value = "https://signed.example/image"

    with (
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS",
            120,
        ),
    ):
        signed_url = build_signed_url("provider-file-id")

    client.files.get.assert_called_once_with("provider-file-id")
    assert signed_url == "https://signed.example/image"
    client.helper.build_url.assert_called_once_with(
        src="/campusloop/lost-found/canonical-name.png",
        signed=True,
        expires_in=120,
        url_endpoint="https://ik.imagekit.io/test",
    )


def test_missing_provider_file_is_reported_without_provider_details():
    """Verify missing provider file is reported without provider details."""
    client = MagicMock()
    error = RuntimeError("private provider response")
    error.status_code = 404
    client.files.get.side_effect = error

    with (
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        pytest.raises(ImageKitFileNotFoundError) as raised,
    ):
        build_signed_url("provider-file-id")

    assert "private provider response" not in str(raised.value)


def test_provider_metadata_failure_is_reported_without_provider_details():
    """Verify provider metadata failure is reported without provider details."""
    client = MagicMock()
    client.files.get.side_effect = RuntimeError("private provider response")

    with (
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        pytest.raises(ImageKitSigningError) as raised,
    ):
        build_signed_url("provider-file-id")

    assert "private provider response" not in str(raised.value)


@pytest.mark.parametrize(
    "provider_file",
    [
        None,
        {"file_id": "provider-file-id", "is_private_file": True},
        {
            "file_id": "provider-file-id",
            "file_path": "/another-folder/image.png",
            "is_private_file": True,
        },
        {
            "file_id": "provider-file-id",
            "file_path": "/campusloop/lost-found/image.png",
            "is_private_file": False,
        },
    ],
)
def test_invalid_provider_file_metadata_is_rejected(provider_file):
    """Verify invalid provider file metadata is rejected."""
    client = MagicMock()
    client.files.get.return_value = provider_file

    with (
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        pytest.raises(ImageKitSigningError),
    ):
        build_signed_url("provider-file-id")

    client.helper.build_url.assert_not_called()


def test_list_report_images_resolves_file_id_and_returns_public_schema():
    """Verify list report images resolves file id and returns public schema."""
    db = MagicMock()
    report_ref = db.collection.return_value.document.return_value
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {
            "campusId": "campus",
            "images": [
                {
                    "image_id": "image-1",
                    "file_id": "provider-file-id",
                    "file_name": "stored-random-name.png",
                    "file_size": len(PNG),
                    "mime_type": "image/png",
                    "uploaded_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    )
    client = MagicMock()
    client.files.get.return_value = {
        "file_id": "provider-file-id",
        "file_path": "/campusloop/lost-found/canonical-name.png",
        "is_private_file": True,
    }
    client.helper.build_url.return_value = "https://signed.example/image"

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client",
            return_value=db,
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS",
            120,
        ),
    ):
        images = list_report_images("report-1", "campus")

    client.files.get.assert_called_once_with("provider-file-id")
    assert images == [
        {
            "image_id": "image-1",
            "signed_url": "https://signed.example/image",
            "file_size": len(PNG),
            "mime_type": "image/png",
            "uploaded_at": "2026-12-01T00:00:00Z",
        }
    ]
    assert client.helper.build_url.call_args.kwargs["src"] == (
        "/campusloop/lost-found/canonical-name.png"
    )


def test_list_report_images_rejects_boolean_file_size():
    """Verify persisted image metadata rejects bool as an integer file size."""
    db = MagicMock()
    report_ref = db.collection.return_value.document.return_value
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {
            "campusId": "campus",
            "images": [
                {
                    "image_id": "image-1",
                    "file_id": "provider-file-id",
                    "file_size": True,
                    "mime_type": "image/png",
                    "uploaded_at": "2026-12-01T00:00:00Z",
                }
            ],
        },
    )
    with patch(
        "app.modules.lost_found.image_service.get_firestore_client",
        return_value=db,
    ):
        with pytest.raises(ImageKitSigningError, match="metadata is invalid"):
            list_report_images("report-1", "campus")


def test_image_over_size_limit_rejected():
    """Verify image over size limit rejected."""
    with pytest.raises(InvalidImageError, match="5 MB"):
        upload_report_image("report", "user", "campus", b"x" * (5 * 1024 * 1024 + 1))


def test_invalid_image_content_rejected():
    """Verify invalid image content rejected."""
    db = MagicMock()
    with patch(
        "app.modules.lost_found.image_service.get_firestore_client", return_value=db
    ):
        try:
            upload_report_image("report", "user", "campus", b"not-an-image")
        except InvalidImageError:
            return
    raise AssertionError("Invalid image was accepted")


def test_image_delete_removes_metadata():
    """Verify image delete removes metadata."""
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {
            "campusId": "campus",
            "images": [{"image_id": "image", "file_id": "file"}],
        },
    )
    db.collection.return_value.document.return_value = report_ref

    client = MagicMock()
    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.firestore.transactional",
            new=lambda function: function,
        ),
    ):
        delete_report_image("report", "image", "campus")

    client.files.delete.assert_called_once_with("file")
    db.transaction.return_value.update.assert_called_once()


def test_private_upload_flag_and_signed_url_configuration():
    """Verify private upload flag and signed url configuration."""
    client = MagicMock()
    client.helper.build_url.return_value = "https://signed.example/image"
    client.files.get.return_value = {
        "file_id": "file",
        "file_path": "/campusloop/lost-found/provider-generated-name.png",
        "is_private_file": True,
    }
    client.files.upload.return_value = {
        "file_id": "file",
        "url": "https://private.example/image",
        "size": 100,
    }
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {"campusId": "campus", "images": []},
    )
    db.collection.return_value.document.return_value = report_ref

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.firestore.transactional",
            new=lambda function: function,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS",
            120,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_PUBLIC_KEY",
            "public-test-value",
        ),
    ):
        result = upload_report_image("report", "user", "campus", PNG)

    assert client.files.upload.call_args.kwargs["is_private_file"] is True
    assert client.files.upload.call_args.kwargs["public_key"] == "public-test-value"
    assert result["signed_url"] == "https://signed.example/image"
    assert set(result) == {
        "image_id",
        "signed_url",
        "file_size",
        "mime_type",
        "uploaded_at",
    }
    client.files.get.assert_called_once_with("file")
    assert client.helper.build_url.call_args_list[0].kwargs["src"] == (
        "/campusloop/lost-found/provider-generated-name.png"
    )
    assert client.helper.build_url.call_args_list[0].kwargs["signed"] is True
    assert client.helper.build_url.call_args_list[0].kwargs["expires_in"] == 120
    assert (
        client.helper.build_url.call_args_list[0].kwargs["url_endpoint"]
        == "https://ik.imagekit.io/test"
    )
    persisted_images = db.transaction.return_value.update.call_args.args[1]["images"]
    assert len(persisted_images) == 1
    assert set(persisted_images[0]) == {
        "image_id",
        "file_id",
        "file_name",
        "url",
        "file_size",
        "mime_type",
        "uploaded_by",
        "uploaded_at",
    }
    assert "signed_url" not in persisted_images[0]
    audit_payload = db.transaction.return_value.set.call_args.args[1]
    assert audit_payload["action"] == "IMAGE_UPLOADED"
    assert audit_payload["claimId"] is None


def test_signing_failure_cleans_up_upload_before_metadata_persistence():
    """Verify signing failure cleans up upload before metadata persistence."""
    client = MagicMock()
    client.files.upload.return_value = {
        "file_id": "private-file-id",
        "url": "https://ik.imagekit.io/private/permanent.png",
        "size": len(PNG),
    }
    client.files.get.return_value = {
        "file_id": "private-file-id",
        "file_path": "/campusloop/lost-found/provider-generated-name.png",
        "is_private_file": True,
    }
    client.helper.build_url.side_effect = ValueError("provider-specific error")
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {"campusId": "campus", "images": []},
    )
    db.collection.return_value.document.return_value = report_ref

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
            "https://ik.imagekit.io/test",
        ),
    ):
        try:
            upload_report_image("report", "user", "campus", PNG)
        except ImageKitSigningError:
            pass
        else:
            raise AssertionError("Signing failure did not fail the upload")

    client.files.delete.assert_called_once_with("private-file-id")
    db.transaction.assert_not_called()
    assert report_ref.update.call_count == 0


def image_delete_db(report_ref, audit_ref):
    """Perform the image delete db operation."""
    db = MagicMock()
    report_collection = MagicMock()
    report_collection.document.return_value = report_ref
    audit_collection = MagicMock()
    audit_collection.document.return_value = audit_ref
    db.collection.side_effect = lambda name: (
        report_collection if name == "lost_found_reports" else audit_collection
    )
    return db


def test_image_delete_failure_restores_metadata_and_audits_failure():
    """Verify image delete failure restores metadata and audits failure."""
    image = {"image_id": "image", "file_id": "private-file"}
    report_ref = MagicMock()
    snapshots = [
        {"campusId": "campus", "images": [image]},
        {"campusId": "campus", "images": [image]},
        {"campusId": "campus", "images": []},
    ]
    report_ref.get.side_effect = [
        MagicMock(exists=True, to_dict=lambda data=data: data) for data in snapshots
    ]
    audit_ref = MagicMock()
    db = image_delete_db(report_ref, audit_ref)
    remove_transaction = MagicMock()
    restore_transaction = MagicMock()
    db.transaction.side_effect = [remove_transaction, restore_transaction]
    client = MagicMock()
    client.files.delete.side_effect = RuntimeError("private provider details")

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.firestore.transactional",
            new=lambda function: function,
        ),
        pytest.raises(ImageKitDeleteError, match="ImageKit deletion failed"),
    ):
        delete_report_image("report", "image", "campus")

    assert remove_transaction.update.call_args.args[1]["images"] == []
    assert restore_transaction.update.call_args_list[0].args[1]["images"] == [image]
    assert (
        restore_transaction.update.call_args_list[1].args[1]["action"]
        == "IMAGE_DELETE_FAILED"
    )
    assert remove_transaction.set.call_args.args[1]["action"] == "IMAGE_DELETE_STARTED"
    assert (
        remove_transaction.set.call_args.args[1]["details"]["fileId"] == "private-file"
    )
    assert audit_ref.update.call_count == 0


def test_image_delete_and_metadata_restoration_failure_is_logged(caplog):
    """Verify image delete and metadata restoration failure is logged."""
    image = {"image_id": "image", "file_id": "private-file"}
    report_ref = MagicMock()
    remove_transaction = MagicMock()
    restore_transaction = MagicMock()

    def report_get(transaction=None):
        """Perform the report get operation."""
        if transaction is restore_transaction:
            raise RuntimeError("restoration read failed")
        return MagicMock(
            exists=True,
            to_dict=lambda: {"campusId": "campus", "images": [image]},
        )

    report_ref.get.side_effect = report_get
    audit_ref = MagicMock()
    db = image_delete_db(report_ref, audit_ref)
    db.transaction.side_effect = [remove_transaction, restore_transaction]
    client = MagicMock()
    client.files.delete.side_effect = RuntimeError("provider secret")

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.firestore.transactional",
            new=lambda function: function,
        ),
        pytest.raises(ImageKitDeleteError) as raised,
    ):
        delete_report_image("report", "image", "campus")

    assert "recovery requires attention" in str(raised.value)
    assert "provider secret" not in str(raised.value)
    assert "manual reconciliation is required" in caplog.text
    audit_ref.update.assert_called_once_with(
        {
            "action": "IMAGE_DELETE_RECOVERY_REQUIRED",
            "details": {
                "imageId": "image",
                "fileId": "private-file",
                "metadataRestored": False,
            },
        }
    )


def test_image_delete_audit_finalization_failure_does_not_report_delete_failure(caplog):
    """Verify image delete audit finalization failure does not report delete failure."""
    report_ref = MagicMock()
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {
            "campusId": "campus",
            "images": [{"image_id": "image", "file_id": "file"}],
        },
    )
    audit_ref = MagicMock()
    audit_ref.update.side_effect = RuntimeError("database audit failure")
    db = image_delete_db(report_ref, audit_ref)
    transaction = MagicMock()
    db.transaction.return_value = transaction
    client = MagicMock()

    with (
        patch(
            "app.modules.lost_found.image_service.get_firestore_client", return_value=db
        ),
        patch(
            "app.modules.lost_found.image_service.get_imagekit_client",
            return_value=client,
        ),
        patch(
            "app.modules.lost_found.image_service.firestore.transactional",
            new=lambda function: function,
        ),
    ):
        delete_report_image("report", "image", "campus")

    client.files.delete.assert_called_once_with("file")
    assert "audit record could not be finalized" in caplog.text


def test_failed_upload_cleanup_is_recoverable_without_logging_provider_id(caplog):
    """Verify failed upload cleanup is recoverable without logging provider id."""
    db = MagicMock()
    audit_ref = MagicMock()
    db.collection.return_value.document.return_value = audit_ref
    client = MagicMock()
    client.files.delete.side_effect = RuntimeError("provider details")

    with patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ):
        cleaned = _safe_delete(
            "private-file-id",
            db,
            "report-1",
            "image-1",
            "uploader-1",
            "campus-1",
        )

    assert not cleaned
    recovery_record = audit_ref.set.call_args.args[0]
    assert recovery_record["action"] == "IMAGE_UPLOAD_CLEANUP_REQUIRED"
    assert recovery_record["details"]["fileId"] == "private-file-id"
    assert "private-file-id" not in caplog.text
    assert "provider details" not in caplog.text
