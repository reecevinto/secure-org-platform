from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session as DatabaseSession

from app.core.authentication import get_current_session
from app.core.database import get_db
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateRequest,
    OrganizationCreateResponse,
    OrganizationListResponse,
    OrganizationReadResponse,
    OrganizationUpdateRequest,
)
from app.services.organization import (
    OrganizationNotFoundError,
    OrganizationUpdateForbiddenError,
    create_organization,
    get_organization_for_member,
    list_organizations_for_member,
    update_organization_for_member,
)

router = APIRouter(
    prefix="/api/v1/organizations",
    tags=["organizations"],
)


@router.post(
    "",
    response_model=OrganizationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_organization_endpoint(
    request: OrganizationCreateRequest,
    session: Annotated[AuthSession, Depends(get_current_session)],
    db: Annotated[DatabaseSession, Depends(get_db)],
) -> OrganizationCreateResponse:
    """Create an organization for the authenticated user."""

    return create_organization(
        db,
        session=session,
        request=request,
    )


@router.get(
    "",
    response_model=OrganizationListResponse,
    status_code=status.HTTP_200_OK,
)
def list_organizations_endpoint(
    session: Annotated[AuthSession, Depends(get_current_session)],
    db: Annotated[DatabaseSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrganizationListResponse:
    """List organizations where the authenticated user is an active member."""

    return list_organizations_for_member(
        db,
        user_id=session.user_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{organization_id}",
    response_model=OrganizationReadResponse,
    status_code=status.HTTP_200_OK,
)
def get_organization_endpoint(
    organization_id: UUID,
    session: Annotated[AuthSession, Depends(get_current_session)],
    db: Annotated[DatabaseSession, Depends(get_db)],
) -> OrganizationReadResponse:
    """Retrieve an organization accessible to the authenticated user."""

    try:
        return get_organization_for_member(
            db,
            organization_id=organization_id,
            user_id=session.user_id,
        )
    except OrganizationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        ) from None


@router.patch(
    "/{organization_id}",
    response_model=OrganizationReadResponse,
    status_code=status.HTTP_200_OK,
)
def update_organization_endpoint(
    organization_id: UUID,
    request: OrganizationUpdateRequest,
    session: Annotated[AuthSession, Depends(get_current_session)],
    db: Annotated[DatabaseSession, Depends(get_db)],
) -> OrganizationReadResponse:
    """Update organization settings for an authorized active member."""

    try:
        return update_organization_for_member(
            db,
            organization_id=organization_id,
            user_id=session.user_id,
            request=request,
        )
    except OrganizationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        ) from None
    except OrganizationUpdateForbiddenError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to update this organization.",
        ) from None
