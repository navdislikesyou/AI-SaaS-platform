"""Organization onboarding API."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_settings_dep
from app.core.config import Settings
from app.core.database import get_async_session
from app.core.exceptions import OrganizationRegistrationDisabledError
from app.schemas import (
    APIResponse,
    OrganizationRegistrationAdministrator,
    OrganizationRegistrationOrganization,
    OrganizationRegistrationRequest,
    OrganizationRegistrationResponse,
)
from app.services.organization_registration import register_organization
from app.services.transactional_email import send_verification_email

router = APIRouter(prefix="/organizations", tags=["organizations"])
logger = logging.getLogger(__name__)


@router.post(
    "/register",
    response_model=APIResponse[OrganizationRegistrationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Register an organization and its initial administrator",
)
async def register(
    request: OrganizationRegistrationRequest,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings_dep),
) -> APIResponse[OrganizationRegistrationResponse]:
    """Create a new isolated organization and its first admin."""
    if not settings.organization_registration_enabled:
        raise OrganizationRegistrationDisabledError()

    organization, administrator, verification_token = await register_organization(
        session, request, settings
    )
    verification_required = verification_token is not None
    dispatch: Literal["not_required", "accepted", "failed"] = "not_required"
    if verification_token is not None:
        try:
            await send_verification_email(
                settings=settings,
                recipient=administrator.email,
                administrator_name=administrator.full_name,
                organization_name=organization.name,
                verification_token=verification_token,
                expires_in_seconds=settings.email_verification_token_expire_seconds,
            )
            dispatch = "accepted"
        except Exception as exc:
            # The account remains pending and can recover through resend. Do
            # not expose provider details or the raw token to the client.
            logger.warning(
                "organization_registration_verification_delivery_failed organization_id=%s type=%s",
                organization.id,
                type(exc).__name__,
            )
            dispatch = "failed"
    return APIResponse(
        data=OrganizationRegistrationResponse(
            organization=OrganizationRegistrationOrganization(
                id=organization.id,
                name=organization.name,
                slug=organization.slug,
                is_active=organization.is_active,
            ),
            administrator=OrganizationRegistrationAdministrator(
                id=administrator.id,
                email=administrator.email,
                full_name=administrator.full_name,
                role=administrator.role,
                organization_id=administrator.organization_id or "",
                is_active=administrator.is_active,
            ),
            verification_required=verification_required,
            verification_email_status=dispatch,
            verification_resend_cooldown_seconds=(
                settings.email_verification_resend_cooldown_seconds if verification_required else 0
            ),
        ),
        message="Organization registered successfully.",
    )
