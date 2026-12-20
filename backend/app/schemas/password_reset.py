"""Public password-recovery request and response contracts."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.organizations import OrganizationRegistrationRequest


class ForgotPasswordRequest(BaseModel):
    """Accept an email address without revealing account eligibility."""

    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=191)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize the address using the registration email policy."""
        return OrganizationRegistrationRequest.normalize_email(value)


class NewPasswordRequest(BaseModel):
    """Validate a replacement password using registration's strength policy."""

    model_config = ConfigDict(extra="forbid")
    new_password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_strength(cls, value: str) -> str:
        """Enforce the existing uppercase, lowercase, digit and symbol policy."""
        return OrganizationRegistrationRequest.validate_password_strength(value)

    @model_validator(mode="after")
    def passwords_match(self) -> NewPasswordRequest:
        """Require matching password confirmation."""
        if self.new_password != self.confirm_password:
            raise ValueError("new_password and confirm_password must match")
        return self


class ResetPasswordRequest(NewPasswordRequest):
    """Redeem a password recovery token."""

    token: str = Field(min_length=32, max_length=256)


class ChangePasswordRequest(NewPasswordRequest):
    """Change credentials after reauthenticating with the current password."""

    current_password: str = Field(min_length=1, max_length=128)


class PasswordRecoveryAccepted(BaseModel):
    """Expose only a static cooldown, never account eligibility."""

    cooldown_seconds: int


class PasswordResetResult(BaseModel):
    """Return a token-free success response."""

    success: bool = True
