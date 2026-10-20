import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.models.user import User
from app.schemas.organization import OrganizationCreateRequest
from app.services.organization import create_organization


def create_persisted_user_and_session(
    db: DatabaseSession,
    email: str,
) -> tuple[User, AuthSession]:
    user = User(
        email=email,
        password_hash="integration-test-hash",
        first_name="Integration",
        last_name="Tester",
        status="registered",
    )
    db.add(user)
    db.flush()

    auth_session = AuthSession(
        user_id=user.id,
        session_identifier=f"integration-session-{uuid.uuid4()}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(auth_session)
    db.commit()
    db.refresh(user)
    db.refresh(auth_session)

    return user, auth_session


def clean_up_user_data(
    db: DatabaseSession,
    user_id: uuid.UUID,
) -> None:
    db.rollback()

    organization_ids = select(OrganizationMembership.organization_id).where(
        OrganizationMembership.user_id == user_id,
    )

    db.query(Organization).filter(
        Organization.id.in_(organization_ids),
    ).delete(synchronize_session=False)

    db.query(AuthSession).filter(
        AuthSession.user_id == user_id,
    ).delete(synchronize_session=False)

    db.query(User).filter(
        User.id == user_id,
    ).delete(synchronize_session=False)

    db.commit()


def test_postgres_organization_creation_persists_owner_membership(
    integration_client: tuple[TestClient, DatabaseSession],
    unique_test_email: str,
) -> None:
    client, db = integration_client
    user, auth_session = create_persisted_user_and_session(
        db,
        unique_test_email,
    )

    try:
        response = client.post(
            "/api/v1/organizations",
            headers={
                "session-identifier": auth_session.session_identifier,
            },
            json={
                "name": f"Integration Organization {uuid.uuid4()}",
                "description": "PostgreSQL integration test",
            },
        )

        assert response.status_code == 201, response.text
        body = response.json()
        organization_id = uuid.UUID(body["id"])

        organization = db.get(Organization, organization_id)
        assert organization is not None
        assert organization.name == body["name"]
        assert organization.description == "PostgreSQL integration test"
        assert organization.status == "active"

        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user.id,
            ),
        )

        assert membership is not None
        assert membership.role == "owner"
        assert membership.status == "active"
        assert body["membership"]["id"] == str(membership.id)

    finally:
        clean_up_user_data(db, user.id)


def test_postgres_membership_failure_rolls_back_organization_insert(
    db: DatabaseSession,
    unique_test_email: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, auth_session = create_persisted_user_and_session(
        db,
        unique_test_email,
    )
    organization_name = f"Rollback Organization {uuid.uuid4()}"

    original_flush = db.flush
    flush_count = 0

    def fail_on_second_flush() -> None:
        nonlocal flush_count
        flush_count += 1

        if flush_count == 2:
            raise RuntimeError("simulated membership persistence failure")

        original_flush()

    monkeypatch.setattr(db, "flush", fail_on_second_flush)

    try:
        with pytest.raises(
            RuntimeError,
            match="simulated membership persistence failure",
        ):
            create_organization(
                db,
                session=auth_session,
                request=OrganizationCreateRequest(
                    name=organization_name,
                ),
            )

        db.rollback()

        persisted_organization = db.scalar(
            select(Organization).where(
                Organization.name == organization_name,
            ),
        )

        assert persisted_organization is None

    finally:
        monkeypatch.setattr(db, "flush", original_flush)
        clean_up_user_data(db, user.id)
