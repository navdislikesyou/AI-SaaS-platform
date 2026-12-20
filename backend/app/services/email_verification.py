"""Email verification token lifecycle and enrollment operations."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models import EmailVerificationToken, User

VERIFICATION_PURPOSE = "email_verification"
_resend_locks: dict[str, asyncio.Lock] = {}


class InvalidVerificationTokenError(AppError):
    """Raised when a verification token is invalid, expired, or consumed."""

    status_code = 400
    error_code = "INVALID_VERIFICATION_TOKEN"


def _hash_token(token: str) -> str:
    """Hash a raw token for storage and lookup."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def create_verification_token(
    session: AsyncSession,
    user: User,
    settings: Settings,
    *,
    now: datetime | None = None,
    purpose: str = VERIFICATION_PURPOSE,
) -> str:
    """Invalidate prior tokens and create a replacement token."""
    issued_at = now or datetime.now(UTC)
    await session.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id)
        .where(EmailVerificationToken.purpose == purpose)
        .where(EmailVerificationToken.consumed_at.is_(None))
        .values(consumed_at=issued_at)
    )
    raw_token = secrets.token_urlsafe(48)
    session.add(
        EmailVerificationToken(
            user_id=user.id,
            email=user.email,
            token_hash=_hash_token(raw_token),
            purpose=purpose,
            expires_at=issued_at
            + timedelta(seconds=settings.email_verification_token_expire_seconds),
            created_at=issued_at,
        )
    )
    return raw_token


async def consume_verification_token(session: AsyncSession, raw_token: str) -> User:
    """Atomically consume a token and mark its owning user verified."""
    now = datetime.now(UTC)
    result = await session.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.token_hash == _hash_token(raw_token))
        .where(EmailVerificationToken.purpose == VERIFICATION_PURPOSE)
        .where(EmailVerificationToken.consumed_at.is_(None))
        .where(EmailVerificationToken.expires_at > now)
        .values(consumed_at=now)
        .returning(EmailVerificationToken.user_id, EmailVerificationToken.email)
    )
    consumed = result.first()
    if consumed is None:
        await session.rollback()
        raise InvalidVerificationTokenError("Verification token is invalid or expired.")

    user_result = await session.execute(
        update(User)
        .where(User.id == consumed[0])
        .where(User.email == consumed[1])
        .where(User.email_verification_required.is_(True))
        .where(User.email_verified_at.is_(None))
        .values(email_verified_at=now)
        .returning(User.id)
    )
    if user_result.scalar_one_or_none() is None:
        await session.rollback()
        raise InvalidVerificationTokenError("Verification token is invalid or expired.")
    await session.commit()
    user = await session.get(User, consumed[0])
    if user is None:
        raise InvalidVerificationTokenError("Verification token is invalid or expired.")
    return user


async def issue_resend_token(
    session: AsyncSession,
    email: str,
    settings: Settings,
) -> tuple[User | None, str | None]:
    """Issue one cooldown-protected replacement token without enumeration."""
    normalized_email = email.strip().lower()
    user = await session.scalar(select(User).where(User.email == normalized_email))
    if user is None or not user.email_verification_required or user.email_verified_at is not None:
        return None, None

    lock = _resend_locks.setdefault(user.id, asyncio.Lock())
    async with lock:
        locked_user = await session.scalar(select(User).where(User.id == user.id).with_for_update())
        if (
            locked_user is None
            or not locked_user.email_verification_required
            or locked_user.email_verified_at is not None
        ):
            await session.rollback()
            return None, None
        user = locked_user
        now = datetime.now(UTC)
        latest = await session.scalar(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.user_id == user.id)
            .where(EmailVerificationToken.purpose == VERIFICATION_PURPOSE)
            .order_by(EmailVerificationToken.created_at.desc())
        )
        latest_created_at = latest.created_at.replace(tzinfo=UTC) if latest else None
        if (
            latest_created_at is not None
            and (now - latest_created_at).total_seconds()
            < settings.email_verification_resend_cooldown_seconds
        ):
            return None, None
        raw_token = await create_verification_token(session, user, settings, now=now)
        await session.commit()
        return user, raw_token
