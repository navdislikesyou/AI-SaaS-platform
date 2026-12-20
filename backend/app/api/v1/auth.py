"""Authentication endpoints for the AI SaaS Platform.

POST /api/v1/auth/login - authenticate user and issue tokens
POST /api/v1/auth/refresh - rotate refresh token (from HttpOnly cookie)
POST /api/v1/auth/logout - revoke refresh token and clear cookie
GET /api/v1/auth/me - return authenticated user profile
"""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_from_token
from app.core.config import Settings, get_settings
from app.core.database import get_async_session
from app.core.exceptions import EmailVerificationRequiredError, InvalidCredentialsError
from app.models import Organization, RefreshToken, User
from app.schemas import (
    APIResponse,
    ResendVerificationRequest,
    UserPublic,
    VerificationAccepted,
    VerificationResult,
    VerifyEmailRequest,
)
from app.schemas.password_reset import (
    ForgotPasswordRequest,
    PasswordRecoveryAccepted,
    PasswordResetResult,
    ResetPasswordRequest,
)
from app.services.email_verification import consume_verification_token, issue_resend_token
from app.services.password_reset import consume_password_reset, request_password_reset
from app.services.transactional_email import (
    send_password_changed_email,
    send_password_reset_email,
    send_verification_email,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _recovery_client_address(request: Request, settings: Settings) -> str:
    """Resolve a client IP through only explicitly trusted proxy hops."""
    peer = request.client.host if request.client else "unknown"
    if peer not in settings.password_reset_trusted_proxy_ips:
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    for candidate in reversed([part.strip() for part in forwarded.split(",") if part.strip()]):
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            return peer
        if candidate not in settings.password_reset_trusted_proxy_ips:
            return candidate
    return peer


async def _deliver_reset_safely(settings: Settings, recipient: str, name: str, token: str) -> None:
    """Hide provider failures from the public recovery contract."""
    with suppress(Exception):
        await send_password_reset_email(
            settings=settings, recipient=recipient, name=name, token=token
        )


async def _notify_password_change_safely(
    settings: Settings, recipient: str, name: str, event_id: str
) -> None:
    """Keep a committed reset successful if notification delivery fails."""
    with suppress(Exception):
        await send_password_changed_email(
            settings=settings, recipient=recipient, name=name, event_id=event_id
        )


@router.post("/forgot-password", response_model=APIResponse[PasswordRecoveryAccepted])
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[PasswordRecoveryAccepted]:
    """Return an indistinguishable response for every account state."""
    started = time.monotonic()
    client_address = _recovery_client_address(request, settings)
    user, raw_token = await request_password_reset(session, payload.email, client_address, settings)
    if user is not None and raw_token is not None:
        background_tasks.add_task(
            _deliver_reset_safely, settings, user.email, user.full_name, raw_token
        )
    # Bound ordinary lookup and rate-limit timing differences without delaying email delivery.
    import asyncio

    await asyncio.sleep(max(0.0, 0.15 - (time.monotonic() - started)))
    response.headers["Cache-Control"] = "no-store"
    return APIResponse(
        data=PasswordRecoveryAccepted(
            cooldown_seconds=settings.password_reset_resend_cooldown_seconds
        ),
        message="If this email is eligible, password reset instructions will be sent.",
    )


@router.post("/reset-password", response_model=APIResponse[PasswordResetResult])
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[PasswordResetResult]:
    """Replace credentials and revoke sessions without authenticating the caller."""
    if not settings.password_reset_enabled:
        raise HTTPException(status_code=404, detail="Password recovery is unavailable.")
    user = await consume_password_reset(session, payload.token, payload.new_password)
    background_tasks.add_task(
        _notify_password_change_safely,
        settings,
        user.email,
        user.full_name,
        str(uuid.uuid4()),
    )
    response.headers["Cache-Control"] = "no-store"
    return APIResponse(data=PasswordResetResult(), message="Password updated. Please sign in.")


#: Path the refresh cookie is scoped to. It has to cover every route that
#: reads the cookie, logout included: a cookie scoped to the refresh route
#: alone is never sent to logout, so logout would leave the token valid.
_COOKIE_PATH = "/api/v1/auth"


async def _get_refresh_token_from_cookie(request: Request) -> str | None:
    """Read refresh token from the HttpOnly cookie set during login."""
    cookies = request.cookies
    return cookies.get("refresh_token")


def _issue_access_token(
    user_id: str,
    token_version: int,
    settings: Settings,
) -> str:
    """Return a signed access token for a user.

    The token carries the token version, so a session can be revoked by
    bumping it, and an expiry, so a token that was copied out of the browser
    stops working on its own. The refresh token is the long-lived credential;
    this one is deliberately short-lived.

    Args:
        user_id: The user the token belongs to.
        token_version: The token version the user currently holds.
        settings: Application settings, for the signing key and the lifetime.

    Returns:
        The signed access token.
    """
    import jwt as pyjwt

    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=settings.jwt_access_token_expire_minutes)

    return pyjwt.encode(
        {
            "sub": str(user_id),
            "token_version": token_version,
            "iat": issued_at,
            "exp": expires_at,
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )


@router.post("/login", response_model=UserPublic, status_code=status.HTTP_200_OK)
async def login(
    email: str,
    password: str,
    response: Response,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> UserPublic:
    """Authenticate user and issue access JWT + refresh token cookie.

    - Access JWT is returned in response body (HS256, 15 min effective lifetime)
    - Refresh token is set in HttpOnly cookie (30 days, rotation on each use)
    """
    # Find user by normalized email
    result = await session.execute(select(User).where(User.email == email.lower()))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise InvalidCredentialsError()

    if user.organization_id:
        organization_result = await session.execute(
            select(Organization.is_active, Organization.name).where(
                Organization.id == user.organization_id
            )
        )
        organization = organization_result.one_or_none()
        if organization is None or organization.is_active is not True:
            raise InvalidCredentialsError()
        organization_name = organization.name
    else:
        organization_name = None

    # Verify password with Argon2
    password_hasher = PasswordHasher()
    try:
        password_hasher.verify(user.hashed_password, password)
    except Exception as exc:
        raise InvalidCredentialsError() from exc

    if user.email_verification_required and user.email_verified_at is None:
        raise EmailVerificationRequiredError()

    # Issue access JWT.
    #
    # The token carries the *new* token version. Signing in increments the
    # version to invalidate any refresh token issued earlier, so signing the
    # token with the old value would issue a token the server immediately
    # rejects as revoked.
    new_token_version = user.token_version + 1

    access_token = _issue_access_token(user.id, new_token_version, settings)

    # Issue refresh token (opaque, hashed with SHA-256, stored in DB)
    refresh_token_raw = secrets.token_urlsafe(64)
    refresh_token_hash = hashlib.sha256(refresh_token_raw.encode()).hexdigest()

    expires_at = datetime.now(UTC) + timedelta(days=30)

    new_refresh_token = RefreshToken(
        token_hash=refresh_token_hash,
        user_id=user.id,
        organization_id=user.organization_id,
        expires_at=expires_at,
        created_at=datetime.now(UTC),
    )

    session.add(new_refresh_token)
    await session.flush()

    # A reset or email change may have replaced the credential after Argon2
    # verification. Never create a fresh session for that stale password.
    version_changed = await session.execute(
        update(User)
        .where(
            User.id == user.id,
            User.token_version == new_token_version - 1,
            User.hashed_password == user.hashed_password,
            User.is_active.is_(True),
        )
        .values(token_version=new_token_version)
        .returning(User.id)
    )
    if version_changed.first() is None:
        await session.rollback()
        raise InvalidCredentialsError()
    await session.commit()

    # The cookie is only issued after the CAS and refresh-token insert commit.
    response.set_cookie(
        key="refresh_token",
        value=refresh_token_raw,
        httponly=True,
        secure=settings.environment == "production",
        samesite=settings.samesite,
        max_age=30 * 24 * 60 * 60,  # 30 days
        path=_COOKIE_PATH,
    )

    return UserPublic(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        organization_id=user.organization_id,
        organization_name=organization_name,
        is_active=user.is_active,
        token_version=new_token_version,
        access_token=access_token,
    )


@router.post("/refresh", response_model=UserPublic, status_code=status.HTTP_200_OK)
async def refresh(
    response: Response,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> UserPublic:
    """Rotate refresh token: validate current token from cookie, issue new tokens.

    - Uses an atomic conditional database update so that only one concurrent
      request can successfully consume a given refresh token.
    - The losing request receives 401 "Invalid refresh token" and must retry
      with the new token issued by the winning request.
    - Rejects revoked/expired/reused refresh tokens
    - Old refresh token is invalidated (revoked_at set in DB) atomically
    - New refresh token is set in HttpOnly cookie
    - Access JWT is returned in response body
    """
    # Read refresh token from cookie
    refresh_token_raw = await _get_refresh_token_from_cookie(request)
    # Validate origin for CSRF protection.
    origin = request.headers.get("origin")
    trusted = settings.trusted_origins or []
    origin_allowed = origin in trusted or (
        origin is not None
        and settings.environment == "development"
        and any(origin.startswith(u) for u in trusted)
    )
    if not origin_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid origin for refresh token operation",
        )

    if not refresh_token_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No refresh token provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Compute hash and atomically consume/validate the refresh token.
    # The UPDATE succeeds only if the token has not been revoked yet (revoked_at IS NULL).
    provided_hash = hashlib.sha256(refresh_token_raw.encode()).hexdigest()

    now = datetime.now(UTC)
    consumed_result = await session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == provided_hash)
        .where(RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
        .returning(RefreshToken.user_id, RefreshToken.organization_id)
    )
    # ``first()`` returns the row. ``scalar_one_or_none()`` would return only
    # the first column, so indexing it would take the first character of the
    # user id rather than the id itself.
    consumed = consumed_result.first()

    if consumed is None:
        # The token was already consumed (revoked_at was already set) by a
        # concurrent request.  Refresh the cookie with the latest state so the
        # client can re-present a valid token.
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token (already consumed)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = consumed[0]
    org_id = consumed[1]

    # Get the user
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()

    if not user or not user.is_active:
        # Invalidate the already-consumed token and fail cleanly
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == provided_hash)
            .values(revoked_at=now)
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.email_verification_required and user.email_verified_at is None:
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email address must be verified",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.organization_id:
        organization_result = await session.execute(
            select(Organization.is_active, Organization.name).where(
                Organization.id == user.organization_id
            )
        )
        organization = organization_result.one_or_none()
        if organization is None or organization.is_active is not True:
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Organization not found or inactive",
                headers={"WWW-Authenticate": "Bearer"},
            )
        organization_name = organization.name
    else:
        organization_name = None

    # Increment token version to invalidate any other old refresh tokens.
    #
    # The new value is computed before the update and reused afterwards. The
    # update synchronises the loaded user with the stored value, so reading
    # ``user.token_version`` after it would yield a version one higher than
    # the one the database holds, and the access token signed with it would
    # be refused as revoked.
    new_token_version = user.token_version + 1

    version_changed = await session.execute(
        update(User)
        .where(User.id == user.id, User.token_version == new_token_version - 1)
        .values(token_version=new_token_version)
        .returning(User.id)
    )
    if version_changed.first() is None:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session was revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Issue new refresh token
    new_refresh_token_raw = secrets.token_urlsafe(64)
    new_refresh_token_hash = hashlib.sha256(new_refresh_token_raw.encode()).hexdigest()

    new_expires_at = now + timedelta(days=30)

    new_refresh_token = RefreshToken(
        token_hash=new_refresh_token_hash,
        user_id=user.id,
        organization_id=org_id,
        expires_at=new_expires_at,
        created_at=now,
    )

    session.add(new_refresh_token)

    # Commit the rotation. The consumed token, the new token, and the bumped
    # token version are all discarded when the session closes unless they are
    # committed here, which would leave the consumed token usable and the new
    # access token immediately invalid.
    await session.commit()

    # Set new refresh token in HttpOnly cookie
    response.set_cookie(
        key="refresh_token",
        value=new_refresh_token_raw,
        httponly=True,
        secure=settings.environment == "production",
        samesite=settings.samesite,
        max_age=30 * 24 * 60 * 60,
        path=_COOKIE_PATH,
    )

    # Issue new access JWT
    access_token = _issue_access_token(user.id, new_token_version, settings)

    return UserPublic(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        organization_id=org_id,
        organization_name=organization_name,
        is_active=user.is_active,
        token_version=new_token_version,
        access_token=access_token,
    )


@router.post(
    "/verify-email",
    response_model=APIResponse[VerificationResult],
    status_code=status.HTTP_200_OK,
)
async def verify_email(
    request: VerifyEmailRequest,
    session: AsyncSession = Depends(get_async_session),
) -> APIResponse[VerificationResult]:
    """Verify an email address using one opaque single-use token."""
    await consume_verification_token(session, request.token)
    return APIResponse(data=VerificationResult(), message="Email address verified successfully.")


@router.post(
    "/resend-verification",
    response_model=APIResponse[VerificationAccepted],
    status_code=status.HTTP_200_OK,
)
async def resend_verification(
    request: ResendVerificationRequest,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> APIResponse[VerificationAccepted]:
    """Request a replacement verification email without account enumeration."""
    user, raw_token = await issue_resend_token(session, request.email, settings)
    if user is not None and raw_token is not None:
        try:
            organization_name = await session.scalar(
                select(Organization.name).where(Organization.id == user.organization_id)
            )
            await send_verification_email(
                settings=settings,
                recipient=user.email,
                administrator_name=user.full_name,
                organization_name=organization_name or "AXON",
                verification_token=raw_token,
                expires_in_seconds=settings.email_verification_token_expire_seconds,
            )
        except Exception:
            # A pending account remains recoverable through a later resend.
            pass
    return APIResponse(
        data=VerificationAccepted(
            cooldown_seconds=settings.email_verification_resend_cooldown_seconds
        ),
        message="If verification is required, instructions will be sent.",
    )


@router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    response: Response,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Revoke current refresh token and clear the cookie."""
    # Read refresh token from cookie
    refresh_token_raw = await _get_refresh_token_from_cookie(request)
    # Validate origin for CSRF protection.
    origin = request.headers.get("origin")
    trusted = settings.trusted_origins or []
    origin_allowed = origin in trusted or (
        origin is not None
        and settings.environment == "development"
        and any(origin.startswith(u) for u in trusted)
    )
    if not origin_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid origin for refresh token operation",
        )

    if refresh_token_raw:
        provided_hash = hashlib.sha256(refresh_token_raw.encode()).hexdigest()

        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == provided_hash)
            .values(revoked_at=datetime.now(UTC))
        )
        await session.commit()

    # Clear the refresh token cookie
    response.delete_cookie(
        key="refresh_token",
        path=_COOKIE_PATH,
    )

    return {"detail": "Successfully logged out"}


@router.get("/me", response_model=UserPublic, status_code=status.HTTP_200_OK)
async def me(
    current_user: User = Depends(get_current_user_from_token),
    session: AsyncSession = Depends(get_async_session),
) -> UserPublic:
    """Return the authenticated user profile.

    - Requires valid access JWT in Authorization header
    - Returns 401 with WWW-Authenticate: Bearer if no valid token
    """
    organization_name = None
    if current_user.organization_id:
        organization_name = await session.scalar(
            select(Organization.name).where(Organization.id == current_user.organization_id)
        )

    return UserPublic(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        organization_id=current_user.organization_id,
        organization_name=organization_name,
        is_active=current_user.is_active,
        token_version=current_user.token_version,
    )
