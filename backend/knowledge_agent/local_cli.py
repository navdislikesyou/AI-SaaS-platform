"""Validate inputs for the standalone Knowledge Agent development tools."""

from __future__ import annotations

from argparse import ArgumentParser, ArgumentTypeError
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID


def _organization_id(value: str) -> str:
    try:
        organization = UUID(value.strip())
    except ValueError:
        raise ArgumentTypeError("organization ID must be a UUID") from None
    if organization.int == 0:
        raise ArgumentTypeError("organization ID must not be the nil UUID")
    return str(organization)


def parse_local_arguments(
    description: str, argv: Sequence[str] | None = None
) -> tuple[Path, dict[str, str]]:
    """Return a local document and an explicit tenant scope for a disposable index."""
    parser = ArgumentParser(description=description)
    parser.add_argument("--organization-id", type=_organization_id, required=True)
    parser.add_argument("--document", type=Path, required=True, help="Local document to index")
    args = parser.parse_args(argv)
    if not args.document.is_file():
        parser.error("--document must name an existing file")
    return args.document, {"organization_id": args.organization_id}
