"""Secure email-change service regression tests."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.exceptions import InvalidCredentialsError
from app.models import Organization, User, UserRole, hash_password
from app.services.account_email import (
    InvalidEmailChangeTokenError,
    confirm_email_change,
    create_email_change,
)


async def _user(
    session_factory,
    verified: bool = False,
    email: str = "old@example.test",
    slug: str = "tenant-email-change",
) -> User:
    async with session_factory() as session:
        organization = Organization(name="Tenant", slug=slug)
        session.add(organization)
        await session.flush()
        user = User(
            email=email,
            full_name="Account User",
            role=UserRole.ADMIN,
            organization_id=organization.id,
            hashed_password=hash_password("Password123!"),
        )
        if verified:
            from datetime import UTC, datetime

            user.email_verified_at = datetime.now(UTC)
        session.add(user)
        await session.commit()
        return user


@pytest.mark.asyncio
async def test_legacy_email_change_requires_password_and_preserves_old_email(
    session_factory, auth_settings
):
    user = await _user(session_factory)
    async with session_factory() as session:
        with pytest.raises(InvalidCredentialsError):
            await create_email_change(session, user, "new@example.test", "wrong", auth_settings)
        request, new_token, old_token = await create_email_change(
            session, user, "new@example.test", "Password123!", auth_settings
        )
        assert request.current_email == "old@example.test"
        assert old_token is None
        assert new_token
        assert request.status == "pending"


@pytest.mark.asyncio
async def test_legacy_confirmation_requires_reauthentication(session_factory, auth_settings):
    user = await _user(session_factory)
    async with session_factory() as session:
        request, token, _ = await create_email_change(
            session, user, "new@example.test", "Password123!", auth_settings
        )
        with pytest.raises(InvalidCredentialsError):
            await confirm_email_change(session, token)
        with pytest.raises(InvalidCredentialsError):
            await confirm_email_change(session, token, "wrong")
        updated = await confirm_email_change(session, token, "Password123!")
        assert updated.email == "new@example.test"
        assert updated.email_verified_at is not None


@pytest.mark.asyncio
async def test_verified_account_requires_both_confirmations(session_factory, auth_settings):
    user = await _user(session_factory, verified=True)
    async with session_factory() as session:
        request, new_token, old_token = await create_email_change(
            session, user, "verified-new@example.test", "Password123!", auth_settings
        )
        await confirm_email_change(session, new_token)
        session.expire_all()
        unchanged = await session.get(User, user.id)
        assert unchanged.email == "old@example.test"
        assert old_token is not None
        changed = await confirm_email_change(session, old_token)
        assert changed.email == "verified-new@example.test"
        assert changed.token_version == user.token_version + 1


@pytest.mark.asyncio
async def test_wrong_token_is_rejected(session_factory, auth_settings):
    user = await _user(session_factory)
    async with session_factory() as session:
        await create_email_change(session, user, "new@example.test", "Password123!", auth_settings)
        with pytest.raises(InvalidEmailChangeTokenError):
            await confirm_email_change(session, "not-a-token", "Password123!")


@pytest.mark.asyncio
async def test_http_email_change_revokes_old_access_and_refresh_but_not_other_user(
    auth_client: AsyncClient, auth_settings, session_factory, monkeypatch
):
    """Completing a change revokes the changed user's sessions only."""
    auth_settings.email_change_enabled = True
    user = await _user(session_factory, verified=True)
    other = await _user(
        session_factory, verified=True, email="other@example.test", slug="tenant-email-other"
    )
    captured: list[str] = []

    async def capture(**kwargs: str) -> None:
        captured.append(kwargs["verification_token"])

    monkeypatch.setattr("app.api.v1.account.send_email_change_email", capture)
    first = await auth_client.post(
        "/api/v1/auth/login", params={"email": user.email, "password": "Password123!"}
    )
    second = await auth_client.post(
        "/api/v1/auth/login", params={"email": other.email, "password": "Password123!"}
    )
    old_access = first.json()["access_token"]
    other_access = second.json()["access_token"]
    # Keep the changed user's refresh cookie isolated from the other login.
    old_refresh = first.cookies.get("refresh_token")
    auth_client.cookies.clear()
    auth_client.cookies.set("refresh_token", old_refresh, domain="testserver", path="/api/v1/auth")
    auth_client.headers["Authorization"] = f"Bearer {old_access}"
    started = await auth_client.post(
        "/api/v1/account/email-change",
        json={"new_email": "new@example.test", "current_password": "Password123!"},
    )
    assert started.status_code == 201
    assert len(captured) == 2
    confirmed = await auth_client.post(
        "/api/v1/account/email-change/confirm", json={"token": captured[0]}
    )
    assert confirmed.status_code == 200
    completed = await auth_client.post(
        "/api/v1/account/email-change/confirm", json={"token": captured[1]}
    )
    assert completed.status_code == 200
    assert (
        await auth_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"})
    ).status_code == 401
    assert (
        await auth_client.post("/api/v1/auth/refresh", headers={"Origin": "http://testserver"})
    ).status_code == 401
    assert (
        await auth_client.post(
            "/api/v1/auth/login", params={"email": user.email, "password": "Password123!"}
        )
    ).status_code == 401
    assert (
        await auth_client.post(
            "/api/v1/auth/login", params={"email": "new@example.test", "password": "Password123!"}
        )
    ).status_code == 200
    assert (
        await auth_client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {other_access}"}
        )
    ).status_code == 200


def test_account_audit_log_contains_no_credentials(caplog):
    """Security audit records contain identifiers only, never secrets or URLs."""
    import logging

    from app.services.account_email import _audit

    caplog.set_level("INFO", logger="app.services.account_email")
    # Alembic's fileConfig may replace root handlers in an earlier migration
    # test. Attach the capture handler directly so this assertion is order-safe.
    logger = logging.getLogger("app.services.account_email")
    was_disabled = logger.disabled
    logger.disabled = False
    logger.addHandler(caplog.handler)
    try:
        _audit("email_change_completed", None, "request-123")
    finally:
        logger.removeHandler(caplog.handler)
        logger.disabled = was_disabled
    rendered = caplog.text
    assert "request-123" in rendered
    for secret in ("Password123!", "raw-token", "https://example.test/verify", "Bearer secret"):
        assert secret not in rendered
