from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session as DatabaseSession

from app.core.authentication import get_current_session
from app.core.database import get_db
from app.models.session import Session as AuthSession
from app.schemas.organization import (
    OrganizationCreateRequest,
    OrganizationCreateResponse,
)
from app.services.organization import create_organization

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
