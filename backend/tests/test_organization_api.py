import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session as DatabaseSession

from app.core.authentication import get_current_session
from app.core.database import get_db
from app.main import app
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateResponse,
    OrganizationMembershipSummary,
    OrganizationReadResponse,
)
from app.services.organization import (
    OrganizationNotFoundError,
    OrganizationUpdateForbiddenError,
)


@pytest.fixture
def api_client():
    client = TestClient(app)

    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def create_auth_session() -> AuthSession:
    return AuthSession(
        user_id=uuid.uuid4(),
        session_identifier=f"test-session-{uuid.uuid4()}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def create_response(session: AuthSession) -> OrganizationCreateResponse:
    now = datetime.now(UTC)

    return OrganizationCreateResponse(
        id=uuid.uuid4(),
        name="Example Organization",
        description="Example description",
        status="active",
        created_at=now,
        updated_at=now,
        membership=OrganizationMembershipSummary(
            id=uuid.uuid4(),
            role="owner",
            status="active",
        ),
    )


def configure_api_dependencies(
    session: AuthSession,
) -> MagicMock:
    db = MagicMock(spec=DatabaseSession)

    app.dependency_overrides[get_current_session] = lambda: session

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db

    return db


def create_read_response() -> OrganizationReadResponse:
    now = datetime.now(UTC)

    return OrganizationReadResponse(
        id=uuid.uuid4(),
        name="Example Organization",
        description="Example description",
        status="active",
        created_at=now,
        updated_at=now,
    )


def test_create_organization_returns_201_and_owner_membership(
    api_client: TestClient,
) -> None:
    session = create_auth_session()
    db = MagicMock(spec=DatabaseSession)

    app.dependency_overrides[get_current_session] = lambda: session

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db

    expected = create_response(session)

    with patch(
        "app.api.organizations.create_organization",
        return_value=expected,
    ) as service_mock:
        response = api_client.post(
            "/api/v1/organizations",
            json={
                "name": "Example Organization",
                "description": "Example description",
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == str(expected.id)
    assert body["name"] == "Example Organization"
    assert body["status"] == "active"
    assert body["membership"]["role"] == "owner"
    assert body["membership"]["status"] == "active"

    service_mock.assert_called_once()
    assert service_mock.call_args.kwargs["session"] is session


@pytest.mark.parametrize(
    "field",
    ["owner_id", "user_id", "role", "organization_id"],
)
def test_create_organization_rejects_client_controlled_fields(
    api_client: TestClient,
    field: str,
) -> None:
    app.dependency_overrides[get_current_session] = create_auth_session

    response = api_client.post(
        "/api/v1/organizations",
        json={
            "name": "Example Organization",
            field: str(uuid.uuid4()),
        },
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "name",
    ["", " ", "   "],
)
def test_create_organization_rejects_blank_name(
    api_client: TestClient,
    name: str,
) -> None:
    app.dependency_overrides[get_current_session] = create_auth_session

    response = api_client.post(
        "/api/v1/organizations",
        json={"name": name},
    )

    assert response.status_code == 422


def test_create_organization_requires_authentication(
    api_client: TestClient,
) -> None:
    db = MagicMock(spec=DatabaseSession)
    db.scalar.return_value = None

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db

    response = api_client.post(
        "/api/v1/organizations",
        json={"name": "Example Organization"},
    )

    assert response.status_code == 401


def test_update_organization_returns_200_and_uses_authenticated_user(
    api_client: TestClient,
) -> None:
    session = create_auth_session()
    db = configure_api_dependencies(session)
    expected = create_read_response()

    with patch(
        "app.api.organizations.update_organization_for_member",
        return_value=expected,
    ) as service_mock:
        response = api_client.patch(
            f"/api/v1/organizations/{expected.id}",
            json={
                "name": "Updated Organization",
                "description": "Updated description",
            },
        )

    assert response.status_code == 200
    assert response.json()["id"] == str(expected.id)
    assert response.json()["name"] == expected.name
    assert response.json()["description"] == expected.description
    assert "membership" not in response.json()

    service_mock.assert_called_once()

    call_kwargs = service_mock.call_args.kwargs
    assert service_mock.call_args.args[0] is db
    assert call_kwargs["organization_id"] == expected.id
    assert call_kwargs["user_id"] == session.user_id
    assert call_kwargs["request"].name == "Updated Organization"
    assert call_kwargs["request"].description == "Updated description"


@pytest.mark.parametrize(
    ("service_error", "expected_status"),
    [
        (OrganizationNotFoundError, 404),
        (OrganizationUpdateForbiddenError, 403),
    ],
)
def test_update_organization_maps_service_errors_to_http_status(
    api_client: TestClient,
    service_error: type[Exception],
    expected_status: int,
) -> None:
    session = create_auth_session()
    configure_api_dependencies(session)
    organization_id = uuid.uuid4()

    with patch(
        "app.api.organizations.update_organization_for_member",
        side_effect=service_error,
    ):
        response = api_client.patch(
            f"/api/v1/organizations/{organization_id}",
            json={"name": "Updated Organization"},
        )

    assert response.status_code == expected_status

    if expected_status == 404:
        assert response.json()["detail"] == "Organization not found."


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": None},
        {"name": ""},
        {"name": "   "},
        {"name": "Valid Name", "owner_id": str(uuid.uuid4())},
        {"name": "Valid Name", "user_id": str(uuid.uuid4())},
        {"name": "Valid Name", "organization_id": str(uuid.uuid4())},
        {"name": "Valid Name", "role": "owner"},
        {"name": "Valid Name", "status": "active"},
    ],
)
def test_update_organization_rejects_invalid_or_client_controlled_fields(
    api_client: TestClient,
    payload: dict[str, object],
) -> None:
    session = create_auth_session()
    configure_api_dependencies(session)

    with patch(
        "app.api.organizations.update_organization_for_member",
    ) as service_mock:
        response = api_client.patch(
            f"/api/v1/organizations/{uuid.uuid4()}",
            json=payload,
        )

    assert response.status_code == 422
    service_mock.assert_not_called()


def test_update_organization_requires_authentication(
    api_client: TestClient,
) -> None:
    db = MagicMock(spec=DatabaseSession)

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db

    response = api_client.patch(
        f"/api/v1/organizations/{uuid.uuid4()}",
        json={"name": "Updated Organization"},
    )

    assert response.status_code == 401
