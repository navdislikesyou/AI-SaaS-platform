"""Authenticated password replacement and session revocation."""

from __future__ import annotations

from datetime import UTC, datetime

from anyio import to_thread
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import (
    EmailChangeRequest,
    Organization,
    RefreshToken,
    User,
    check_password_hash,
    hash_password,
)
from app.services.password_reset import allow_password_attempt


async def change_account_password(
    session: AsyncSession, user: User, current: str, replacement: str, settings: Settings
) -> tuple[str, str] | None:
    """Replace the authenticated user's credentials and return a verified notice recipient."""
    user_id, version, previous_hash = user.id, user.token_version, user.hashed_password
    organization_id, email = user.organization_id, user.email
    now = datetime.now(UTC)
    allowed = await allow_password_attempt(
        session,
        settings,
        "authenticated-change",
        user_id,
        settings.password_reset_account_limit,
        now,
    )
    # Persist failed guesses too; do not hold database write locks during Argon2.
    await session.commit()
    if not allowed:
        raise HTTPException(429, "Too many password-change attempts. Try again later.")
    if not await to_thread.run_sync(check_password_hash, previous_hash, current):
        raise HTTPException(400, "Current password is incorrect.")
    if current == replacement:
        raise HTTPException(400, "Choose a password different from your current password.")
    new_hash = await to_thread.run_sync(hash_password, replacement)

    # Match the email-change lock order. Reset tokens become unusable via the
    # version bump; don't acquire their row locks after locking the user.
    await session.execute(
        update(EmailChangeRequest)
        .where(EmailChangeRequest.user_id == user_id, EmailChangeRequest.status == "pending")
        .values(status="cancelled", cancelled_at=now)
    )
    statement = update(User).where(
        User.id == user_id,
        User.token_version == version,
        User.hashed_password == previous_hash,
        User.is_active.is_(True),
        User.organization_id == organization_id,
        User.email == email,
        User.email_verification_required.is_(False) | User.email_verified_at.is_not(None),
    )
    if organization_id is not None:
        statement = statement.where(
            select(Organization.id)
            .where(Organization.id == organization_id, Organization.is_active.is_(True))
            .exists()
        )
    result = await session.execute(
        statement.values(hashed_password=new_hash, token_version=version + 1)
        .returning(User.email, User.full_name, User.email_verified_at)
        .execution_options(synchronize_session=False)
    )
    changed = result.one_or_none()
    if changed is None:
        await session.rollback()
        raise HTTPException(409, "Account security changed. Sign in again before retrying.")
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()
    return (changed.email, changed.full_name) if changed.email_verified_at is not None else None
