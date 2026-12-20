"""Tests for public organization and initial administrator registration."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.models import Organization, User, UserRole
from app.schemas import OrganizationRegistrationRequest
from app.services import organization_registration
from app.services.organization_registration import register_organization


def _payload(
    *,
    name: str = "Northwind",
    slug: str = "Northwind",
    email: str = "Admin@Example.com",
    password: str = "ValidPassword1!",
) -> dict[str, str]:
    """Return a valid registration payload."""
    return {
        "organization_name": name,
        "organization_slug": slug,
        "admin_full_name": "Ada Admin",
        "admin_email": email,
        "password": password,
        "confirm_password": password,
    }


async def test_registers_organization_and_first_admin(
    auth_client,
    auth_settings,
    session_factory,
) -> None:
    """Create one organization and an explicitly privileged first admin."""
    auth_settings.organization_registration_enabled = True

    response = await auth_client.post("/api/v1/organizations/register", json=_payload())

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["organization"]["slug"] == "northwind"
    assert data["administrator"]["email"] == "admin@example.com"
    assert data["administrator"]["role"] == UserRole.ADMIN
    assert "password" not in response.text
    assert "hashed_password" not in response.text

    async with session_factory() as session:
        organization = await session.scalar(
            select(Organization).where(Organization.slug == "northwind")
        )
        user = await session.scalar(select(User).where(User.email == "admin@example.com"))
        assert organization is not None
        assert user is not None
        assert user.organization_id == organization.id
        assert user.role == UserRole.ADMIN
        assert user.hashed_password != "ValidPassword1!"

    login = await auth_client.post(
        "/api/v1/auth/login",
        params={"email": "ADMIN@example.com", "password": "ValidPassword1!"},
    )
    assert login.status_code == 200


async def test_registration_dispatches_verification_email(
    auth_client, auth_settings, monkeypatch
) -> None:
    """Dispatch a verification message for the created admin when enabled."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    dispatched: list[dict[str, object]] = []

    async def capture(**kwargs: object) -> None:
        dispatched.append(kwargs)

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", capture)
    response = await auth_client.post("/api/v1/organizations/register", json=_payload())

    assert response.status_code == 201
    assert response.json()["data"]["verification_required"] is True
    assert response.json()["data"]["verification_email_status"] == "accepted"
    assert len(dispatched) == 1
    assert dispatched[0]["recipient"] == "admin@example.com"
    assert dispatched[0]["administrator_name"] == "Ada Admin"
    assert dispatched[0]["organization_name"] == "Northwind"
    assert isinstance(dispatched[0]["verification_token"], str)
    assert (
        dispatched[0]["expires_in_seconds"] == auth_settings.email_verification_token_expire_seconds
    )
    assert "verification_token" not in response.text


async def test_failed_verification_dispatch_preserves_registration(
    auth_client, auth_settings, session_factory, monkeypatch, caplog
) -> None:
    """A mail failure leaves a pending account and never exposes provider details."""
    auth_settings.organization_registration_enabled = True
    auth_settings.email_verification_enabled = True
    auth_settings.email_verification_resend_cooldown_seconds = 60

    async def fail(**kwargs: object) -> None:
        raise RuntimeError("private provider details")

    monkeypatch.setattr("app.api.v1.organizations.send_verification_email", fail)
    response = await auth_client.post("/api/v1/organizations/register", json=_payload())
    assert response.status_code == 201
    assert response.json()["data"]["verification_email_status"] == "failed"
    assert response.json()["data"]["verification_resend_cooldown_seconds"] == 60
    assert "private provider details" not in response.text + caplog.text
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.email == "admin@example.com"))
        assert user is not None and user.email_verification_required
        assert user.email_verified_at is None
    assert (
        await auth_client.post("/api/v1/organizations/register", json=_payload())
    ).status_code == 409


async def test_registration_is_disabled_by_default(auth_client) -> None:
    """Reject public registration unless explicitly enabled."""
    response = await auth_client.post("/api/v1/organizations/register", json=_payload())

    assert response.status_code == 404


async def test_registration_rejects_duplicate_slug_and_email(
    auth_client,
    auth_settings,
) -> None:
    """Reject duplicate normalized organization and administrator identities."""
    auth_settings.organization_registration_enabled = True
    assert (
        await auth_client.post("/api/v1/organizations/register", json=_payload())
    ).status_code == 201

    duplicate_slug = await auth_client.post(
        "/api/v1/organizations/register",
        json=_payload(name="Other", email="other@example.com"),
    )
    assert duplicate_slug.status_code == 409

    duplicate_email = await auth_client.post(
        "/api/v1/organizations/register",
        json=_payload(name="Other", slug="other", email="ADMIN@example.com"),
    )
    assert duplicate_email.status_code == 409


async def test_registration_rejects_invalid_input_and_client_privilege_fields(
    auth_client,
    auth_settings,
) -> None:
    """Reject weak credentials, mismatches, and ignored privilege injection."""
    auth_settings.organization_registration_enabled = True
    weak = _payload(password="weak")
    weak["confirm_password"] = "weak"
    assert (await auth_client.post("/api/v1/organizations/register", json=weak)).status_code == 422

    mismatch = _payload()
    mismatch["confirm_password"] = "DifferentPassword1!"
    assert (
        await auth_client.post("/api/v1/organizations/register", json=mismatch)
    ).status_code == 422

    injected = _payload(slug="safe")
    injected["role"] = "admin"
    injected["organization_id"] = "existing-org"
    response = await auth_client.post("/api/v1/organizations/register", json=injected)
    assert response.status_code == 422


async def test_two_independent_organizations_can_register(auth_client, auth_settings) -> None:
    """Allow independent organizations with distinct slugs and administrators."""
    auth_settings.organization_registration_enabled = True
    first = await auth_client.post("/api/v1/organizations/register", json=_payload())
    second = await auth_client.post(
        "/api/v1/organizations/register",
        json=_payload(
            name="Contoso",
            slug="contoso",
            email="admin@contoso.example",
        ),
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["data"]["organization"]["id"] != second.json()["data"]["organization"]["id"]


async def test_registration_rolls_back_when_admin_creation_fails(
    auth_settings,
    session_factory,
    monkeypatch,
) -> None:
    """Do not leave an organization when administrator provisioning fails."""
    auth_settings.organization_registration_enabled = True

    def fail_hash(_: str) -> str:
        raise RuntimeError("simulated provisioning failure")

    monkeypatch.setattr(organization_registration, "hash_password", fail_hash)
    request = OrganizationRegistrationRequest(**_payload())
    async with session_factory() as session:
        try:
            await register_organization(session, request)
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected simulated provisioning failure")

    async with session_factory() as session:
        assert (
            await session.scalar(select(Organization).where(Organization.slug == "northwind"))
            is None
        )


async def test_concurrent_duplicate_registration_has_one_winner(
    auth_client,
    auth_settings,
) -> None:
    """Let the database uniqueness constraint decide a concurrent duplicate."""
    auth_settings.organization_registration_enabled = True
    responses = await asyncio.gather(
        auth_client.post("/api/v1/organizations/register", json=_payload()),
        auth_client.post("/api/v1/organizations/register", json=_payload()),
    )

    assert sorted(response.status_code for response in responses) == [201, 409]
