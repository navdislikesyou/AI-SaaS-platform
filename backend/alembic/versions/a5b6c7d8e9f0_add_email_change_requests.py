"""Add account email-change request state."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a5b6c7d8e9f0"
down_revision: str | None = "f4a5b6c7d8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the additive email-change request table."""
    op.create_table(
        "email_change_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="SET NULL")
        ),
        sa.Column("current_email", sa.String(191), nullable=False),
        sa.Column("requested_email", sa.String(191), nullable=False),
        sa.Column("new_token_hash", sa.String(64), nullable=False),
        sa.Column("old_token_hash", sa.String(64)),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("old_confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("new_confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("password_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("last_resend_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'cancelled', 'expired')",
            name="ck_email_change_status",
        ),
        sa.UniqueConstraint("new_token_hash", name="uq_email_change_new_token_hash"),
        sa.UniqueConstraint("old_token_hash", name="uq_email_change_old_token_hash"),
    )
    op.create_index("ix_email_change_user_status", "email_change_requests", ["user_id", "status"])
    op.create_index("ix_email_change_requested_email", "email_change_requests", ["requested_email"])


def downgrade() -> None:
    """Remove email-change request state."""
    op.drop_index("ix_email_change_requested_email", table_name="email_change_requests")
    op.drop_index("ix_email_change_user_status", table_name="email_change_requests")
    op.drop_table("email_change_requests")
