"""Focused account profile API regression tests."""

from __future__ import annotations

import pytest

from app.api.deps import get_current_user_from_token
from app.core.database import get_async_session
from app.models import Organization, User, UserRole, hash_password


async def _user(session_factory, role: str) -> User:
    async with session_factory() as session:
        organization = Organization(name="Acme", slug=f"acme-{role}")
        session.add(organization)
        await session.flush()
        user = User(
            email=f"{role}@example.test",
            full_name=role.title(),
            role=role,
            organization_id=organization.id,
            hashed_password=hash_password("Password123!"),
        )
        session.add(user)
        await session.commit()
        return user


@pytest.fixture
def account_session_override(app, session_factory):
    """Bind account routes to the isolated test database."""
    async def override():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = override
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("role", [UserRole.ADMIN, UserRole.MANAGER, UserRole.EMPLOYEE])
async def test_profile_is_available_to_all_roles(
    client, app, session_factory, account_session_override, role
):
    user = await _user(session_factory, role)
    app.dependency_overrides[get_current_user_from_token] = lambda: user
    response = await client.get("/api/v1/account/me")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["organization_name"] == "Acme"
    assert data["email_verification_required"] is False
    assert data["email_verified_at"] is None


@pytest.mark.asyncio
async def test_profile_update_rejects_privileged_fields(
    client, app, session_factory, account_session_override
):
    user = await _user(session_factory, UserRole.ADMIN)
    app.dependency_overrides[get_current_user_from_token] = lambda: user
    response = await client.patch(
        "/api/v1/account/profile", json={"full_name": "New", "role": "employee"}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_profile_update_changes_only_name(
    client, app, session_factory, account_session_override
):
    user = await _user(session_factory, UserRole.EMPLOYEE)
    app.dependency_overrides[get_current_user_from_token] = lambda: user
    response = await client.patch("/api/v1/account/profile", json={"full_name": "Updated"})
    assert response.status_code == 200
    assert response.json()["data"]["full_name"] == "Updated"


@pytest.mark.asyncio
async def test_profile_requires_authentication(client, account_session_override):
    response = await client.get("/api/v1/account/me")
    assert response.status_code == 401
