from sqlalchemy.orm import Session as DatabaseSession

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateRequest,
    OrganizationCreateResponse,
    OrganizationMembershipSummary,
)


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
