import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.models.user import User


def create_user_and_session(
    db: DatabaseSession,
    email: str,
) -> tuple[User, AuthSession]:
    user = User(
        email=email,
        password_hash="integration-test-hash",
        first_name="Organization",
        last_name="Reader",
        status="registered",
    )
    db.add(user)
    db.flush()

    auth_session = AuthSession(
        user_id=user.id,
        session_identifier=f"organization-read-{uuid.uuid4()}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(auth_session)
    db.commit()
    db.refresh(user)
    db.refresh(auth_session)

    return user, auth_session


def create_organization(
    db: DatabaseSession,
    *,
    name: str,
    user: User,
    membership_status: str,
) -> Organization:
    organization = Organization(
        name=name,
        description=f"Description for {name}",
        status="active",
    )
    db.add(organization)
    db.flush()

    db.add(
        OrganizationMembership(
            organization_id=organization.id,
            user_id=user.id,
            role="owner",
            status=membership_status,
        )
    )
    db.commit()
    db.refresh(organization)

    return organization


def clean_up_user_data(
    db: DatabaseSession,
    user_id: uuid.UUID,
) -> None:
    db.rollback()

    organization_ids = select(OrganizationMembership.organization_id).where(
        OrganizationMembership.user_id == user_id,
    )

    db.execute(
        delete(Organization).where(
            Organization.id.in_(organization_ids),
        ),
    )
    db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user_id,
        ),
    )
    db.execute(
        delete(User).where(
            User.id == user_id,
        ),
    )
    db.commit()


@pytest.fixture
def organization_read_client(
    integration_client: tuple[TestClient, DatabaseSession],
) -> tuple[TestClient, DatabaseSession]:
    return integration_client


def test_list_organizations_returns_only_active_memberships_with_pagination(
    organization_read_client: tuple[TestClient, DatabaseSession],
    unique_test_email: str,
) -> None:
    client, db = organization_read_client
    user, auth_session = create_user_and_session(db, unique_test_email)

    try:
        active_one = create_organization(
            db,
            name=f"Active One {uuid.uuid4()}",
            user=user,
            membership_status="active",
        )
        active_two = create_organization(
            db,
            name=f"Active Two {uuid.uuid4()}",
            user=user,
            membership_status="active",
        )
        suspended = create_organization(
            db,
            name=f"Suspended {uuid.uuid4()}",
            user=user,
            membership_status="suspended",
        )

        headers = {
            "session-identifier": auth_session.session_identifier,
        }

        response = client.get(
            "/api/v1/organizations",
            headers=headers,
            params={"limit": 1, "offset": 0},
        )

        assert response.status_code == 200, response.text

        body = response.json()
        assert body["limit"] == 1
        assert body["offset"] == 0
        assert body["total"] == 2
        assert len(body["items"]) == 1
        returned_ids = {item["id"] for item in body["items"]}
        assert returned_ids.issubset(
            {
                str(active_one.id),
                str(active_two.id),
            }
        )
        assert str(suspended.id) not in returned_ids

        second_page = client.get(
            "/api/v1/organizations",
            headers=headers,
            params={"limit": 1, "offset": 1},
        )

        assert second_page.status_code == 200, second_page.text

        second_body = second_page.json()
        assert second_body["total"] == 2
        assert len(second_body["items"]) == 1
        assert second_body["items"][0]["id"] != body["items"][0]["id"]

    finally:
        clean_up_user_data(db, user.id)


@pytest.mark.parametrize(
    ("limit", "offset"),
    [
        (0, 0),
        (101, 0),
        (1, -1),
    ],
)
def test_list_organizations_rejects_invalid_pagination(
    organization_read_client: tuple[TestClient, DatabaseSession],
    unique_test_email: str,
    limit: int,
    offset: int,
) -> None:
    client, db = organization_read_client
    user, auth_session = create_user_and_session(db, unique_test_email)

    try:
        response = client.get(
            "/api/v1/organizations",
            headers={
                "session-identifier": auth_session.session_identifier,
            },
            params={"limit": limit, "offset": offset},
        )

        assert response.status_code == 422

    finally:
        clean_up_user_data(db, user.id)


def test_get_organization_requires_active_membership_and_hides_inaccessible_resources(
    organization_read_client: tuple[TestClient, DatabaseSession],
    unique_test_email: str,
) -> None:
    client, db = organization_read_client
    user, auth_session = create_user_and_session(db, unique_test_email)
    unrelated: Organization | None = None

    try:
        active = create_organization(
            db,
            name=f"Accessible {uuid.uuid4()}",
            user=user,
            membership_status="active",
        )
        suspended = create_organization(
            db,
            name=f"Suspended {uuid.uuid4()}",
            user=user,
            membership_status="suspended",
        )

        unrelated = Organization(
            name=f"Unrelated {uuid.uuid4()}",
            description="Belongs to another tenant",
            status="active",
        )
        db.add(unrelated)
        db.commit()
        db.refresh(unrelated)

        headers = {
            "session-identifier": auth_session.session_identifier,
        }

        accessible_response = client.get(
            f"/api/v1/organizations/{active.id}",
            headers=headers,
        )

        assert accessible_response.status_code == 200
        assert accessible_response.json()["id"] == str(active.id)
        assert "membership" not in accessible_response.json()

        inaccessible_ids = (
            suspended.id,
            unrelated.id,
            uuid.uuid4(),
        )

        for organization_id in inaccessible_ids:
            response = client.get(
                f"/api/v1/organizations/{organization_id}",
                headers=headers,
            )
            assert response.status_code == 404

    finally:
        clean_up_user_data(db, user.id)

        if unrelated is not None:
            db.execute(
                delete(Organization).where(
                    Organization.id == unrelated.id,
                ),
            )
            db.commit()


def test_organization_read_endpoints_require_authentication(
    organization_read_client: tuple[TestClient, DatabaseSession],
) -> None:
    client, _ = organization_read_client

    list_response = client.get("/api/v1/organizations")
    detail_response = client.get(
        f"/api/v1/organizations/{uuid.uuid4()}",
    )

    assert list_response.status_code == 401
    assert detail_response.status_code == 401
