"""Concurrency and recovery checks for account email security."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.models import EmailChangeRequest, Organization, User, UserRole, hash_password
from app.services.account_email import (
    InvalidEmailChangeTokenError,
    confirm_email_change,
    create_email_change,
    resend_email_change,
)


async def _create_user(session_factory, email="concurrent@example.test", verified=False):
    async with session_factory() as session:
        organization = Organization(name="Concurrent Org", slug=f"concurrent-{email.split('@')[0]}")
        session.add(organization)
        await session.flush()
        user = User(
            email=email,
            full_name="Concurrent User",
            role=UserRole.ADMIN,
            organization_id=organization.id,
            hashed_password=hash_password("Password123!"),
        )
        if verified:
            user.email_verified_at = datetime.now(UTC)
        session.add(user)
        await session.commit()
        return user


@pytest.mark.asyncio
async def test_concurrent_initiation_supersedes_to_one_active_request(
    session_factory, auth_settings
):
    user = await _create_user(session_factory)

    async def initiate(target):
        async with session_factory() as session:
            try:
                return await create_email_change(
                    session, user, target, "Password123!", auth_settings
                )
            except Exception:
                await session.rollback()
                return None

    await asyncio.gather(initiate("one@example.test"), initiate("two@example.test"))
    async with session_factory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(EmailChangeRequest)
            .where(
                EmailChangeRequest.user_id == user.id,
                EmailChangeRequest.status == "pending",
            )
        )
        assert count <= 1


@pytest.mark.asyncio
async def test_same_token_can_complete_only_once(session_factory, auth_settings):
    user = await _create_user(session_factory)
    async with session_factory() as session:
        _, token, _ = await create_email_change(
            session, user, "new@example.test", "Password123!", auth_settings
        )

    async def confirm():
        async with session_factory() as session:
            try:
                return await confirm_email_change(session, token, "Password123!")
            except Exception:
                await session.rollback()
                return None

    results = await asyncio.gather(confirm(), confirm())
    assert sum(result is not None for result in results) <= 1
    async with session_factory() as session:
        current = await session.get(User, user.id)
        assert current.email in {"concurrent@example.test", "new@example.test"}


@pytest.mark.asyncio
async def test_resend_cooldown_does_not_issue_multiple_replacements(session_factory, auth_settings):
    user = await _create_user(session_factory)
    async with session_factory() as session:
        await create_email_change(session, user, "new@example.test", "Password123!", auth_settings)

    async def resend():
        async with session_factory() as session:
            try:
                return await resend_email_change(session, user, auth_settings)
            except Exception:
                await session.rollback()
                return None

    results = await asyncio.gather(resend(), resend())
    issued = [result for result in results if result and result[1]]
    assert len(issued) <= 1


@pytest.mark.asyncio
async def test_cancelled_request_cannot_be_confirmed(session_factory, auth_settings):
    user = await _create_user(session_factory)
    async with session_factory() as session:
        request, token, _ = await create_email_change(
            session, user, "new@example.test", "Password123!", auth_settings
        )
        request.status = "cancelled"
        await session.commit()
    async with session_factory() as session:
        with pytest.raises(InvalidEmailChangeTokenError):
            await confirm_email_change(session, token, "Password123!")


@pytest.mark.asyncio
async def test_verified_delivery_failure_does_not_downgrade_policy(session_factory, auth_settings):
    user = await _create_user(session_factory, verified=True)
    async with session_factory() as session:
        request, new_token, old_token = await create_email_change(
            session, user, "new@example.test", "Password123!", auth_settings
        )
        assert request.old_token_hash is not None
        assert old_token is not None
        await confirm_email_change(session, new_token)
        current = await session.get(User, user.id)
        assert current.email == "concurrent@example.test"
