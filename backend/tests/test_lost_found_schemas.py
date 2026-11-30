from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.modules.lost_found.schemas import ReportCreate, ReportUpdate, ClaimReview


def valid_report():
    return {
        "report_type": "LOST",
        "item_title": "Black backpack",
        "description": "A black backpack with a laptop compartment.",
        "category": "BAGS",
        "location": "Central Library",
        "lost_found_date": date.today() - timedelta(days=1),
    }


def test_valid_report_schema():
    report = ReportCreate(**valid_report())
    assert report.item_title == "Black backpack"


@pytest.mark.parametrize("field,value", [
    ("item_title", "   "),
    ("description", ""),
    ("location", " "),
])
def test_report_text_fields_reject_empty_values(field, value):
    payload = valid_report()
    payload[field] = value
    with pytest.raises(ValidationError):
        ReportCreate(**payload)


def test_report_rejects_unexpected_fields():
    payload = valid_report()
    payload["campus_id"] = "client-supplied"
    with pytest.raises(ValidationError):
        ReportCreate(**payload)


def test_report_rejects_future_date():
    payload = valid_report()
    payload["lost_found_date"] = date.today() + timedelta(days=1)
    with pytest.raises(ValidationError):
        ReportCreate(**payload)


def test_empty_report_update_rejected():
    with pytest.raises(ValidationError):
        ReportUpdate()


def test_report_update_rejects_status_workflow_field():
    with pytest.raises(ValidationError):
        ReportUpdate(status="CLOSED")


def test_public_image_metadata_excludes_internal_fields():
    from app.modules.lost_found.schemas import PublicImageMetadata
    with pytest.raises(ValidationError):
        PublicImageMetadata(
            image_id="image",
            signed_url="https://example.invalid/signed",
            file_size=10,
            mime_type="image/png",
            uploaded_at="2026-11-01T00:00:00Z",
            file_id="secret-file-id",
        )
