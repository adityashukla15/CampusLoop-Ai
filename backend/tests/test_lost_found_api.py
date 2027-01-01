"""Provide test lost found api functionality and tests."""

from functools import partial
from unittest.mock import patch

import pytest

from api_test_support import user_profile_patch
from app.main import app
from app.modules.lost_found.image_service import (
    ImageKitFileNotFoundError,
    ImageKitSigningError,
)
from app.modules.lost_found.service import ReportNotFoundError, ReportStateError


TEST_USER = {"uid": "lost-user", "email": "lost@example.com", "email_verified": True}
AUTH_TEST_APPLICATION = app
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


authenticate = partial(
    user_profile_patch,
    TEST_USER,
    campus_id="campus-1",
    include_campus_id=True,
)


def test_lost_found_requires_authentication(authenticated_client):
    """Verify lost found requires authentication."""
    response = authenticated_client.get("/api/v1/lost-found/reports")
    assert response.status_code == 401


def test_lost_found_rejects_suspended_user(authenticated_client):
    """Verify lost found rejects suspended user."""
    with authenticate(status="SUSPENDED"), patch("app.api.v1.lost_found.list_reports"):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports",
            headers={"Authorization": "Bearer test"},
        )
    assert response.status_code == 403


def test_review_claim_maps_missing_report_to_404(authenticated_client):
    """Verify review claim maps missing report to 404."""
    with (
        authenticate(role="STAFF"),
        patch(
            "app.api.v1.lost_found.review_claim",
            side_effect=ReportNotFoundError("Report does not exist."),
        ),
    ):
        response = authenticated_client.patch(
            "/api/v1/lost-found/claims/claim-1/review",
            json={"decision": "APPROVED"},
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "REPORT_NOT_FOUND"


def test_cancel_claim_maps_missing_report_to_404(authenticated_client):
    """Verify cancel claim maps missing report to 404."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.cancel_claim",
            side_effect=ReportNotFoundError("Report does not exist."),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/claims/claim-1/cancel",
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "REPORT_NOT_FOUND"


def test_cancel_claim_maps_terminal_report_to_409(authenticated_client):
    """Verify cancel claim maps terminal report to 409."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.cancel_claim",
            side_effect=ReportStateError("This report is already terminal."),
        ),
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/claims/claim-1/cancel",
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "REPORT_NOT_CANCELLABLE"


def test_upload_image_returns_only_public_metadata(authenticated_client):
    """Verify upload image returns only public metadata."""
    private_metadata = {
        "image_id": "image-1",
        "file_id": "private-file-id",
        "file_name": "internal-random-name.png",
        "url": "https://ik.imagekit.io/public/permanent.png",
        "file_size": len(PNG),
        "mime_type": "image/png",
        "uploaded_by": TEST_USER["uid"],
        "uploaded_at": "2026-12-01T00:00:00Z",
        "signed_url": "https://ik.imagekit.io/private/signed.png?ik-t=123&ik-s=sig",
    }
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.get_report",
            return_value={"reporter_uid": TEST_USER["uid"], "campus_id": "campus-1"},
        ),
        patch(
            "app.api.v1.lost_found.upload_report_image",
            return_value=private_metadata,
        ) as upload,
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/reports/report-1/images",
            files={"file": ("user-controlled-name.txt", PNG, "text/plain")},
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 201
    result = response.json()
    assert set(result) == {
        "image_id",
        "signed_url",
        "file_size",
        "mime_type",
        "uploaded_at",
    }
    assert result["image_id"] == "image-1"
    assert result["signed_url"] == private_metadata["signed_url"]
    serialized = response.text
    for private_field in ("file_id", "file_name", "uploaded_by"):
        assert private_field not in serialized
    assert private_metadata["url"] not in serialized
    upload.assert_called_once_with("report-1", TEST_USER["uid"], "campus-1", PNG)


def test_upload_signing_failure_returns_safe_error_without_metadata(
    authenticated_client,
):
    """Verify upload signing failure returns safe error without metadata."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.get_report",
            return_value={"reporter_uid": TEST_USER["uid"], "campus_id": "campus-1"},
        ),
        patch(
            "app.api.v1.lost_found.upload_report_image",
            side_effect=ImageKitSigningError("provider-specific private failure"),
        ) as upload,
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/reports/report-1/images",
            files={"file": ("image.png", PNG, "image/png")},
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "IMAGEKIT_SIGNING_FAILED"
    assert "provider-specific private failure" not in response.text
    upload.assert_called_once()


def test_upload_image_rejects_cross_campus_before_upload(authenticated_client):
    """Verify upload image rejects cross campus before upload."""
    from app.modules.lost_found.service import ReportCampusMismatchError

    with (
        user_profile_patch(
            TEST_USER,
            campus_id="campus-2",
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.lost_found.get_report",
            side_effect=ReportCampusMismatchError("different campus"),
        ),
        patch("app.api.v1.lost_found.upload_report_image") as upload,
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/reports/report-1/images",
            files={"file": ("image.png", PNG, "image/png")},
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_MISMATCH"
    upload.assert_not_called()


def test_upload_image_rejects_non_owner_before_upload(authenticated_client):
    """Verify upload image rejects non owner before upload."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.get_report",
            return_value={"reporter_uid": "another-user", "campus_id": "campus-1"},
        ),
        patch("app.api.v1.lost_found.upload_report_image") as upload,
    ):
        response = authenticated_client.post(
            "/api/v1/lost-found/reports/report-1/images",
            files={"file": ("image.png", PNG, "image/png")},
            headers={"Authorization": "Bearer test"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "REPORT_NOT_OWNED"
    upload.assert_not_called()


def test_list_images_signing_failure_returns_safe_502(authenticated_client):
    """Verify list images signing failure returns safe 502."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.list_report_images",
            side_effect=ImageKitSigningError(
                "private provider response and credentials"
            ),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports/report-1/images",
            headers={"Authorization": "Bearer test-token"},
        )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "IMAGEKIT_SIGNING_FAILED"
    assert "private provider response" not in response.text
    assert "credentials" not in response.text


def test_list_images_requires_authentication(authenticated_client):
    """Verify list images requires authentication."""
    response = authenticated_client.get(
        "/api/v1/lost-found/reports/report-1/images",
    )

    assert response.status_code == 401


def test_list_images_returns_signed_items_with_expected_schema(authenticated_client):
    """Verify list images returns signed items with expected schema."""
    image = {
        "image_id": "image-1",
        "signed_url": "https://ik.imagekit.io/private/signed.png?ik-t=123&ik-s=sig",
        "file_size": len(PNG),
        "mime_type": "image/png",
        "uploaded_at": "2026-12-01T00:00:00Z",
    }
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.list_report_images",
            return_value=[image],
        ) as list_images,
    ):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports/report-1/images",
            headers={"Authorization": "Bearer unit-test-token"},
        )

    assert response.status_code == 200
    assert response.json() == {"items": [image]}
    list_images.assert_called_once_with("report-1", "campus-1")


def test_list_images_preserves_campus_authorization(authenticated_client):
    """Verify list images preserves campus authorization."""
    with (
        user_profile_patch(
            TEST_USER,
            campus_id="campus-2",
            include_campus_id=True,
        ),
        patch(
            "app.api.v1.lost_found.list_report_images",
            side_effect=PermissionError("different campus"),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports/report-1/images",
            headers={"Authorization": "Bearer unit-test-token"},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAMPUS_MISMATCH"


def test_list_images_maps_missing_provider_file_safely(authenticated_client):
    """Verify list images maps missing provider file safely."""
    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.list_report_images",
            side_effect=ImageKitFileNotFoundError("provider-specific file data"),
        ),
    ):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports/report-1/images",
            headers={"Authorization": "Bearer unit-test-token"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "IMAGE_NOT_FOUND"
    assert "provider-specific file data" not in response.text


def test_matches_exhaust_scan_but_mark_top_results_truncated(authenticated_client):
    """Verify matches exhaust scan but mark top results truncated."""
    scored_matches = [
        {
            "candidate_report_id": f"candidate-{index}",
            "similarity_score": 0.5,
            "confidence_score": 0.5,
            "matching_factors": {
                "title": 0.5,
                "description": 0.5,
                "category": 0.5,
                "location": 0.5,
                "date": 0.5,
            },
            "explanation": "Potential match.",
        }
        for index in range(101)
    ]
    source = {
        "id": "source",
        "reporter_uid": "source-owner",
        "report_type": "LOST",
        "campus_id": "campus-1",
    }

    with (
        authenticate(),
        patch(
            "app.api.v1.lost_found.get_report",
            return_value=source,
        ),
        patch(
            "app.api.v1.lost_found.iter_matching_reports",
            return_value=iter(()),
        ),
        patch(
            "app.api.v1.lost_found.find_matches",
            return_value=scored_matches,
        ) as find,
        patch("app.api.v1.lost_found.notify"),
    ):
        response = authenticated_client.get(
            "/api/v1/lost-found/reports/source/matches",
            headers={"Authorization": "Bearer test-token"},
        )

    assert response.status_code == 200
    assert len(response.json()) == 100
    assert response.headers["x-matches-truncated"] == "true"
    assert find.call_args.kwargs["max_results"] == 101
