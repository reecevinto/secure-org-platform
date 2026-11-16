from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateRequest,
    OrganizationCreateResponse,
    OrganizationListResponse,
    OrganizationMembershipSummary,
    OrganizationReadResponse,
    OrganizationUpdateRequest,
)


class OrganizationNotFoundError(Exception):
    """Raised when an organization is unavailable to the requesting member."""


class OrganizationUpdateForbiddenError(Exception):
    """Raised when an active member cannot update organization settings."""


def create_organization(
    db: DatabaseSession,
    *,
    session: AuthSession,
    request: OrganizationCreateRequest,
) -> OrganizationCreateResponse:
    """Create an organization and its initial owner membership atomically."""

    organization = Organization(
        name=request.name,
        description=request.description,
        status="active",
    )

    try:
        db.add(organization)
        db.flush()

        membership = OrganizationMembership(
            organization_id=organization.id,
            user_id=session.user_id,
            role="owner",
            status="active",
        )
        db.add(membership)
        db.flush()

        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(organization)
    db.refresh(membership)

    return OrganizationCreateResponse(
        id=organization.id,
        name=organization.name,
        description=organization.description,
        status=organization.status,
        created_at=organization.created_at,
        updated_at=organization.updated_at,
        membership=OrganizationMembershipSummary(
            id=membership.id,
            role=membership.role,
            status=membership.status,
        ),
    )


def list_organizations_for_member(
    db: DatabaseSession,
    *,
    user_id: UUID,
    limit: int,
    offset: int,
) -> OrganizationListResponse:
    """List only organizations where the user has an active membership."""

    membership_scope = (
        select(Organization.id)
        .join(
            OrganizationMembership,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == "active",
        )
    )

    total = db.scalar(select(func.count()).select_from(membership_scope.subquery()))

    organizations = db.scalars(
        select(Organization)
        .join(
            OrganizationMembership,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == "active",
        )
        .order_by(
            Organization.created_at.desc(),
            Organization.id.asc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()

    return OrganizationListResponse(
        items=[
            OrganizationReadResponse.model_validate(organization)
            for organization in organizations
        ],
        limit=limit,
        offset=offset,
        total=total or 0,
    )


def get_organization_for_member(
    db: DatabaseSession,
    *,
    organization_id: UUID,
    user_id: UUID,
) -> OrganizationReadResponse:
    """Retrieve an organization only through an active membership."""

    statement = (
        select(Organization)
        .join(
            OrganizationMembership,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(
            Organization.id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == "active",
        )
    )

    organization = db.scalar(statement)

    if organization is None:
        raise OrganizationNotFoundError

    return OrganizationReadResponse.model_validate(organization)


def update_organization_for_member(
    db: DatabaseSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    request: OrganizationUpdateRequest,
) -> OrganizationReadResponse:
    """Update organization settings for an authorized active member."""

    statement = (
        select(Organization, OrganizationMembership)
        .join(
            OrganizationMembership,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(
            Organization.id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == "active",
        )
    )

    result = db.execute(statement).one_or_none()

    if result is None:
        raise OrganizationNotFoundError

    organization, membership = result

    if membership.role not in {"owner", "admin"}:
        raise OrganizationUpdateForbiddenError

    try:
        updates = request.model_dump(exclude_unset=True)

        for field, value in updates.items():
            setattr(organization, field, value)

        db.commit()
        db.refresh(organization)

    except Exception:
        db.rollback()
        raise

    return OrganizationReadResponse.model_validate(organization)
