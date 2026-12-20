"""Database-backed, single-use password recovery for verified accounts."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models import (
    EmailChangeRequest,
    EmailVerificationToken,
    Organization,
    PasswordResetRateLimit,
    PasswordResetToken,
    RefreshToken,
    User,
    hash_password,
)

PURPOSE = "password_reset"


class InvalidPasswordResetTokenError(AppError):
    """Reject an unusable reset token without exposing account state."""

    status_code = 400
    error_code = "INVALID_PASSWORD_RESET_TOKEN"


def _invalid() -> InvalidPasswordResetTokenError:
    return InvalidPasswordResetTokenError("Reset link is invalid or expired.")


async def allow_password_attempt(
    session: AsyncSession, settings: Settings, category: str, value: str, limit: int, now: datetime
) -> bool:
    """Atomically increment one shared fixed-window bucket."""
    window = settings.password_reset_rate_window_seconds
    bucket = int(now.timestamp()) // window
    key = hmac.new(
        settings.jwt_secret_key.encode(),
        f"reset:{category}:{value}:{bucket}".encode(),
        hashlib.sha256,
    ).hexdigest()
    dialect = session.get_bind().dialect.name
    statement: Any
    if dialect == "sqlite":
        statement = sqlite_insert(PasswordResetRateLimit)
    elif dialect == "postgresql":
        statement = pg_insert(PasswordResetRateLimit)
    else:
        raise RuntimeError("Password recovery rate limiting requires SQLite or PostgreSQL")
    attempts = await session.scalar(
        statement.values(
            bucket_key=key,
            attempts=1,
            expires_at=datetime.fromtimestamp((bucket + 1) * window, UTC),
        )
        .on_conflict_do_update(
            index_elements=[PasswordResetRateLimit.bucket_key],
            set_={"attempts": PasswordResetRateLimit.attempts + 1},
        )
        .returning(PasswordResetRateLimit.attempts)
    )
    return attempts is not None and attempts <= limit


async def request_password_reset(
    session: AsyncSession, email: str, client_address: str, settings: Settings
) -> tuple[User | None, str | None]:
    """Issue a reset token only for eligible accounts under shared rate limits."""
    if not settings.password_reset_enabled:
        return None, None
    now = datetime.now(UTC)
    account_allowed = await allow_password_attempt(
        session, settings, "account", email, settings.password_reset_account_limit, now
    )
    client_allowed = await allow_password_attempt(
        session, settings, "client", client_address, settings.password_reset_client_limit, now
    )
    user = await session.scalar(select(User).where(User.email == email))
    eligible = bool(
        user
        and user.is_active
        and user.email_verified_at is not None
        and user.email == email
        and user.role in {"admin", "manager", "employee"}
    )
    if eligible and user is not None and user.organization_id:
        eligible = (
            await session.scalar(
                select(Organization.is_active).where(Organization.id == user.organization_id)
            )
            is True
        )
    if eligible and user is not None:
        latest = await session.scalar(
            select(PasswordResetToken.created_at)
            .where(PasswordResetToken.user_id == user.id)
            .order_by(PasswordResetToken.created_at.desc())
            .limit(1)
        )
        if (
            latest is not None
            and (now - latest.replace(tzinfo=UTC)).total_seconds()
            < settings.password_reset_resend_cooldown_seconds
        ):
            eligible = False
    raw_token: str | None = None
    if eligible and account_allowed and client_allowed and user is not None:
        raw_token = secrets.token_urlsafe(48)
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                purpose=PURPOSE,
                email_snapshot=user.email,
                token_version_snapshot=user.token_version,
                created_at=now,
                expires_at=now + timedelta(seconds=settings.password_reset_token_expire_seconds),
            )
        )
    await session.commit()
    return (user if raw_token else None), raw_token


async def consume_password_reset(session: AsyncSession, raw_token: str, new_password: str) -> User:
    """Atomically consume a token, replace credentials and revoke sessions."""
    now = datetime.now(UTC)
    claimed = await session.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == hashlib.sha256(raw_token.encode()).hexdigest(),
            PasswordResetToken.purpose == PURPOSE,
            PasswordResetToken.consumed_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(
            PasswordResetToken.id,
            PasswordResetToken.user_id,
            PasswordResetToken.email_snapshot,
            PasswordResetToken.token_version_snapshot,
        )
    )
    row = claimed.first()
    if row is None:
        await session.rollback()
        raise _invalid()
    token_id, user_id, email_snapshot, version_snapshot = row
    # Match email-change's lock order (request before user) so competing
    # confirmations cannot deadlock a reset transaction on PostgreSQL.
    await session.execute(
        update(EmailChangeRequest)
        .where(EmailChangeRequest.user_id == user_id, EmailChangeRequest.status == "pending")
        .values(status="cancelled", cancelled_at=now)
    )
    user = await session.get(User, user_id, with_for_update=True)
    if (
        user is None
        or not user.is_active
        or user.email_verified_at is None
        or user.email != email_snapshot
        or user.token_version != version_snapshot
    ):
        await session.rollback()
        raise _invalid()
    if user.organization_id:
        active = await session.scalar(
            select(Organization.is_active).where(Organization.id == user.organization_id)
        )
        if active is not True:
            await session.rollback()
            raise _invalid()
    new_hash = hash_password(new_password)
    changed = await session.execute(
        update(User)
        .where(
            User.id == user_id,
            User.token_version == version_snapshot,
            User.email == email_snapshot,
            User.is_active.is_(True),
            User.email_verified_at.is_not(None),
        )
        .values(hashed_password=new_hash, token_version=version_snapshot + 1)
        .returning(User.id)
    )
    if changed.first() is None:
        await session.rollback()
        raise _invalid()
    await session.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.id != token_id)
        .values(consumed_at=now)
    )
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.user_id == user_id, EmailVerificationToken.consumed_at.is_(None)
        )
        .values(consumed_at=now)
    )
    await session.commit()
    return user
