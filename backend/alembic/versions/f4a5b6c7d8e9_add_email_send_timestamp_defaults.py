"""Add database defaults for audited email-send timestamps."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f4a5b6c7d8e9"
down_revision: str | None = "e3f4a5b6c7d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _alter_timestamp_defaults(default: str | None) -> None:
    """Apply timestamp defaults while preserving rows and table constraints."""
    with op.batch_alter_table("email_sends", recreate="auto") as batch:
        batch.alter_column(
            "created_at",
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP") if default else None,
        )
        batch.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP") if default else None,
        )


def upgrade() -> None:
    """Add CURRENT_TIMESTAMP defaults used by the EmailSend model."""
    _alter_timestamp_defaults("CURRENT_TIMESTAMP")


def downgrade() -> None:
    """Remove the database defaults while preserving timestamp values."""
    _alter_timestamp_defaults(None)
