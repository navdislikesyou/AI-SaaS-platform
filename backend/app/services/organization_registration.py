"""Transaction-backed organization onboarding service."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import RegistrationConflictError
from app.models import Organization, User, UserRole, hash_password
from app.schemas.organizations import OrganizationRegistrationRequest
from app.services.email_verification import create_verification_token


async def register_organization(
    session: AsyncSession,
    request: OrganizationRegistrationRequest,
    settings: Settings | None = None,
) -> tuple[Organization, User, str | None]:
    """Create an organization and its first administrator atomically.

    Args:
        session: The request-scoped database session.
        request: Validated and normalized registration data.

    Returns:
        The newly created organization, administrator, and raw verification token.

    Raises:
        RegistrationConflictError: If the slug or email is already used.
    """
    slug_exists = await session.scalar(
        select(Organization.id).where(Organization.slug == request.organization_slug)
    )
    email_exists = await session.scalar(select(User.id).where(User.email == request.admin_email))
    if slug_exists or email_exists:
        raise RegistrationConflictError(
            "Organization slug or administrator email is already in use."
        )

    try:
        organization = Organization(name=request.organization_name, slug=request.organization_slug)
        session.add(organization)
        await session.flush()

        administrator = User(
            email=request.admin_email,
            full_name=request.admin_full_name,
            hashed_password=hash_password(request.password),
            role=UserRole.ADMIN,
            organization_id=organization.id,
            is_active=True,
            email_verification_required=bool(settings and settings.email_verification_enabled),
        )
        session.add(administrator)
        await session.flush()
        raw_token = None
        if administrator.email_verification_required and settings is not None:
            raw_token = await create_verification_token(session, administrator, settings)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise RegistrationConflictError(
            "Organization slug or administrator email is already in use."
        ) from exc
    except Exception:
        await session.rollback()
        raise

    await session.refresh(organization)
    await session.refresh(administrator)
    return organization, administrator, raw_token
