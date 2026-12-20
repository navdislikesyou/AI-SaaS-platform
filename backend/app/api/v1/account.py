"""Authenticated personal account APIs."""

from __future__ import annotations

import contextlib
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_from_token
from app.core.config import Settings, get_settings
from app.core.database import get_async_session
from app.models import EmailChangeRequest, Organization, User
from app.schemas import (
    AccountProfileUpdate,
    APIResponse,
    CurrentEmailVerificationRequest,
    EmailChangeStatus,
    EmailChangeTokenRequest,
    UserPublic,
)
from app.schemas import (
    EmailChangeRequest as EmailChangePayload,
)
from app.schemas.password_reset import ChangePasswordRequest, PasswordResetResult
from app.services.account_email import (
    confirm_current_email,
    confirm_email_change,
    create_current_email_verification,
    create_email_change,
    resend_email_change,
)
from app.services.account_password import change_account_password
from app.services.transactional_email import (
    send_current_email_verification_email,
    send_email_change_email,
    send_password_changed_email,
)

router = APIRouter(prefix="/account", tags=["account"])
logger = logging.getLogger(__name__)


async def _notify_changed(settings: Settings, recipient: str, name: str) -> None:
    try:
        await send_password_changed_email(
            settings=settings, recipient=recipient, name=name, event_id=str(uuid.uuid4())
        )
    except Exception as exc:
        logger.warning("account_password_notification_failed type=%s", type(exc).__name__)


@router.post("/password", response_model=APIResponse[PasswordResetResult])
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[PasswordResetResult]:
    """Change the signed-in user's password and require a fresh login."""
    recipient = await change_account_password(
        session, user, payload.current_password, payload.new_password, settings
    )
    if recipient is not None:
        background_tasks.add_task(_notify_changed, settings, *recipient)
    response.delete_cookie("refresh_token", path="/api/v1/auth")
    response.headers["Cache-Control"] = "no-store"
    return APIResponse(data=PasswordResetResult(), message="Password updated. Please sign in.")


async def _profile(user: User, session: AsyncSession) -> UserPublic:
    organization_name = (
        await session.scalar(
            select(Organization.name).where(Organization.id == user.organization_id)
        )
        if user.organization_id
        else None
    )
    return UserPublic(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        organization_id=user.organization_id,
        organization_name=organization_name,
        is_active=user.is_active,
        token_version=user.token_version,
        email_verification_required=user.email_verification_required,
        email_verified_at=user.email_verified_at,
    )


@router.get("/me", response_model=APIResponse[UserPublic])
async def account_me(
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[UserPublic]:
    """Return the authenticated user's account profile."""
    return APIResponse(data=await _profile(user, session))


@router.patch("/profile", response_model=APIResponse[UserPublic])
async def update_profile(
    payload: AccountProfileUpdate,
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[UserPublic]:
    """Update only the authenticated user's display name."""
    user.full_name = payload.full_name.strip()
    await session.commit()
    return APIResponse(data=await _profile(user, session))


@router.post(
    "/email-change",
    response_model=APIResponse[EmailChangeStatus],
    status_code=status.HTTP_201_CREATED,
)
async def start_email_change(
    payload: EmailChangePayload,
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[EmailChangeStatus]:
    """Start a password-confirmed email-change request."""
    if not settings.email_change_enabled:
        from app.core.exceptions import AppError

        raise AppError(
            "Email changes are not available.", status_code=404, error_code="EMAIL_CHANGE_DISABLED"
        )
    request, new_token, old_token = await create_email_change(
        session, user, payload.new_email, payload.current_password, settings
    )
    organization_name = (
        await session.scalar(
            select(Organization.name).where(Organization.id == user.organization_id)
        )
        or "AXON"
    )
    with contextlib.suppress(Exception):
        await send_email_change_email(
            settings=settings,
            recipient=request.requested_email,
            administrator_name=user.full_name,
            organization_name=organization_name,
            verification_token=new_token,
            expires_in_seconds=settings.email_verification_token_expire_seconds,
        )
        if old_token:
            await send_email_change_email(
                settings=settings,
                recipient=request.current_email,
                administrator_name=user.full_name,
                organization_name=organization_name,
                verification_token=old_token,
                expires_in_seconds=settings.email_verification_token_expire_seconds,
            )
    # Delivery is intentionally best effort; the pending request remains recoverable by resend.
    return APIResponse(
        data=EmailChangeStatus(
            pending=True, requested_email=request.requested_email, expires_at=request.expires_at
        ),
        message="Verification instructions will be sent.",
    )


@router.get("/email-change", response_model=APIResponse[EmailChangeStatus])
async def email_change_status(
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[EmailChangeStatus]:
    """Return safe metadata for the current user's pending request."""
    request = await session.scalar(
        select(EmailChangeRequest)
        .where(EmailChangeRequest.user_id == user.id, EmailChangeRequest.status == "pending")
        .order_by(EmailChangeRequest.created_at.desc())
    )
    return APIResponse(
        data=EmailChangeStatus(
            pending=request is not None,
            requested_email=request.requested_email if request else None,
            expires_at=request.expires_at if request else None,
        )
    )


@router.post("/email-change/cancel", response_model=APIResponse[EmailChangeStatus])
async def cancel_email_change(
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[EmailChangeStatus]:
    """Cancel the current user's pending email change."""
    await session.execute(
        update(EmailChangeRequest)
        .where(EmailChangeRequest.user_id == user.id, EmailChangeRequest.status == "pending")
        .values(status="cancelled")
    )
    await session.commit()
    from app.services.account_email import _audit

    _audit("email_change_cancelled", user)
    return APIResponse(data=EmailChangeStatus(pending=False), message="Email change cancelled.")


@router.post("/email-change/resend", response_model=APIResponse[EmailChangeStatus])
async def resend_change(
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[EmailChangeStatus]:
    """Resend pending email-change instructions without exposing state."""
    request, new_token, old_token = await resend_email_change(session, user, settings)
    if request and new_token:
        organization_name = (
            await session.scalar(
                select(Organization.name).where(Organization.id == user.organization_id)
            )
            or "AXON"
        )
        try:
            await send_email_change_email(
                settings=settings,
                recipient=request.requested_email,
                administrator_name=user.full_name,
                organization_name=organization_name,
                verification_token=new_token,
                expires_in_seconds=settings.email_verification_token_expire_seconds,
            )
            if old_token:
                await send_email_change_email(
                    settings=settings,
                    recipient=request.current_email,
                    administrator_name=user.full_name,
                    organization_name=organization_name,
                    verification_token=old_token,
                    expires_in_seconds=settings.email_verification_token_expire_seconds,
                )
        except Exception:
            pass
    return APIResponse(
        data=EmailChangeStatus(
            pending=request is not None,
            requested_email=request.requested_email if request else None,
            expires_at=request.expires_at if request else None,
        ),
        message="If a pending request is eligible, instructions will be sent.",
    )


@router.post("/email-change/confirm", response_model=APIResponse[dict[str, bool]])
async def confirm_change(
    payload: EmailChangeTokenRequest, session: AsyncSession = Depends(get_async_session)
) -> APIResponse[dict[str, bool]]:
    """Confirm one email-change token without issuing a session."""
    user = await confirm_email_change(session, payload.token, payload.current_password)
    pending = await session.scalar(
        select(EmailChangeRequest).where(
            EmailChangeRequest.user_id == user.id,
            EmailChangeRequest.status == "pending",
        )
    )
    return APIResponse(
        data={"confirmed": pending is None},
        message="Email change completed."
        if pending is None
        else "Confirmation accepted; another step is required.",
    )


@router.post("/email/verify-current", response_model=APIResponse[EmailChangeStatus])
async def verify_current_email_request(
    payload: CurrentEmailVerificationRequest,
    user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[EmailChangeStatus]:
    """Request verification of the authenticated user's current email."""
    token = await create_current_email_verification(
        session, user, payload.current_password, settings
    )
    await session.commit()
    organization_name = (
        await session.scalar(
            select(Organization.name).where(Organization.id == user.organization_id)
        )
        or "AXON"
    )
    with contextlib.suppress(Exception):
        await send_current_email_verification_email(
            settings=settings,
            recipient=user.email,
            administrator_name=user.full_name,
            organization_name=organization_name,
            verification_token=token,
            expires_in_seconds=settings.email_verification_token_expire_seconds,
        )
    return APIResponse(
        data=EmailChangeStatus(pending=True),
        message="If verification is available, instructions will be sent.",
    )


@router.post("/email/verify-current/confirm", response_model=APIResponse[dict[str, bool]])
async def confirm_current_email_route(
    payload: EmailChangeTokenRequest,
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[dict[str, bool]]:
    """Confirm a current-email verification token."""
    await confirm_current_email(session, payload.token)
    return APIResponse(data={"verified": True}, message="Email address verified.")
