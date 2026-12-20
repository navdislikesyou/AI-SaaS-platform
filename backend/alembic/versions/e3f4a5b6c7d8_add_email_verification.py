"""Add email verification state and single-use token storage."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3f4a5b6c7d8"
down_revision: Union[str, Sequence[str], None] = "d2e3f4a5b6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add backwards-compatible verification columns and token table."""
    inspector = sa.inspect(op.get_bind())
    user_columns = {column["name"] for column in inspector.get_columns("users")}

    if "email_verification_required" not in user_columns:
        op.add_column(
            "users",
            sa.Column(
                "email_verification_required",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )
    if "email_verified_at" not in user_columns:
        op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))

    if "email_verification_tokens" not in inspector.get_table_names():
        op.create_table(
            "email_verification_tokens",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("email", sa.String(length=191), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("purpose", sa.String(length=40), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash"),
        )
        op.create_index(
            "ix_email_verification_tokens_user_id",
            "email_verification_tokens",
            ["user_id"],
        )
        op.create_index(
            "ix_email_verification_tokens_token_hash",
            "email_verification_tokens",
            ["token_hash"],
            unique=True,
        )
        op.create_index(
            "ix_email_verification_tokens_user_purpose",
            "email_verification_tokens",
            ["user_id", "purpose"],
        )


def downgrade() -> None:
    """Remove email verification storage."""
    inspector = sa.inspect(op.get_bind())
    if "email_verification_tokens" in inspector.get_table_names():
        op.drop_index(
            "ix_email_verification_tokens_user_purpose",
            table_name="email_verification_tokens",
        )
        op.drop_index(
            "ix_email_verification_tokens_token_hash",
            table_name="email_verification_tokens",
        )
        op.drop_index(
            "ix_email_verification_tokens_user_id",
            table_name="email_verification_tokens",
        )
        op.drop_table("email_verification_tokens")

    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "email_verified_at" in user_columns:
        op.drop_column("users", "email_verified_at")
    if "email_verification_required" in user_columns:
        op.drop_column("users", "email_verification_required")
