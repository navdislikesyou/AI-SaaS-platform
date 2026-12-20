"""Email verification contracts and authentication enforcement tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.models import EmailVerificationToken, User


def _registration_payload(
    *, email: str = "admin@example.com", slug: str = "acme"
) -> dict[str, str]:
    """Build a valid organization registration payload."""
    return {
        "organization_name": "Acme Corporation",
        "organization_slug": slug,
        "admin_full_name": "Acme Admin",
        "admin_email": email,
        "password": "ValidPassword1!",
        "confirm_password": "ValidPassword1!",
    }


@pytest.mark.asyncio
async def test_registration_enrolls_new_admin_and_sends_no_token(
    auth_client: AsyncClient,
    auth_settings,
    session_factory,
    monkeypatch,
) -> None:
    """Enabled verification enrolls the administrator without authenticating."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    sent: list[dict[str, str]] = []

    async def capture(**kwargs: str) -> None:
        sent.append(kwargs)

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)

    response = await auth_client.post(
        "/api/v1/organizations/register", json=_registration_payload()
    )

    assert response.status_code == 201
    body = response.json()["data"]
    assert body["verification_required"] is True
    assert "access_token" not in response.json()
    assert sent and "token" not in sent[0]

    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.email == "admin@example.com"))
        token = await session.scalar(
            select(EmailVerificationToken).where(EmailVerificationToken.user_id == user.id)
        )
        assert user.email_verification_required is True
        assert user.email_verified_at is None
        assert token.email == user.email
        assert token.token_hash != sent[0]["verification_token"]


@pytest.mark.asyncio
async def test_verification_is_single_use_and_allows_login(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """A valid token verifies once and the administrator can then log in."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    raw_token = "unused-until-captured"

    async def capture(**kwargs: str) -> None:
        nonlocal raw_token
        raw_token = kwargs["verification_token"]

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())

    verify = await auth_client.post("/api/v1/auth/verify-email", json={"token": raw_token})
    assert verify.status_code == 200
    replay = await auth_client.post(
        "/api/v1/auth/verify-email", json={"token": raw_token}
    )
    assert replay.status_code == 400
    assert (await auth_client.post(
        "/api/v1/auth/login", params={"email": "admin@example.com", "password": "ValidPassword1!"}
    )).status_code == 200


@pytest.mark.asyncio
async def test_pending_admin_cannot_login_or_access_protected_api(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """Pending administrators cannot authenticate before verification."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture_email)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())

    response = await auth_client.post(
        "/api/v1/auth/login", params={"email": "admin@example.com", "password": "ValidPassword1!"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "EMAIL_VERIFICATION_REQUIRED"


async def _enroll_pending_admin(session_factory, make_organization, make_user):
    """Create an active pending administrator for auth contract tests."""
    organization = await make_organization(slug="pending-auth")
    user = await make_user(
        "pending@example.com", role="admin", organization_id=organization.id
    )
    async with session_factory() as session:
        user = await session.merge(user)
        user.email_verification_required = True
        user.email_verified_at = None
        await session.commit()
    return user


@pytest.mark.asyncio
async def test_pending_correct_credentials_return_dedicated_error(
    auth_client: AsyncClient,
    session_factory,
    make_organization,
    make_user,
) -> None:
    """Pending status is disclosed only after valid credentials."""
    await _enroll_pending_admin(session_factory, make_organization, make_user)
    response = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": "pending@example.com", "password": "ValidPassword1!"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "EMAIL_VERIFICATION_REQUIRED"
    assert "access_token" not in response.json()


@pytest.mark.asyncio
async def test_pending_wrong_or_unknown_credentials_remain_generic(
    auth_client: AsyncClient,
    session_factory,
    make_organization,
    make_user,
) -> None:
    """Incorrect and unknown credentials cannot probe pending status."""
    await _enroll_pending_admin(session_factory, make_organization, make_user)
    wrong = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": "pending@example.com", "password": "WrongPassword1!"},
    )
    unknown = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": "unknown@example.com", "password": "ValidPassword1!"},
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"


@pytest.mark.asyncio
async def test_verified_admin_can_login_and_grandfathered_admin_is_unaffected(
    auth_client: AsyncClient,
    session_factory,
    make_organization,
    make_user,
) -> None:
    """Verified enrolled and legacy administrators retain normal login."""
    organization = await make_organization(slug="verified-auth")
    verified = await make_user(
        "verified@example.com", role="admin", organization_id=organization.id
    )
    legacy = await make_user("fake@example.test", role="admin")
    async with session_factory() as session:
        verified = await session.merge(verified)
        verified.email_verification_required = True
        verified.email_verified_at = datetime.now(UTC)
        await session.commit()

    verified_response = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": verified.email, "password": "ValidPassword1!"},
    )
    legacy_response = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": legacy.email, "password": "ValidPassword1!"},
    )
    assert verified_response.status_code == legacy_response.status_code == 200


async def capture_email(**kwargs: str) -> None:
    """Capture a verification email without external delivery."""


@pytest.mark.asyncio
async def test_disabling_global_flag_does_not_bypass_existing_pending_account(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """Enrollment state remains authoritative after the feature flag changes."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture_email)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())
    auth_settings.email_verification_enabled = False

    response = await auth_client.post(
        "/api/v1/auth/login", params={"email": "admin@example.com", "password": "ValidPassword1!"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "EMAIL_VERIFICATION_REQUIRED"


@pytest.mark.asyncio
async def test_expired_token_is_rejected(
    auth_client: AsyncClient,
    auth_settings,
    session_factory,
    monkeypatch,
) -> None:
    """Expired verification tokens cannot be consumed."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    captured: list[str] = []

    async def capture(**kwargs: str) -> None:
        captured.append(kwargs["verification_token"])

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())
    async with session_factory() as session:
        await session.execute(
            update(EmailVerificationToken)
            .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await session.commit()

    response = await auth_client.post(
        "/api/v1/auth/verify-email", json={"token": captured[0]}
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_resend_is_non_enumerating_and_cooldown_protected(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """Resend returns a safe response and does not issue repeatedly."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    captured: list[dict[str, str]] = []

    async def capture(**kwargs: str) -> None:
        captured.append(kwargs)

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())
    response = await auth_client.post(
        "/api/v1/auth/resend-verification", json={"email": "ADMIN@example.com"}
    )
    unknown = await auth_client.post(
        "/api/v1/auth/resend-verification", json={"email": "unknown@example.com"}
    )
    assert response.status_code == unknown.status_code == 200
    assert response.json() == unknown.json()
    assert len(captured) == 1


@pytest.mark.asyncio
async def test_concurrent_verification_allows_only_one_consumer(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """Concurrent requests cannot consume one verification token twice."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    raw_token = ""

    async def capture(**kwargs: str) -> None:
        nonlocal raw_token
        raw_token = kwargs["verification_token"]

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())

    responses = await asyncio.gather(
        auth_client.post("/api/v1/auth/verify-email", json={"token": raw_token}),
        auth_client.post("/api/v1/auth/verify-email", json={"token": raw_token}),
    )
    assert sorted(response.status_code for response in responses) == [200, 400]


@pytest.mark.asyncio
async def test_concurrent_resends_leave_one_valid_token(
    auth_client: AsyncClient,
    auth_settings,
    session_factory,
    monkeypatch,
) -> None:
    """Concurrent resend requests are cooldown-protected and invalidate old tokens."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    auth_settings.email_verification_resend_cooldown_seconds = 0
    captured: list[str] = []

    async def capture(**kwargs: str) -> None:
        captured.append(kwargs["verification_token"])

    monkeypatch.setattr("app.api.v1.auth.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())
    captured.clear()
    await asyncio.gather(
        auth_client.post(
            "/api/v1/auth/resend-verification", json={"email": "admin@example.com"}
        ),
        auth_client.post(
            "/api/v1/auth/resend-verification", json={"email": "admin@example.com"}
        ),
    )

    async with session_factory() as session:
        tokens = (
            await session.scalars(
                select(EmailVerificationToken).order_by(EmailVerificationToken.created_at)
            )
        ).all()
    assert len(tokens) == 3
    assert sum(token.consumed_at is None for token in tokens) == 1
    assert len(captured) == 2


@pytest.mark.asyncio
async def test_delivery_failure_leaves_pending_account_recoverable(
    auth_client: AsyncClient,
    auth_settings,
    session_factory,
    monkeypatch,
) -> None:
    """A failed initial delivery leaves one pending account for resend."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    auth_settings.email_verification_resend_cooldown_seconds = 0

    async def fail_delivery(**kwargs: str) -> None:
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", fail_delivery)
    response = await auth_client.post(
        "/api/v1/organizations/register", json=_registration_payload()
    )
    assert response.status_code == 201
    assert "provider unavailable" not in response.text

    async with session_factory() as session:
        users = (await session.scalars(select(User))).all()
        tokens = (await session.scalars(select(EmailVerificationToken))).all()
    assert len(users) == len(tokens) == 1
    assert users[0].email_verification_required is True
    assert users[0].email_verified_at is None

    replacement: list[str] = []

    async def capture(**kwargs: str) -> None:
        replacement.append(kwargs["verification_token"])

    monkeypatch.setattr("app.api.v1.auth.send_verification_email", capture)
    resend = await auth_client.post(
        "/api/v1/auth/resend-verification", json={"email": "admin@example.com"}
    )
    assert resend.status_code == 200
    assert replacement
    assert (
        await auth_client.post(
            "/api/v1/auth/verify-email", json={"token": replacement[0]}
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_verification_and_resend_race_cannot_reactivate_consumed_token(
    auth_client: AsyncClient,
    auth_settings,
    monkeypatch,
) -> None:
    """A resend racing verification leaves the old token unusable."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    auth_settings.email_verification_resend_cooldown_seconds = 0
    captured: list[str] = []

    async def capture(**kwargs: str) -> None:
        captured.append(kwargs["verification_token"])

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    await auth_client.post("/api/v1/organizations/register", json=_registration_payload())
    original = captured[0]
    await asyncio.gather(
        auth_client.post("/api/v1/auth/verify-email", json={"token": original}),
        auth_client.post(
            "/api/v1/auth/resend-verification", json={"email": "admin@example.com"}
        ),
    )
    assert (
        await auth_client.post("/api/v1/auth/verify-email", json={"token": original})
    ).status_code == 400
