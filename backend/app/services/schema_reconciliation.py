"""Safely reconcile legacy SQLite schemas with the Alembic migration head."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine

from app.models import Base

EXPECTED_HEAD = "e3f4a5b6c7d8"
SUPPORTED_START = "96fc4d86d6e6"
PENDING_REVISIONS = ("c1a2b3d4e5f6", "d2e3f4a5b6c7", EXPECTED_HEAD)


class SchemaReconciliationError(RuntimeError):
    """Indicate an unsafe or incompatible database schema."""


def _connect(path: Path) -> sqlite3.Connection:
    """Open the explicitly supplied SQLite database path."""
    if not path.is_file():
        raise SchemaReconciliationError(f"Database does not exist: {path}")
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def _revision(connection: sqlite3.Connection) -> str:
    """Read the single recorded Alembic revision."""
    try:
        rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    except sqlite3.Error as exc:
        raise SchemaReconciliationError("Database has no Alembic revision table") from exc
    if len(rows) != 1:
        raise SchemaReconciliationError("Database must have exactly one Alembic revision")
    return str(rows[0][0])


def _validate_table(connection: sqlite3.Connection, table_name: str) -> None:
    """Validate an existing table against SQLAlchemy metadata without reading rows."""
    expected = Base.metadata.tables.get(table_name)
    if expected is None:
        raise SchemaReconciliationError(f"No canonical definition exists for {table_name}")
    actual = {row[1]: row for row in connection.execute(f'PRAGMA table_info("{table_name}")')}
    for column in expected.columns:
        if column.name not in actual:
            continue
        nullable = actual[column.name][3] == 0
        if nullable != bool(column.nullable):
            raise SchemaReconciliationError(
                f"Incompatible nullability for {table_name}.{column.name}"
            )


def _missing_structures(connection: sqlite3.Connection) -> list[str]:
    """Return safe, non-destructive schema repairs needed by the canonical model."""
    existing_tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    repairs: list[str] = []
    for table_name in ("email_sends", "meetings", "meeting_attendees", "meeting_reminders"):
        if table_name not in existing_tables:
            repairs.append(f"create table {table_name}")
    user_columns = {row[1] for row in connection.execute('PRAGMA table_info("users")')}
    if "email_verification_required" not in user_columns:
        repairs.append("add users.email_verification_required")
    if "email_verified_at" not in user_columns:
        repairs.append("add users.email_verified_at")
    return repairs


def _validate_revision_schema(connection: sqlite3.Connection, revision: str) -> None:
    """Validate the schema operations represented by one pending revision."""
    tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if revision == "c1a2b3d4e5f6" and "email_sends" not in tables:
        raise SchemaReconciliationError("c1a2b3d4e5f6 is not satisfied: email_sends is missing")
    if (
        revision == "d2e3f4a5b6c7"
        and not {
            "meetings",
            "meeting_attendees",
            "meeting_reminders",
        }
        <= tables
    ):
        raise SchemaReconciliationError("d2e3f4a5b6c7 is not satisfied: meeting tables are missing")
    if revision == EXPECTED_HEAD:
        columns = {row[1] for row in connection.execute('PRAGMA table_info("users")')}
        if not {"email_verification_required", "email_verified_at"} <= columns:
            raise SchemaReconciliationError(
                "e3f4a5b6c7d8 is not satisfied: user columns are missing"
            )


def _create_missing_tables(path: Path, repairs: list[str]) -> None:
    """Create only canonical tables identified as absent."""
    names = {
        item.removeprefix("create table ") for item in repairs if item.startswith("create table ")
    }
    if not names:
        return
    engine = create_engine(f"sqlite:///{path}")
    try:
        for name in names:
            table = Base.metadata.tables.get(name)
            if table is None:
                raise SchemaReconciliationError(f"No canonical definition exists for {name}")
            table.create(engine, checkfirst=True)
    finally:
        engine.dispose()


def reconcile_database(database_path: str | Path, *, dry_run: bool = False) -> list[str]:
    """Validate and reconcile one explicitly supplied legacy SQLite database.

    Args:
        database_path: SQLite file to inspect or reconcile.
        dry_run: Report repairs without changing the database.

    Returns:
        Descriptions of repairs performed or proposed.
    """
    path = Path(database_path).resolve()
    connection = _connect(path)
    try:
        revision = _revision(connection)
        if revision == EXPECTED_HEAD:
            return []
        if revision != SUPPORTED_START:
            raise SchemaReconciliationError(f"Unexpected Alembic revision: {revision}")
        for table_name in ("organizations", "users", "refresh_tokens"):
            if not connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
            ).fetchone():
                raise SchemaReconciliationError(f"Required table is missing: {table_name}")
            _validate_table(connection, table_name)
        repairs = _missing_structures(connection)
        if dry_run or not repairs:
            return repairs
        connection.commit()
        _create_missing_tables(path, repairs)
        for column_sql in (
            "ALTER TABLE users ADD COLUMN email_verification_required BOOLEAN NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN email_verified_at DATETIME",
        ):
            try:
                connection.execute(column_sql)
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise SchemaReconciliationError("Could not add verification column") from exc
        for pending_revision in PENDING_REVISIONS:
            _validate_revision_schema(connection, pending_revision)
            connection.execute("UPDATE alembic_version SET version_num = ?", (pending_revision,))
        connection.commit()
        return repairs
    finally:
        connection.close()


def main() -> None:
    """Run the guarded reconciliation command-line utility."""
    parser = argparse.ArgumentParser()
    parser.add_argument("database_path", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    for repair in reconcile_database(args.database_path, dry_run=args.dry_run):
        print(("would " if args.dry_run else "applied ") + repair)


if __name__ == "__main__":
    main()
