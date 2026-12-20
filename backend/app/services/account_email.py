"""Secure account profile and email-change workflows."""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, InvalidCredentialsError
from app.models import EmailChangeRequest, EmailVerificationToken, Organization, RefreshToken, User
from app.services.email_verification import create_verification_token

EMAIL_CHANGE_PURPOSE = "email_change"
CURRENT_EMAIL_PURPOSE = "current_email_verification"
logger = logging.getLogger(__name__)


def _audit(event: str, user: User | None = None, request_id: str | None = None) -> None:
    """Record a safe account-security event without credentials or email values."""
    logger.info(
        "account_security_event event=%s user_id=%s organization_id=%s request_id=%s",
        event,
        user.id if user else None,
        user.organization_id if user else None,
        request_id,
    )


class InvalidEmailChangeTokenError(AppError):
    """Reject an invalid, expired, superseded, or consumed account token."""

    status_code = 400
    error_code = "INVALID_EMAIL_CHANGE_TOKEN"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_email(value: str) -> str:
    return value.strip().lower()


async def create_current_email_verification(
    session: AsyncSession, user: User, password: str, settings: Settings
) -> str:
    """Issue a purpose-isolated token for verifying the current email."""
    if not user.verify_password(password):
        raise InvalidCredentialsError()
    if user.email_verified_at is not None:
        raise AppError(
            "Email address is already verified.",
            status_code=409,
            error_code="EMAIL_ALREADY_VERIFIED",
        )
    return await create_verification_token(session, user, settings, purpose=CURRENT_EMAIL_PURPOSE)


async def confirm_current_email(session: AsyncSession, raw_token: str) -> User:
    """Consume a current-email token without accepting registration tokens."""
    now = datetime.now(UTC)
    result = await session.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.token_hash == _hash(raw_token),
            EmailVerificationToken.purpose == CURRENT_EMAIL_PURPOSE,
            EmailVerificationToken.consumed_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(EmailVerificationToken.user_id, EmailVerificationToken.email)
    )
    row = result.first()
    if row is None:
        await session.rollback()
        raise InvalidEmailChangeTokenError("Verification token is invalid or expired.")
    user = await session.get(User, row[0])
    if user is None or user.email != row[1] or user.email_verified_at is not None:
        await session.rollback()
        raise InvalidEmailChangeTokenError("Verification token is invalid or expired.")
    user.email_verified_at = now
    await session.commit()
    _audit("current_email_verified", user)
    return user


async def create_email_change(
    session: AsyncSession, user: User, new_email: str, password: str, settings: Settings
) -> tuple[EmailChangeRequest, str, str | None]:
    """Create a pending email change after current-password validation."""
    if not user.verify_password(password):
        raise InvalidCredentialsError()
    target = _normalize_email(new_email)
    if target == user.email:
        raise AppError(
            "The new email address must differ from the current address.",
            status_code=400,
            error_code="EMAIL_UNCHANGED",
        )
    existing = await session.scalar(select(User).where(User.email == target, User.id != user.id))
    if existing:
        raise AppError(
            "That email address is already in use.", status_code=409, error_code="EMAIL_IN_USE"
        )
    now = datetime.now(UTC)
    await session.execute(
        update(EmailChangeRequest)
        .where(
            EmailChangeRequest.user_id == user.id,
            EmailChangeRequest.status == "pending",
        )
        .values(status="cancelled", cancelled_at=now)
    )
    new_raw = secrets.token_urlsafe(48)
    old_raw = secrets.token_urlsafe(48) if user.email_verified_at is not None else None
    request = EmailChangeRequest(
        user_id=user.id,
        organization_id=user.organization_id,
        current_email=user.email,
        requested_email=target,
        new_token_hash=_hash(new_raw),
        old_token_hash=_hash(old_raw) if old_raw else None,
        token_version=user.token_version,
        password_confirmed_at=now,
        expires_at=now + timedelta(seconds=settings.email_verification_token_expire_seconds),
        last_resend_at=now,
    )
    session.add(request)
    await session.commit()
    _audit("email_change_initiated", user, request.id)
    return request, new_raw, old_raw


async def resend_email_change(
    session: AsyncSession, user: User, settings: Settings
) -> tuple[EmailChangeRequest | None, str | None, str | None]:
    """Replace pending confirmation tokens after the configured cooldown."""
    now = datetime.now(UTC)
    request = await session.scalar(
        select(EmailChangeRequest)
        .where(
            EmailChangeRequest.user_id == user.id,
            EmailChangeRequest.status == "pending",
        )
        .order_by(EmailChangeRequest.created_at.desc())
        .with_for_update()
    )
    if request is None:
        return None, None, None
    if (
        request.last_resend_at
        and (now - request.last_resend_at.replace(tzinfo=UTC)).total_seconds()
        < settings.email_change_resend_cooldown_seconds
    ):
        return request, None, None
    new_raw = secrets.token_urlsafe(48)
    old_raw = secrets.token_urlsafe(48) if request.old_token_hash else None
    request.new_token_hash = _hash(new_raw)
    request.old_token_hash = _hash(old_raw) if old_raw else None
    request.last_resend_at = now
    await session.commit()
    _audit("email_change_resent", user, request.id)
    return request, new_raw, old_raw


async def confirm_email_change(
    session: AsyncSession, raw_token: str, current_password: str | None = None
) -> User:
    """Consume one confirmation token and complete only fully authorized requests."""
    now = datetime.now(UTC)
    token_hash = _hash(raw_token)
    new_claim = await session.execute(
        update(EmailChangeRequest)
        .where(
            EmailChangeRequest.new_token_hash == token_hash,
            EmailChangeRequest.status == "pending",
            EmailChangeRequest.expires_at > now,
            EmailChangeRequest.new_confirmed_at.is_(None),
        )
        .values(new_confirmed_at=now)
        .returning(EmailChangeRequest.id)
    )
    new_row = new_claim.first()
    old_claim = None
    if new_row is None:
        old_claim = await session.execute(
            update(EmailChangeRequest)
            .where(
                EmailChangeRequest.old_token_hash == token_hash,
                EmailChangeRequest.status == "pending",
                EmailChangeRequest.expires_at > now,
                EmailChangeRequest.old_confirmed_at.is_(None),
            )
            .values(old_confirmed_at=now)
            .returning(EmailChangeRequest.id)
        )
    claimed = new_row
    if claimed is None and old_claim is not None:
        claimed = old_claim.first()
    if claimed is None:
        await session.rollback()
        raise InvalidEmailChangeTokenError("Email-change token is invalid or expired.")
    request = await session.get(EmailChangeRequest, claimed[0])
    if request is None:
        await session.rollback()
        raise InvalidEmailChangeTokenError("Email-change token is invalid or expired.")
    user = await session.get(User, request.user_id, with_for_update=True)
    if (
        user is None
        or not user.is_active
        or user.email != request.current_email
        or user.token_version != request.token_version
    ):
        await session.rollback()
        raise InvalidEmailChangeTokenError("Email-change token is invalid or expired.")
    if user.organization_id:
        active = await session.scalar(
            select(Organization.is_active).where(Organization.id == user.organization_id)
        )
        if active is not True:
            await session.rollback()
            raise InvalidEmailChangeTokenError("Email-change token is invalid or expired.")
    if request.old_token_hash is None and (
        current_password is None or not user.verify_password(current_password)
    ):
        await session.rollback()
        raise InvalidCredentialsError()
    if request.new_confirmed_at is None or (
        request.old_token_hash and request.old_confirmed_at is None
    ):
        await session.commit()
        _audit("email_change_confirmation_partial", user, request.id)
        return user
    if await session.scalar(
        select(User).where(User.email == request.requested_email, User.id != user.id)
    ):
        await session.rollback()
        raise AppError(
            "That email address is already in use.", status_code=409, error_code="EMAIL_IN_USE"
        )
    user.email = request.requested_email
    user.email_verified_at = now
    user.token_version += 1
    request.status = "completed"
    request.consumed_at = now
    await session.execute(
        update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked_at=now)
    )
    await session.commit()
    _audit("email_change_completed", user, request.id)
    return user
