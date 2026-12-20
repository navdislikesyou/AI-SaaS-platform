"""Platform-level transactional email providers and verification templates."""

from __future__ import annotations

import hashlib
import html
import json
from dataclasses import dataclass
from typing import Literal, Protocol, cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from app.core.config import Settings


class EmailDeliveryError(RuntimeError):
    """Indicate that a provider did not accept a transactional email."""


@dataclass(frozen=True)
class CapturedEmail:
    """A local-only email capture record."""

    recipient: str
    subject: str
    html_body: str
    text_body: str

    @property
    def body(self) -> str:
        """Return the plain-text body for backward-compatible inspection."""
        return self.text_body


class TransactionalEmailProvider(Protocol):
    """Define the provider contract used by verification workflows."""

    async def send_verification_email(self, **kwargs: str | int) -> None: ...

    async def send_email_change_email(self, **kwargs: str | int) -> None: ...

    async def send_password_reset_email(self, **kwargs: str | int) -> None: ...

    async def send_password_changed_email(self, **kwargs: str | int) -> None: ...


_captured_emails: list[CapturedEmail] = []
EmailPurpose = Literal["registration", "current", "change"]
_PURPOSE_PATHS = {
    "registration": "/verify-email",
    "current": "/verify-current-email",
    "change": "/confirm-email-change",
}


def captured_emails() -> tuple[CapturedEmail, ...]:
    """Return local captured messages for tests and development inspection."""
    return tuple(_captured_emails)


def clear_captured_emails() -> None:
    """Clear local captured messages."""
    _captured_emails.clear()


def _verification_content(
    settings: Settings,
    administrator_name: str,
    organization_name: str,
    verification_token: str,
    expires_in_seconds: int,
    purpose: EmailPurpose = "registration",
) -> tuple[str, str]:
    """Build escaped HTML and plain-text verification content."""
    configured = urlsplit(settings.email_verification_url)
    existing_query = [
        pair for pair in parse_qsl(configured.query, keep_blank_values=True) if pair[0] != "token"
    ]
    query = urlencode([*existing_query, ("token", verification_token)])
    link = urlunsplit((configured.scheme, configured.netloc, _PURPOSE_PATHS[purpose], query, ""))
    safe_name = html.escape(administrator_name)
    safe_organization = html.escape(organization_name)
    safe_link = html.escape(link, quote=True)
    hours = max(1, expires_in_seconds // 3600)
    html_body = (
        "<html><body><h1>AXON</h1>"
        f"<p>Hello {safe_name},</p>"
        f"<p>Verify your AXON email address for {safe_organization}.</p>"
        f'<p><a href="{safe_link}">Verify Email</a></p>'
        f"<p>This link expires in {hours} hours. If you did not request this, "
        "you can safely ignore this email.</p></body></html>"
    )
    text_body = (
        f"AXON\n\nHello {administrator_name},\n\n"
        f"Verify your AXON email address for {organization_name}:\n{link}\n\n"
        f"This link expires in {hours} hours. If you did not request this, "
        "you can safely ignore this email."
    )
    return html_body, text_body


def _password_reset_content(
    settings: Settings, name: str, token: str, expires_in_seconds: int
) -> tuple[str, str]:
    """Build a dedicated reset template from the configured trusted frontend origin."""
    configured = urlsplit(settings.email_verification_url)
    query = urlencode({"token": token})
    link = urlunsplit((configured.scheme, configured.netloc, "/reset-password", query, ""))
    minutes = max(1, expires_in_seconds // 60)
    return (
        "<html><body><h1>AXON</h1>"
        f"<p>Hello {html.escape(name)},</p>"
        "<p>We received a request to reset your AXON password.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Reset Password</a></p>'
        f"<p>This link expires in {minutes} minutes. If this was not you, ignore this email.</p>"
        "</body></html>",
        f"AXON\n\nHello {name},\n\nReset your password: {link}\n\n"
        f"This link expires in {minutes} minutes. If this was not you, ignore this email.",
    )


def _password_changed_content(name: str) -> tuple[str, str]:
    """Build a token-free password-change security notification."""
    return (
        "<html><body><h1>AXON</h1>"
        f"<p>Hello {html.escape(name)},</p>"
        "<p>Your AXON password was changed. If this was not you, contact your administrator.</p>"
        "</body></html>",
        f"AXON\n\nHello {name},\n\nYour AXON password was changed. "
        "If this was not you, contact your administrator.",
    )


class LocalTransactionalEmailProvider:
    """Capture messages in memory without external delivery."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _capture(self, message: CapturedEmail) -> None:
        """Persist local-only capture data outside the application database."""
        _captured_emails.append(message)
        if self.settings.local_email_capture_path is not None:
            path = self.settings.local_email_capture_path
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps(
                        {
                            "recipient": message.recipient,
                            "subject": message.subject,
                            "text_body": message.text_body,
                        }
                    )
                    + "\n"
                )

    async def send_verification_email(self, **kwargs: str | int) -> None:
        """Capture one rendered verification email."""
        html_body, text_body = _verification_content(
            self.settings,
            str(kwargs["administrator_name"]),
            str(kwargs["organization_name"]),
            str(kwargs["verification_token"]),
            int(kwargs["expires_in_seconds"]),
            cast(EmailPurpose, kwargs.get("purpose", "registration")),
        )
        self._capture(
            CapturedEmail(
                recipient=str(kwargs["recipient"]),
                subject="Verify your AXON email",
                html_body=html_body,
                text_body=text_body,
            )
        )

    async def send_email_change_email(self, **kwargs: str | int) -> None:
        """Capture an email-change message using the same safe local adapter."""
        html_body, text_body = _verification_content(
            self.settings,
            str(kwargs["administrator_name"]),
            str(kwargs["organization_name"]),
            str(kwargs["verification_token"]),
            int(kwargs["expires_in_seconds"]),
            "change",
        )
        self._capture(
            CapturedEmail(
                recipient=str(kwargs["recipient"]),
                subject="Confirm your AXON email change",
                html_body=html_body,
                text_body=text_body,
            )
        )

    async def send_password_reset_email(self, **kwargs: str | int) -> None:
        """Capture a password-reset link without external delivery."""
        content = _password_reset_content(
            self.settings,
            str(kwargs["name"]),
            str(kwargs["token"]),
            int(kwargs["expires_in_seconds"]),
        )
        self._capture(CapturedEmail(str(kwargs["recipient"]), "Reset your AXON password", *content))

    async def send_password_changed_email(self, **kwargs: str | int) -> None:
        """Capture a token-free password-change notification."""
        content = _password_changed_content(str(kwargs["name"]))
        self._capture(
            CapturedEmail(str(kwargs["recipient"]), "Your AXON password changed", *content)
        )


class MockTransactionalEmailProvider(LocalTransactionalEmailProvider):
    """Provide local capture behavior explicitly for automated tests."""


class ResendTransactionalEmailProvider:
    """Submit transactional email through Resend's HTTPS API."""

    endpoint = "https://api.resend.com/emails"

    def __init__(self, settings: Settings) -> None:
        if not settings.resend_api_key or not settings.transactional_email_from:
            raise EmailDeliveryError("Transactional email provider is not configured")
        self.settings = settings

    async def send_verification_email(self, **kwargs: str | int) -> None:
        """Send one verification email without exposing provider details."""
        html_body, text_body = _verification_content(
            self.settings,
            str(kwargs["administrator_name"]),
            str(kwargs["organization_name"]),
            str(kwargs["verification_token"]),
            int(kwargs["expires_in_seconds"]),
            cast(EmailPurpose, kwargs.get("purpose", "registration")),
        )
        token = str(kwargs["verification_token"])
        payload = {
            "from": self.settings.transactional_email_from,
            "to": [str(kwargs["recipient"])],
            "subject": (
                "Confirm your AXON email change"
                if kwargs.get("purpose") == "change"
                else "Verify your AXON email"
            ),
            "html": html_body,
            "text": text_body,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.resend_api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.transactional_email_timeout_seconds
            ) as client:
                response = await client.post(self.endpoint, json=payload, headers=headers)
            if response.status_code >= 400:
                raise EmailDeliveryError("Transactional email provider rejected the request")
        except httpx.HTTPError:
            raise EmailDeliveryError("Transactional email delivery failed") from None

    async def send_email_change_email(self, **kwargs: str | int) -> None:
        await self.send_verification_email(**kwargs, purpose="change")

    async def _send_password_message(
        self, recipient: str, subject: str, html_body: str, text_body: str, key: str
    ) -> None:
        """Deliver a recovery message with a stable provider idempotency key."""
        headers = {
            "Authorization": f"Bearer {self.settings.resend_api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": key,
        }
        payload = {
            "from": self.settings.transactional_email_from,
            "to": [recipient],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.transactional_email_timeout_seconds
            ) as client:
                response = await client.post(self.endpoint, json=payload, headers=headers)
            if response.status_code >= 400:
                raise EmailDeliveryError("Transactional email provider rejected the request")
        except httpx.HTTPError:
            raise EmailDeliveryError("Transactional email delivery failed") from None

    async def send_password_reset_email(self, **kwargs: str | int) -> None:
        """Send a reset link using the existing Resend transport."""
        token = str(kwargs["token"])
        content = _password_reset_content(
            self.settings, str(kwargs["name"]), token, int(kwargs["expires_in_seconds"])
        )
        await self._send_password_message(
            str(kwargs["recipient"]),
            "Reset your AXON password",
            *content,
            hashlib.sha256(f"reset:{token}".encode()).hexdigest(),
        )

    async def send_password_changed_email(self, **kwargs: str | int) -> None:
        """Send a password-change notice without credential content."""
        content = _password_changed_content(str(kwargs["name"]))
        await self._send_password_message(
            str(kwargs["recipient"]),
            "Your AXON password changed",
            *content,
            hashlib.sha256(f"changed:{kwargs['event_id']}".encode()).hexdigest(),
        )


class BrevoTransactionalEmailProvider:
    """Submit transactional email through Brevo's REST API."""

    endpoint = "https://api.brevo.com/v3/smtp/email"

    def __init__(self, settings: Settings) -> None:
        if not settings.brevo_api_key or not settings.brevo_sender_email:
            raise EmailDeliveryError("Transactional email provider is not configured")
        self.settings = settings

    async def _send(self, recipient: str, subject: str, content: tuple[str, str]) -> None:
        html_body, text_body = content
        payload = {
            "sender": {
                "name": self.settings.brevo_sender_name,
                "email": self.settings.brevo_sender_email,
            },
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": text_body,
            "htmlContent": html_body,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.transactional_email_timeout_seconds
            ) as client:
                response = await client.post(
                    self.endpoint,
                    json=payload,
                    headers={"api-key": self.settings.brevo_api_key, "Accept": "application/json"},
                )
            if response.status_code >= 400:
                raise EmailDeliveryError("Transactional email provider rejected the request")
        except httpx.HTTPError:
            raise EmailDeliveryError("Transactional email delivery failed") from None

    async def send_verification_email(self, **kwargs: str | int) -> None:
        content = _verification_content(
            self.settings,
            str(kwargs["administrator_name"]),
            str(kwargs["organization_name"]),
            str(kwargs["verification_token"]),
            int(kwargs["expires_in_seconds"]),
            cast(EmailPurpose, kwargs.get("purpose", "registration")),
        )
        subject = (
            "Confirm your AXON email change"
            if kwargs.get("purpose") == "change"
            else "Verify your AXON email"
        )
        await self._send(str(kwargs["recipient"]), subject, content)

    async def send_email_change_email(self, **kwargs: str | int) -> None:
        await self.send_verification_email(**kwargs, purpose="change")

    async def send_password_reset_email(self, **kwargs: str | int) -> None:
        content = _password_reset_content(
            self.settings,
            str(kwargs["name"]),
            str(kwargs["token"]),
            int(kwargs["expires_in_seconds"]),
        )
        await self._send(str(kwargs["recipient"]), "Reset your AXON password", content)

    async def send_password_changed_email(self, **kwargs: str | int) -> None:
        content = _password_changed_content(str(kwargs["name"]))
        await self._send(str(kwargs["recipient"]), "Your AXON password changed", content)


def _provider(settings: Settings) -> TransactionalEmailProvider:
    """Resolve the configured provider without exposing credentials."""
    provider = settings.transactional_email_provider.lower()
    if provider == "local":
        return LocalTransactionalEmailProvider(settings)
    if provider == "mock":
        return MockTransactionalEmailProvider(settings)
    if provider == "resend":
        return ResendTransactionalEmailProvider(settings)
    if provider == "brevo":
        return BrevoTransactionalEmailProvider(settings)
    raise EmailDeliveryError("Transactional email provider is not supported")


async def send_verification_email(
    *,
    settings: Settings,
    recipient: str,
    administrator_name: str,
    organization_name: str,
    verification_token: str,
    expires_in_seconds: int,
    purpose: EmailPurpose = "registration",
) -> None:
    """Deliver a verification email through the configured provider."""
    await _provider(settings).send_verification_email(
        recipient=recipient,
        administrator_name=administrator_name,
        organization_name=organization_name,
        verification_token=verification_token,
        expires_in_seconds=expires_in_seconds,
        purpose=purpose,
    )


async def send_current_email_verification_email(
    *,
    settings: Settings,
    recipient: str,
    administrator_name: str,
    organization_name: str,
    verification_token: str,
    expires_in_seconds: int,
) -> None:
    """Deliver a current-email verification link to the dedicated route."""
    await send_verification_email(
        settings=settings,
        recipient=recipient,
        administrator_name=administrator_name,
        organization_name=organization_name,
        verification_token=verification_token,
        expires_in_seconds=expires_in_seconds,
        purpose="current",
    )


async def send_email_change_email(
    *,
    settings: Settings,
    recipient: str,
    administrator_name: str,
    organization_name: str,
    verification_token: str,
    expires_in_seconds: int,
) -> None:
    """Deliver an email-change confirmation through the configured provider."""
    await _provider(settings).send_email_change_email(
        recipient=recipient,
        administrator_name=administrator_name,
        organization_name=organization_name,
        verification_token=verification_token,
        expires_in_seconds=expires_in_seconds,
    )


async def send_password_reset_email(
    *, settings: Settings, recipient: str, name: str, token: str
) -> None:
    """Send one dedicated password-reset email through the configured adapter."""
    await _provider(settings).send_password_reset_email(
        recipient=recipient,
        name=name,
        token=token,
        expires_in_seconds=settings.password_reset_token_expire_seconds,
    )


async def send_password_changed_email(
    *, settings: Settings, recipient: str, name: str, event_id: str
) -> None:
    """Send a post-commit security notice; callers must tolerate delivery failure."""
    await _provider(settings).send_password_changed_email(
        recipient=recipient, name=name, event_id=event_id
    )
