import pytest
from pydantic import ValidationError

from app.modules.campuses.schemas import (
    CampusAddress,
    CampusCreate,
    CampusUpdate,
)


VALID_ADDRESS = {
    "address_line1": "Techno India University",
    "city": "Kolkata",
    "state": "West Bengal",
    "postal_code": "700091",
    "country": "India",
}

VALID_CAMPUS = {
    "name": "Techno India University",
    "code": "tiu-001",
    "address": VALID_ADDRESS,
    "contact_email": "admin@tiu.edu",
    "contact_phone": "+919876543210",
}


def test_valid_campus_creation():
    campus = CampusCreate(**VALID_CAMPUS)

    assert campus.name == "Techno India University"
    assert campus.code == "TIU-001"
    assert campus.address.city == "Kolkata"


def test_campus_name_is_trimmed():
    campus = CampusCreate(
        **{**VALID_CAMPUS, "name": "  Techno India University  "}
    )

    assert campus.name == "Techno India University"


def test_campus_code_is_normalized():
    campus = CampusCreate(
        **{**VALID_CAMPUS, "code": "  tiu_001  "}
    )

    assert campus.code == "TIU_001"


def test_whitespace_only_campus_name_is_rejected():
    with pytest.raises(ValidationError):
        CampusCreate(**{**VALID_CAMPUS, "name": "   "})


def test_invalid_campus_code_is_rejected():
    with pytest.raises(ValidationError):
        CampusCreate(**{**VALID_CAMPUS, "code": "TIU@001"})


def test_invalid_contact_email_is_rejected():
    with pytest.raises(ValidationError):
        CampusCreate(
            **{**VALID_CAMPUS, "contact_email": "invalid-email"}
        )


def test_invalid_contact_phone_is_rejected():
    with pytest.raises(ValidationError):
        CampusCreate(
            **{**VALID_CAMPUS, "contact_phone": "abc123"}
        )


def test_extra_campus_field_is_rejected():
    with pytest.raises(ValidationError):
        CampusCreate(
            **{**VALID_CAMPUS, "role": "ADMIN"}
        )


def test_empty_campus_update_is_rejected():
    with pytest.raises(ValidationError):
        CampusUpdate()


def test_null_required_update_fields_are_rejected():
    for field in ("name", "code", "address", "is_active"):
        with pytest.raises(ValidationError):
            CampusUpdate(**{field: None})


def test_optional_fields_can_be_cleared():
    update = CampusUpdate(
        description=None,
        contact_email=None,
        contact_phone=None,
    )

    assert update.description is None
    assert update.contact_email is None
    assert update.contact_phone is None


def test_valid_campus_update():
    update = CampusUpdate(
        name="Updated Campus Name",
        is_active=False,
    )

    assert update.name == "Updated Campus Name"
    assert update.is_active is False


def test_nested_address_rejects_extra_fields():
    invalid_address = {
        **VALID_ADDRESS,
        "unexpected": "value",
    }

    with pytest.raises(ValidationError):
        CampusAddress(**invalid_address)
