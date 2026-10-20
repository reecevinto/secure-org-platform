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
