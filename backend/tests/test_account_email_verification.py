"""Current-email verification regression tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import EmailVerificationToken, User, UserRole, hash_password
from app.services.account_email import (
    CURRENT_EMAIL_PURPOSE,
    InvalidEmailChangeTokenError,
    confirm_current_email,
    create_current_email_verification,
)
from app.services.email_verification import (
    InvalidVerificationTokenError,
    consume_verification_token,
    create_verification_token,
)


async def _legacy(session_factory) -> User:
    async with session_factory() as session:
        user = User(
            email="legacy@example.test",
            full_name="Legacy User",
            role=UserRole.ADMIN,
            hashed_password=hash_password("Password123!"),
        )
        session.add(user)
        await session.commit()
        return user


@pytest.mark.asyncio
async def test_current_email_token_is_hashed_and_purpose_isolated(session_factory, auth_settings):
    user = await _legacy(session_factory)
    async with session_factory() as session:
        raw = await create_current_email_verification(session, user, "Password123!", auth_settings)
        await session.commit()
        token = await session.scalar(select(EmailVerificationToken))
        assert raw not in token.token_hash
        assert token.purpose == CURRENT_EMAIL_PURPOSE


@pytest.mark.asyncio
async def test_registration_and_current_email_tokens_cannot_cross_confirm(
    session_factory, auth_settings
):
    """Each public confirmation endpoint accepts only its own token purpose."""
    user = await _legacy(session_factory)
    async with session_factory() as session:
        current_token = await create_current_email_verification(
            session, user, "Password123!", auth_settings
        )
        registration_token = await create_verification_token(session, user, auth_settings)
        await session.commit()
    async with session_factory() as session:
        with pytest.raises(InvalidVerificationTokenError):
            await consume_verification_token(session, current_token)
        with pytest.raises(InvalidEmailChangeTokenError):
            await confirm_current_email(session, registration_token)


@pytest.mark.asyncio
async def test_current_email_confirmation_sets_timestamp_and_is_single_use(
    session_factory, auth_settings
):
    user = await _legacy(session_factory)
    async with session_factory() as session:
        raw = await create_current_email_verification(session, user, "Password123!", auth_settings)
        await session.commit()
    async with session_factory() as session:
        verified = await confirm_current_email(session, raw)
        assert verified.email_verified_at is not None
    async with session_factory() as session:
        with pytest.raises(InvalidEmailChangeTokenError):
            await confirm_current_email(session, raw)


@pytest.mark.asyncio
async def test_expired_current_email_token_is_rejected(session_factory, auth_settings):
    user = await _legacy(session_factory)
    async with session_factory() as session:
        raw = await create_current_email_verification(session, user, "Password123!", auth_settings)
        await session.execute(
            update(EmailVerificationToken).values(
                expires_at=datetime.now(UTC) - timedelta(seconds=1)
            )
        )
        await session.commit()
    async with session_factory() as session:
        with pytest.raises(InvalidEmailChangeTokenError):
            await confirm_current_email(session, raw)
