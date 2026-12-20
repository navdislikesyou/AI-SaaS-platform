"""Schemas for organization onboarding."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class OrganizationRegistrationRequest(BaseModel):
    """Validate an organization and its initial administrator."""

    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(min_length=2, max_length=191)
    organization_slug: str = Field(min_length=2, max_length=63)
    admin_full_name: str = Field(min_length=1, max_length=191)
    admin_email: str = Field(min_length=3, max_length=191)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @field_validator("organization_name", "admin_full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Trim and reject blank names."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("organization_slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        """Normalize a slug and enforce the stable URL-safe format."""
        normalized = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", normalized):
            raise ValueError("must contain only lowercase letters, numbers, and hyphens")
        return normalized

    @field_validator("admin_email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize a registration email address."""
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("must be a valid email address")
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        """Require the password strength used by registration."""
        if not re.search(r"[A-Z]", value) or not re.search(r"[a-z]", value):
            raise ValueError("must contain uppercase and lowercase letters")
        if not re.search(r"\d", value) or not re.search(r"[^A-Za-z0-9]", value):
            raise ValueError("must contain a number and a special character")
        return value

    @model_validator(mode="after")
    def passwords_match(self) -> OrganizationRegistrationRequest:
        """Require confirmation of the password."""
        if self.password != self.confirm_password:
            raise ValueError("password and confirm_password must match")
        return self


class OrganizationRegistrationOrganization(BaseModel):
    """Safe organization data returned after registration."""

    id: str
    name: str
    slug: str
    is_active: bool


class OrganizationRegistrationAdministrator(BaseModel):
    """Safe initial administrator data returned after registration."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    role: str
    organization_id: str
    is_active: bool


class OrganizationRegistrationResponse(BaseModel):
    """Safe organization and administrator registration result."""

    organization: OrganizationRegistrationOrganization
    administrator: OrganizationRegistrationAdministrator
    verification_required: bool = False
    verification_email_status: Literal["not_required", "accepted", "failed"] = "not_required"
    verification_resend_cooldown_seconds: int = 0
