import pytest
from pydantic import ValidationError

from app.schemas.organization import OrganizationUpdateRequest


def test_update_request_accepts_name_only():
    request = OrganizationUpdateRequest(name="Updated Organization")

    assert request.name == "Updated Organization"
    assert request.model_dump(exclude_unset=True) == {"name": "Updated Organization"}


def test_update_request_accepts_description_only():
    request = OrganizationUpdateRequest(description="Updated description")

    assert request.description == "Updated description"
    assert request.model_dump(exclude_unset=True) == {
        "description": "Updated description"
    }


def test_update_request_normalizes_name():
    request = OrganizationUpdateRequest(name="  Updated Organization  ")

    assert request.name == "Updated Organization"


def test_update_request_normalizes_description():
    request = OrganizationUpdateRequest(description="  Updated description  ")

    assert request.description == "Updated description"


@pytest.mark.parametrize("description", [None, ""])
def test_update_request_allows_clearing_description(description):
    request = OrganizationUpdateRequest(description=description)

    assert request.description is None
    assert request.model_dump(exclude_unset=True) == {"description": None}


def test_update_request_normalizes_whitespace_description_to_none():
    request = OrganizationUpdateRequest(description="   ")

    assert request.description is None


def test_update_request_rejects_null_name():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(name=None)


@pytest.mark.parametrize("name", ["", "   "])
def test_update_request_rejects_blank_name(name):
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(name=name)


def test_update_request_rejects_empty_payload():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest()


def test_update_request_rejects_unexpected_fields():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(name="Updated Organization", status="inactive")


def test_update_request_rejects_server_controlled_fields():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(
            name="Updated Organization",
            organization_id="00000000-0000-0000-0000-000000000001",
        )


def test_update_request_rejects_name_longer_than_200_characters():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(name="A" * 201)


def test_update_request_rejects_description_longer_than_5000_characters():
    with pytest.raises(ValidationError):
        OrganizationUpdateRequest(description="A" * 5001)


def test_update_request_preserves_omitted_fields():
    request = OrganizationUpdateRequest(name="Updated Organization")

    assert request.model_fields_set == {"name"}
    assert request.model_dump(exclude_unset=True) == {"name": "Updated Organization"}
