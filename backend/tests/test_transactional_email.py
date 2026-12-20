"""Transactional email provider contract tests."""

from __future__ import annotations

import html
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.config import Settings
from app.services.transactional_email import (
    EmailDeliveryError,
    captured_emails,
    clear_captured_emails,
    send_current_email_verification_email,
    send_email_change_email,
    send_verification_email,
)


def _settings(provider: str = "local") -> Settings:
    """Build isolated provider settings for tests."""
    return Settings(
        environment="test",
        jwt_secret_key="test-secret",
        transactional_email_provider=provider,
        transactional_email_from="AXON <no-reply@example.test>",
        resend_api_key="re_test_key",
        brevo_api_key="brevo-test-key",
        brevo_sender_email="no-reply@example.test",
        email_verification_url="https://app.example.test/verify-email",
    )


@pytest.mark.asyncio
async def test_local_provider_captures_escaped_html_and_plain_text() -> None:
    """Local delivery keeps safe inspection content without external calls."""
    clear_captured_emails()
    await send_verification_email(
        settings=_settings(),
        recipient="admin@example.test",
        administrator_name="Ada <Admin>",
        organization_name="Northwind & Co",
        verification_token="raw-token",
        expires_in_seconds=86_400,
    )
    message = captured_emails()[-1]
    assert "Ada &lt;Admin&gt;" in message.html_body
    assert "Northwind &amp; Co" in message.html_body
    assert "raw-token" in message.text_body
    assert "password" not in message.html_body.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://localhost:5174", "https://axon.example.test"]
)
async def test_email_links_use_purpose_route_and_configured_frontend_origin(origin: str) -> None:
    """Registration, current-email and change links retain the configured origin."""
    settings = _settings()
    settings.email_verification_url = f"{origin}/verify-email"
    clear_captured_emails()
    common = {
        "settings": settings,
        "recipient": "admin@example.test",
        "administrator_name": "Ada",
        "organization_name": "Northwind",
        "verification_token": "token+/= value",
        "expires_in_seconds": 86_400,
    }
    await send_verification_email(**common)
    await send_current_email_verification_email(**common)
    await send_email_change_email(**common)
    for message, path in zip(
        captured_emails(),
        ("/verify-email", "/verify-current-email", "/confirm-email-change"),
        strict=True,
    ):
        link = next(part for part in message.text_body.split() if part.startswith(origin))
        parsed = urlsplit(link)
        assert f"{parsed.scheme}://{parsed.netloc}" == origin
        assert parsed.path == path
        assert parse_qs(parsed.query)["token"] == ["token+/= value"]
        assert html.escape(link, quote=True) in message.html_body


@pytest.mark.asyncio
async def test_resend_provider_posts_expected_payload_and_idempotency(monkeypatch) -> None:
    """Resend receives both formats and a stable non-raw idempotency key."""
    requests: list[dict[str, object]] = []

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["timeout"] == 10.0

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, **kwargs: object) -> httpx.Response:
            requests.append({"url": url, **kwargs})
            return httpx.Response(200, json={"id": "email-id"})

    monkeypatch.setattr("app.services.transactional_email.httpx.AsyncClient", FakeClient)
    await send_verification_email(
        settings=_settings("resend"),
        recipient="admin@example.test",
        administrator_name="Ada",
        organization_name="Northwind",
        verification_token="raw-token",
        expires_in_seconds=86_400,
    )
    request = requests[0]
    assert request["url"] == "https://api.resend.com/emails"
    payload = request["json"]
    assert isinstance(payload, dict)
    assert payload["to"] == ["admin@example.test"]
    assert payload["from"] == "AXON <no-reply@example.test>"
    assert "raw-token" in payload["text"]
    assert request["headers"]["Idempotency-Key"] != "raw-token"


@pytest.mark.asyncio
async def test_resend_provider_hides_provider_rejection(monkeypatch) -> None:
    """Provider response details never escape as application errors."""

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> httpx.Response:
            return httpx.Response(429, text="secret provider response")

    monkeypatch.setattr("app.services.transactional_email.httpx.AsyncClient", FakeClient)
    with pytest.raises(EmailDeliveryError, match="rejected") as exc_info:
        await send_verification_email(
            settings=_settings("resend"),
            recipient="admin@example.test",
            administrator_name="Ada",
            organization_name="Northwind",
            verification_token="raw-token",
            expires_in_seconds=86_400,
        )
    assert "secret" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_brevo_provider_posts_sender_payload_and_sanitizes_acceptance(monkeypatch) -> None:
    """Brevo accepts the expected payload without leaking API credentials."""
    requests: list[dict[str, object]] = []

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["timeout"] == 10.0

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, **kwargs: object) -> httpx.Response:
            requests.append({"url": url, **kwargs})
            return httpx.Response(201, json={"messageId": "accepted"})

    monkeypatch.setattr("app.services.transactional_email.httpx.AsyncClient", FakeClient)
    await send_verification_email(
        settings=_settings("brevo"),
        recipient="admin@example.test",
        administrator_name="Ada",
        organization_name="Northwind",
        verification_token="private-token",
        expires_in_seconds=3600,
    )
    request = requests[0]
    assert request["url"] == "https://api.brevo.com/v3/smtp/email"
    assert request["headers"]["api-key"] == "brevo-test-key"
    payload = request["json"]
    assert payload["sender"] == {"name": "AXON", "email": "no-reply@example.test"}
    assert payload["to"] == [{"email": "admin@example.test"}]
    assert "private-token" in payload["textContent"]
    assert "private-token" in payload["htmlContent"]


def test_brevo_configuration_requires_api_key_and_sender() -> None:
    """Brevo cannot be selected without credentials and a sender email."""
    with pytest.raises(ValueError, match="BREVO_API_KEY"):
        Settings(_env_file=None, environment="test", transactional_email_provider="brevo")


def test_resend_configuration_requires_credentials() -> None:
    """A Resend provider cannot be constructed without its API key."""
    with pytest.raises(ValueError, match="RESEND_API_KEY"):
        Settings(
            environment="test",
            jwt_secret_key="test-secret",
            transactional_email_provider="resend",
            transactional_email_from="AXON <no-reply@example.test>",
            resend_api_key="",
        )
