import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateRequest,
    OrganizationUpdateRequest,
)
from app.services.organization import (
    OrganizationNotFoundError,
    OrganizationUpdateForbiddenError,
    create_organization,
    update_organization_for_member,
)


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


def create_organization_and_membership(
    *,
    role: str = "owner",
    status: str = "active",
) -> tuple[Organization, OrganizationMembership]:
    now = datetime.now(UTC)

    organization = Organization(
        id=uuid.uuid4(),
        name="Original Organization",
        description="Original description",
        status="active",
        created_at=now,
        updated_at=now,
    )

    membership = OrganizationMembership(
        id=uuid.uuid4(),
        organization_id=organization.id,
        user_id=uuid.uuid4(),
        role=role,
        status=status,
        created_at=now,
        updated_at=now,
    )

    return organization, membership


def create_update_mock_db(
    organization: Organization,
    membership: OrganizationMembership,
) -> MagicMock:
    db = MagicMock(spec=DatabaseSession)
    db.execute.return_value.one_or_none.return_value = (
        organization,
        membership,
    )
    db.refresh.side_effect = lambda obj: None

    return db


def test_update_organization_allows_owner() -> None:
    organization, membership = create_organization_and_membership()
    db = create_update_mock_db(organization, membership)

    response = update_organization_for_member(
        db,
        organization_id=organization.id,
        user_id=membership.user_id,
        request=OrganizationUpdateRequest(
            name="Updated Organization",
        ),
    )

    assert response.id == organization.id
    assert response.name == "Updated Organization"
    assert response.description == "Original description"

    db.commit.assert_called_once()
    db.rollback.assert_not_called()
    db.refresh.assert_called_once_with(organization)


def test_update_organization_allows_admin() -> None:
    organization, membership = create_organization_and_membership(
        role="admin",
    )
    db = create_update_mock_db(organization, membership)

    response = update_organization_for_member(
        db,
        organization_id=organization.id,
        user_id=membership.user_id,
        request=OrganizationUpdateRequest(
            description="Updated description",
        ),
    )

    assert response.name == "Original Organization"
    assert response.description == "Updated description"

    db.commit.assert_called_once()
    db.rollback.assert_not_called()


@pytest.mark.parametrize(
    "role",
    ["manager", "standard_user", "read_only"],
)
def test_update_organization_rejects_insufficient_role(
    role: str,
) -> None:
    organization, membership = create_organization_and_membership(
        role=role,
    )
    db = create_update_mock_db(organization, membership)

    with pytest.raises(OrganizationUpdateForbiddenError):
        update_organization_for_member(
            db,
            organization_id=organization.id,
            user_id=membership.user_id,
            request=OrganizationUpdateRequest(
                name="Unauthorized Update",
            ),
        )

    assert organization.name == "Original Organization"
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_update_organization_rejects_missing_active_membership() -> None:
    organization, membership = create_organization_and_membership()
    db = create_update_mock_db(organization, membership)
    db.execute.return_value.one_or_none.return_value = None

    with pytest.raises(OrganizationNotFoundError):
        update_organization_for_member(
            db,
            organization_id=organization.id,
            user_id=membership.user_id,
            request=OrganizationUpdateRequest(
                name="Unauthorized Update",
            ),
        )

    db.commit.assert_not_called()


def test_update_organization_rolls_back_on_commit_failure() -> None:
    organization, membership = create_organization_and_membership()
    db = create_update_mock_db(organization, membership)
    db.commit.side_effect = RuntimeError("simulated commit failure")

    with pytest.raises(RuntimeError, match="simulated commit failure"):
        update_organization_for_member(
            db,
            organization_id=organization.id,
            user_id=membership.user_id,
            request=OrganizationUpdateRequest(
                name="Updated Organization",
            ),
        )

    db.rollback.assert_called_once()
