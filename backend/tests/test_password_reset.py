"""Exercise password recovery against per-test isolated SQLite databases."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings
from app.models import (
    EmailChangeRequest,
    EmailVerificationToken,
    Organization,
    PasswordResetToken,
    RefreshToken,
    User,
)
from app.services.transactional_email import captured_emails, clear_captured_emails

OLD = "ValidPassword1!"
NEW = "ChangedPassword2!"
BASE = "/api/v1/auth"


def test_recovery_configuration_rejects_unsafe_values():
    """Keep reset disabled by default and validate enabled deployment settings."""
    assert Settings(_env_file=None).password_reset_enabled is False
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(_env_file=None, password_reset_enabled=True, jwt_secret_key="")
    with pytest.raises(ValidationError, match="password_reset_token_expire_seconds"):
        Settings(_env_file=None, password_reset_token_expire_seconds=0)
    with pytest.raises(ValidationError, match="password_reset_trusted_proxy_ips"):
        Settings(_env_file=None, password_reset_trusted_proxy_ips=["not-an-ip"])
    with pytest.raises(ValidationError, match="Resend"):
        Settings(
            _env_file=None,
            environment="production",
            password_reset_enabled=True,
            jwt_secret_key="test-only",
            email_verification_url="https://example.test/verify-email",
            transactional_email_provider="mock",
        )


@pytest.fixture(autouse=True)
def _clear_capture():
    clear_captured_emails()
    yield
    clear_captured_emails()


@pytest.fixture
def recovery_settings(auth_settings):
    """Enable recovery with a mock-only provider and a fixed frontend origin."""
    return auth_settings.model_copy(
        update={
            "password_reset_enabled": True,
            "transactional_email_provider": "mock",
            "email_verification_url": "http://127.0.0.1:5175/verify-email",
        }
    )


@pytest.fixture
async def recovery_client(app, recovery_settings, session_factory):
    """Bind public recovery endpoints to test-only settings and database."""
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_settings_dep
    from app.core.config import get_settings
    from app.core.database import get_async_session

    app.dependency_overrides[get_settings] = lambda: recovery_settings
    app.dependency_overrides[get_settings_dep] = lambda: recovery_settings

    async def _session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = _session
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client


async def _verified(make_user, session_factory, email="verified@example.com", **kwargs):
    user = await make_user(email, **kwargs)
    async with session_factory() as session:
        db_user = await session.get(User, user.id)
        db_user.email_verified_at = datetime.now(UTC)
        await session.commit()
    return user


async def _request_token(client, email):
    response = await client.post(f"{BASE}/forgot-password", json={"email": email})
    assert response.status_code == 200
    link = next(
        line
        for line in captured_emails()[-1].text_body.splitlines()
        if "/reset-password?token=" in line
    ).split("Reset your password: ")[-1]
    assert urlsplit(link).path == "/reset-password"
    assert urlsplit(link).netloc == "127.0.0.1:5175"
    return parse_qs(urlsplit(link).query)["token"][0]


@pytest.mark.parametrize("notification_fails", [False, True])
async def test_authenticated_password_change(
    notification_fails, recovery_client, recovery_settings, make_user, session_factory, monkeypatch
):
    """Change only the signed-in account, enforce reauthentication, and revoke credentials."""
    import httpx

    user = await _verified(make_user, session_factory)
    other = await _verified(make_user, session_factory, "other@example.com")
    login = await recovery_client.post(
        f"{BASE}/login", params={"email": user.email, "password": OLD}
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    old_cookie = recovery_client.cookies.get("refresh_token")
    reset_token = await _request_token(recovery_client, user.email)
    recovery_settings.transactional_email_provider = "brevo"
    recovery_settings.brevo_api_key = "mock-key"
    recovery_settings.brevo_sender_email = "sender@example.test"
    requests = []

    def accept(request):
        requests.append(request)
        return httpx.Response(503 if notification_fails else 201)

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        "app.services.transactional_email.httpx.AsyncClient",
        lambda **kwargs: client_class(transport=httpx.MockTransport(accept), **kwargs),
    )
    endpoint = "/api/v1/account/password"
    payload = {"current_password": OLD, "new_password": NEW, "confirm_password": NEW}
    assert (await recovery_client.post(endpoint, json=payload)).status_code == 401
    for changes, status in [
        ({"current_password": "wrong"}, 400),
        ({"new_password": "weak"}, 422),
        ({"confirm_password": OLD}, 422),
        ({"new_password": OLD, "confirm_password": OLD}, 400),
        ({"user_id": other.id}, 422),
    ]:
        response = await recovery_client.post(endpoint, headers=headers, json=payload | changes)
        assert response.status_code == status
        assert OLD not in response.text and NEW not in response.text
    results = await asyncio.gather(
        *(recovery_client.post(endpoint, headers=headers, json=payload) for _ in range(2))
    )
    assert sum(response.status_code == 200 for response in results) == 1
    assert all(response.status_code in {200, 401, 409} for response in results)
    assert len(requests) == 1
    assert requests[0].url.host == "api.brevo.com"
    assert requests[0].headers["api-key"] == "mock-key"
    assert user.email.encode() in requests[0].content
    assert all(secret.encode() not in requests[0].content for secret in (OLD, NEW, reset_token))
    assert (await recovery_client.get(f"{BASE}/me", headers=headers)).status_code == 401
    recovery_client.cookies.set("refresh_token", old_cookie, path="/api/v1/auth")
    assert (
        await recovery_client.post(f"{BASE}/refresh", headers={"Origin": "http://testserver"})
    ).status_code == 401
    async with session_factory() as session:
        assert all(
            token.revoked_at
            for token in await session.scalars(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            )
        )
    assert (
        await recovery_client.post(
            f"{BASE}/reset-password",
            json={"token": reset_token, "new_password": NEW, "confirm_password": NEW},
        )
    ).status_code == 400
    for email, password, expected in [
        (user.email, OLD, 401),
        (user.email, NEW, 200),
        (other.email, OLD, 200),
    ]:
        assert (
            await recovery_client.post(
                f"{BASE}/login", params={"email": email, "password": password}
            )
        ).status_code == expected


@pytest.mark.parametrize("role", ["admin", "manager", "employee"])
async def test_verified_roles_reset_and_revoke_sessions(
    role, recovery_client, make_user, session_factory
):
    user = await _verified(make_user, session_factory, f"{role}@example.com", role=role)
    login = await recovery_client.post(
        f"{BASE}/login", params={"email": user.email, "password": OLD}
    )
    assert login.status_code == 200
    old_access = login.json()["access_token"]
    token = await _request_token(recovery_client, user.email)
    async with session_factory() as session:
        stored = await session.scalar(
            select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
        )
        assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in stored.token_hash
    result = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert result.status_code == 200
    assert "access_token" not in result.text
    assert captured_emails()[-1].subject == "Your AXON password changed"
    assert token not in captured_emails()[-1].text_body
    assert (
        await recovery_client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {old_access}"})
    ).status_code == 401
    assert (
        await recovery_client.post(f"{BASE}/refresh", headers={"Origin": "http://testserver"})
    ).status_code == 401
    assert (
        await recovery_client.post(f"{BASE}/login", params={"email": user.email, "password": OLD})
    ).status_code == 401
    assert (
        await recovery_client.post(f"{BASE}/login", params={"email": user.email, "password": NEW})
    ).status_code == 200
    assert (
        await recovery_client.post(
            f"{BASE}/reset-password",
            json={"token": token, "new_password": NEW, "confirm_password": NEW},
        )
    ).status_code == 400


async def test_generic_unknown_unverified_inactive_and_organization(
    recovery_client, make_user, make_organization, session_factory
):
    legacy = await make_user("legacy@example.com")
    inactive = await make_user("inactive@example.com", is_active=False)
    org = await make_organization()
    org_user = await _verified(
        make_user, session_factory, "org@example.com", organization_id=org.id
    )
    async with session_factory() as session:
        db_org = await session.get(Organization, org.id)
        db_org.is_active = False
        await session.commit()
    responses = []
    for email in ("unknown@example.com", legacy.email, inactive.email, org_user.email):
        responses.append(
            (await recovery_client.post(f"{BASE}/forgot-password", json={"email": email})).json()
        )
    assert all(item == responses[0] for item in responses)
    assert not captured_emails()
    assert (
        await recovery_client.post(f"{BASE}/login", params={"email": legacy.email, "password": OLD})
    ).status_code == 200


async def test_cooldown_rate_limits_and_retry(
    recovery_client, recovery_settings, make_user, session_factory
):
    user = await _verified(make_user, session_factory)
    await _request_token(recovery_client, user.email)
    for _ in range(3):
        response = await recovery_client.post(f"{BASE}/forgot-password", json={"email": user.email})
        assert response.status_code == 200
    assert len(captured_emails()) == 1
    recovery_settings.password_reset_resend_cooldown_seconds = 0
    recovery_settings.password_reset_account_limit = 4
    await recovery_client.post(f"{BASE}/forgot-password", json={"email": user.email})
    assert len(captured_emails()) == 1


async def test_client_limit_is_shared_across_accounts(
    recovery_client, recovery_settings, make_user, session_factory
):
    """A client cannot evade the shared database limit by changing emails."""
    first = await _verified(make_user, session_factory, "first@example.com")
    second = await _verified(make_user, session_factory, "second@example.com")
    recovery_settings.password_reset_client_limit = 1
    await _request_token(recovery_client, first.email)
    response = await recovery_client.post(f"{BASE}/forgot-password", json={"email": second.email})
    assert response.status_code == 200
    assert len(captured_emails()) == 1


async def test_expired_cross_purpose_and_invalid_password(
    recovery_client, make_user, session_factory
):
    user = await _verified(make_user, session_factory)
    token = await _request_token(recovery_client, user.email)
    wrong = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": "weak", "confirm_password": "weak"},
    )
    assert wrong.status_code == 422
    assert token not in wrong.text
    assert "weak" not in wrong.text
    mismatch = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": OLD},
    )
    assert mismatch.status_code == 422
    verification_token = "verification-only-token-opaque-abcdef"
    async with session_factory() as session:
        session.add(
            EmailVerificationToken(
                user_id=user.id,
                email=user.email,
                token_hash=hashlib.sha256(verification_token.encode()).hexdigest(),
                purpose="current_email_verification",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        await session.commit()
    cross = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": verification_token, "new_password": NEW, "confirm_password": NEW},
    )
    assert cross.status_code == 400
    assert verification_token not in cross.text
    async with session_factory() as session:
        stored = await session.scalar(
            select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
        )
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    expired = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert expired.status_code == 400


async def test_concurrent_token_consumption(recovery_client, make_user, session_factory):
    user = await _verified(make_user, session_factory)
    token = await _request_token(recovery_client, user.email)
    body = {"token": token, "new_password": NEW, "confirm_password": NEW}
    first, second = await asyncio.gather(
        recovery_client.post(f"{BASE}/reset-password", json=body),
        recovery_client.post(f"{BASE}/reset-password", json=body),
    )
    assert sorted((first.status_code, second.status_code)) == [200, 400]


async def test_delivery_failure_is_generic_and_retryable(
    recovery_client, recovery_settings, make_user, session_factory, monkeypatch
):
    """A provider error must not reveal eligibility or permanently block retries."""
    from app.api.v1 import auth

    user = await _verified(make_user, session_factory)

    async def fail(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(auth, "send_password_reset_email", fail)
    eligible = await recovery_client.post(f"{BASE}/forgot-password", json={"email": user.email})
    unknown = await recovery_client.post(
        f"{BASE}/forgot-password", json={"email": "missing@example.com"}
    )
    assert eligible.status_code == unknown.status_code == 200
    assert eligible.json() == unknown.json()
    assert not captured_emails()
    recovery_settings.password_reset_resend_cooldown_seconds = 0
    monkeypatch.undo()
    await recovery_client.post(f"{BASE}/forgot-password", json={"email": user.email})
    assert len(captured_emails()) == 1


async def test_reset_invalidates_email_change_and_other_tokens(
    recovery_client, make_user, session_factory
):
    """Reset wins over pending credential-sensitive flows."""
    user = await _verified(make_user, session_factory)
    token = await _request_token(recovery_client, user.email)
    async with session_factory() as session:
        db_user = await session.get(User, user.id)
        request = EmailChangeRequest(
            user_id=user.id,
            organization_id=None,
            current_email=user.email,
            requested_email="new@example.com",
            new_token_hash=hashlib.sha256(b"new-email-token").hexdigest(),
            old_token_hash=hashlib.sha256(b"old-email-token").hexdigest(),
            token_version=db_user.token_version,
            status="pending",
            password_confirmed_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.add(request)
        await session.commit()
        request_id = request.id
    result = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert result.status_code == 200
    async with session_factory() as session:
        request = await session.get(EmailChangeRequest, request_id)
        assert request.status == "cancelled"
        assert request.cancelled_at is not None


async def test_unrelated_user_session_survives_recovery(
    recovery_client, make_user, session_factory
):
    """Resetting one account must not revoke another user's access token."""
    target = await _verified(make_user, session_factory, "target@example.com")
    other = await _verified(make_user, session_factory, "other@example.com")
    login = await recovery_client.post(
        f"{BASE}/login", params={"email": other.email, "password": OLD}
    )
    assert login.status_code == 200
    access = login.json()["access_token"]
    token = await _request_token(recovery_client, target.email)
    result = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert result.status_code == 200
    me = await recovery_client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["id"] == other.id


async def test_email_change_wins_before_reset_token_is_consumed(
    recovery_client, make_user, session_factory
):
    """A reset link cannot overwrite an account after its email identity changes."""
    user = await _verified(make_user, session_factory)
    token = await _request_token(recovery_client, user.email)
    async with session_factory() as session:
        db_user = await session.get(User, user.id)
        db_user.email = "changed@example.com"
        db_user.token_version += 1
        await session.commit()
    response = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert response.status_code == 400
    assert (
        await recovery_client.post(
            f"{BASE}/login", params={"email": "changed@example.com", "password": OLD}
        )
    ).status_code == 200


async def test_success_invalidates_other_outstanding_reset_links(
    recovery_client, recovery_settings, make_user, session_factory
):
    """A completed reset consumes every older link for that account."""
    user = await _verified(make_user, session_factory)
    first = await _request_token(recovery_client, user.email)
    recovery_settings.password_reset_resend_cooldown_seconds = 0
    second = await _request_token(recovery_client, user.email)
    assert first != second
    assert (
        await recovery_client.post(
            f"{BASE}/reset-password",
            json={"token": first, "new_password": NEW, "confirm_password": NEW},
        )
    ).status_code == 200
    assert (
        await recovery_client.post(
            f"{BASE}/reset-password",
            json={"token": second, "new_password": NEW, "confirm_password": NEW},
        )
    ).status_code == 400


async def test_notification_failure_does_not_rollback_password(
    recovery_client, make_user, session_factory, monkeypatch
):
    """Post-commit notification failures leave the new password usable."""
    from app.api.v1 import auth

    user = await _verified(make_user, session_factory)
    token = await _request_token(recovery_client, user.email)

    async def fail(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(auth, "send_password_changed_email", fail)
    result = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": NEW, "confirm_password": NEW},
    )
    assert result.status_code == 200
    assert (
        await recovery_client.post(f"{BASE}/login", params={"email": user.email, "password": NEW})
    ).status_code == 200


@pytest.mark.parametrize(
    "purpose", ["email_verification", "current_email_verification", "email_change"]
)
async def test_cross_purpose_tokens_are_rejected(
    purpose, recovery_client, make_user, session_factory
):
    """Other account token families cannot authorize password recovery."""
    user = await _verified(make_user, session_factory)
    raw = "other-purpose-opaque-token-abcdefghi"
    digest = hashlib.sha256(raw.encode()).hexdigest()
    async with session_factory() as session:
        if purpose == "email_change":
            session.add(
                EmailChangeRequest(
                    user_id=user.id,
                    current_email=user.email,
                    requested_email="replacement@example.com",
                    new_token_hash=digest,
                    token_version=user.token_version,
                    status="pending",
                    password_confirmed_at=datetime.now(UTC),
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
        else:
            session.add(
                EmailVerificationToken(
                    user_id=user.id,
                    email=user.email,
                    token_hash=digest,
                    purpose=purpose,
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
        await session.commit()
    result = await recovery_client.post(
        f"{BASE}/reset-password",
        json={"token": raw, "new_password": NEW, "confirm_password": NEW},
    )
    assert result.status_code == 400
