import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.schemas.organization import OrganizationCreateRequest
from app.services.organization import create_organization


def create_auth_session() -> AuthSession:
    return AuthSession(
        user_id=uuid.uuid4(),
        session_identifier=f"test-session-{uuid.uuid4()}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def create_mock_db(*, fail_on_flush: int | None = None) -> MagicMock:
    db = MagicMock(spec=DatabaseSession)
    pending_objects: list[object] = []
    flush_count = 0

    def add(obj: object) -> None:
        pending_objects.append(obj)

    def flush() -> None:
        nonlocal flush_count
        flush_count += 1

        if flush_count == fail_on_flush:
            raise RuntimeError("simulated database write failure")

        now = datetime.now(UTC)

        for obj in pending_objects:
            if (
                isinstance(obj, Organization)
                and obj.id is None
                or isinstance(obj, OrganizationMembership)
                and obj.id is None
            ):
                obj.id = uuid.uuid4()
                obj.created_at = now
                obj.updated_at = now

    db.add.side_effect = add
    db.flush.side_effect = flush
    db.refresh.side_effect = lambda obj: None

    return db


def test_create_organization_assigns_authenticated_user_as_owner() -> None:
    db = create_mock_db()
    session = create_auth_session()

    response = create_organization(
        db,
        session=session,
        request=OrganizationCreateRequest(
            name="  Example Organization  ",
            description="  Example description  ",
        ),
    )

    assert response.name == "Example Organization"
    assert response.description == "Example description"
    assert response.status == "active"
    assert response.id is not None
    assert response.created_at is not None
    assert response.updated_at is not None
    assert response.membership.role == "owner"
    assert response.membership.status == "active"

    organization = next(
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], Organization)
    )
    membership = next(
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], OrganizationMembership)
    )

    assert organization.id == response.id
    assert membership.organization_id == organization.id
    assert membership.user_id == session.user_id
    assert membership.role == "owner"
    assert membership.status == "active"

    db.commit.assert_called_once()
    db.rollback.assert_not_called()


def test_create_organization_without_description() -> None:
    db = create_mock_db()

    response = create_organization(
        db,
        session=create_auth_session(),
        request=OrganizationCreateRequest(name="Example Organization"),
    )

    assert response.description is None
    assert response.status == "active"
    db.commit.assert_called_once()


def test_create_organization_rolls_back_if_membership_write_fails() -> None:
    db = create_mock_db(fail_on_flush=2)

    with pytest.raises(RuntimeError, match="simulated database write failure"):
        create_organization(
            db,
            session=create_auth_session(),
            request=OrganizationCreateRequest(name="Example Organization"),
        )

    db.rollback.assert_called_once()
    db.commit.assert_not_called()
