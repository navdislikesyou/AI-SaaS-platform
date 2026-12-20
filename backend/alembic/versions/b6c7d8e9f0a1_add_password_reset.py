"""Add purpose-isolated password reset tokens and persistent rate-limit buckets."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b6c7d8e9f0a1"
down_revision: str | None = "a5b6c7d8e9f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create additive reset state without changing existing tables."""
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("email_snapshot", sa.String(191), nullable=False),
        sa.Column("token_version_snapshot", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("purpose = 'password_reset'", name="ck_password_reset_purpose"),
    )
    op.create_index(
        "ix_password_reset_user_created", "password_reset_tokens", ["user_id", "created_at"]
    )
    op.create_table(
        "password_reset_rate_limits",
        sa.Column("bucket_key", sa.String(64), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_password_reset_rate_expires", "password_reset_rate_limits", ["expires_at"])


def downgrade() -> None:
    """Remove only Phase 3C reset state."""
    op.drop_index("ix_password_reset_rate_expires", table_name="password_reset_rate_limits")
    op.drop_table("password_reset_rate_limits")
    op.drop_index("ix_password_reset_user_created", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
