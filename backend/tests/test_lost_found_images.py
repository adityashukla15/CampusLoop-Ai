from unittest.mock import MagicMock, patch

import pytest

from app.modules.lost_found.image_service import (
    build_signed_url,
    ImageKitDeleteError,
    ImageKitSigningError,
    InvalidImageError,
    _safe_delete,
    delete_report_image,
    upload_report_image,
)


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def test_invalid_image_content_rejected():
    db = MagicMock()
    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db):
        try:
            upload_report_image("report", "user", "campus", b"not-an-image")
        except InvalidImageError:
            return
    raise AssertionError("Invalid image was accepted")


def test_image_delete_removes_metadata():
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
    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch("app.modules.lost_found.image_service.firestore.transactional", new=lambda function: function):
        delete_report_image("report", "image", "campus")

    client.files.delete.assert_called_once_with("file")
    db.transaction.return_value.update.assert_called_once()


def test_private_upload_flag_and_signed_url_configuration():
    client = MagicMock()
    client.helper.build_url.return_value = "https://signed.example/image"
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

    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch("app.modules.lost_found.image_service.firestore.transactional", new=lambda function: function), patch(
        "app.modules.lost_found.image_service.settings.IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS",
        120,
    ), patch(
        "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
        "https://ik.imagekit.io/test",
    ):
        result = upload_report_image("report", "user", "campus", PNG)
        signed = build_signed_url("test.png")

    assert client.files.upload.call_args.kwargs["is_private_file"] is True
    assert signed == "https://signed.example/image"
    assert result["signed_url"] == "https://signed.example/image"
    assert set(result) == {
        "image_id",
        "signed_url",
        "file_size",
        "mime_type",
        "uploaded_at",
    }
    uploaded_file_name = client.files.upload.call_args.kwargs["file_name"]
    assert client.helper.build_url.call_args_list[0].kwargs["src"] == (
        f"/campusloop/lost-found/{uploaded_file_name}"
    )
    assert client.helper.build_url.call_args_list[0].kwargs["signed"] is True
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
    client = MagicMock()
    client.files.upload.return_value = {
        "file_id": "private-file-id",
        "url": "https://ik.imagekit.io/private/permanent.png",
        "size": len(PNG),
    }
    client.helper.build_url.side_effect = ValueError("provider-specific error")
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = MagicMock(
        exists=True,
        to_dict=lambda: {"campusId": "campus", "images": []},
    )
    db.collection.return_value.document.return_value = report_ref

    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch(
        "app.modules.lost_found.image_service.settings.IMAGEKIT_URL_ENDPOINT",
        "https://ik.imagekit.io/test",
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
    image = {"image_id": "image", "file_id": "private-file"}
    report_ref = MagicMock()
    snapshots = [
        {"campusId": "campus", "images": [image]},
        {"campusId": "campus", "images": [image]},
        {"campusId": "campus", "images": []},
    ]
    report_ref.get.side_effect = [
        MagicMock(exists=True, to_dict=lambda data=data: data)
        for data in snapshots
    ]
    audit_ref = MagicMock()
    db = image_delete_db(report_ref, audit_ref)
    remove_transaction = MagicMock()
    restore_transaction = MagicMock()
    db.transaction.side_effect = [remove_transaction, restore_transaction]
    client = MagicMock()
    client.files.delete.side_effect = RuntimeError("private provider details")

    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch(
        "app.modules.lost_found.image_service.firestore.transactional",
        new=lambda function: function,
    ), pytest.raises(ImageKitDeleteError, match="ImageKit deletion failed"):
        delete_report_image("report", "image", "campus")

    assert remove_transaction.update.call_args.args[1]["images"] == []
    assert restore_transaction.update.call_args_list[0].args[1]["images"] == [image]
    assert restore_transaction.update.call_args_list[1].args[1]["action"] == "IMAGE_DELETE_FAILED"
    assert remove_transaction.set.call_args.args[1]["action"] == "IMAGE_DELETE_STARTED"
    assert remove_transaction.set.call_args.args[1]["details"]["fileId"] == "private-file"
    assert audit_ref.update.call_count == 0


def test_image_delete_and_metadata_restoration_failure_is_logged(caplog):
    image = {"image_id": "image", "file_id": "private-file"}
    report_ref = MagicMock()
    remove_transaction = MagicMock()
    restore_transaction = MagicMock()

    def report_get(transaction=None):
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

    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch(
        "app.modules.lost_found.image_service.firestore.transactional",
        new=lambda function: function,
    ), pytest.raises(ImageKitDeleteError) as raised:
        delete_report_image("report", "image", "campus")

    assert "recovery requires attention" in str(raised.value)
    assert "provider secret" not in str(raised.value)
    assert "manual reconciliation is required" in caplog.text
    audit_ref.update.assert_called_once_with({
        "action": "IMAGE_DELETE_RECOVERY_REQUIRED",
        "details": {
            "imageId": "image",
            "fileId": "private-file",
            "metadataRestored": False,
        },
    })


def test_image_delete_audit_finalization_failure_does_not_report_delete_failure(caplog):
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

    with patch("app.modules.lost_found.image_service.get_firestore_client", return_value=db), patch(
        "app.modules.lost_found.image_service.get_imagekit_client",
        return_value=client,
    ), patch(
        "app.modules.lost_found.image_service.firestore.transactional",
        new=lambda function: function,
    ):
        delete_report_image("report", "image", "campus")

    client.files.delete.assert_called_once_with("file")
    assert "audit record could not be finalized" in caplog.text


def test_failed_upload_cleanup_is_recoverable_without_logging_provider_id(caplog):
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
