"""Email verification request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class VerifyEmailRequest(BaseModel):
    """Accept one opaque email verification token."""

    token: str = Field(min_length=32, max_length=256)


class ResendVerificationRequest(BaseModel):
    """Accept an email address for a non-enumerating resend request."""

    email: str = Field(min_length=3, max_length=191)


class VerificationAccepted(BaseModel):
    """Return a deliberately non-enumerating resend result."""

    accepted: bool = True
    cooldown_seconds: int = 300


class VerificationResult(BaseModel):
    """Return the result of a successful verification."""

    verified: bool = True
