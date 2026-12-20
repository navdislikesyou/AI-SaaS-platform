"""Domain exceptions and centralized FastAPI exception handlers.

Every error raised anywhere in the application should be an :class:`AppError`
subclass so that a single handler can render a consistent response envelope.
Stack traces are logged server-side and never returned to clients.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for all expected application errors.

    Attributes:
        message: Human-readable, safe-to-return description.
        details: Optional structured context for the client.
        status_code: HTTP status code this error maps to.
        error_code: Stable machine-readable error identifier.
    """

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        details: Any | None = None,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        """Initialize the error.

        Args:
            message: Human-readable description.
            details: Optional structured detail payload.
            status_code: Override for the default status code.
            error_code: Override for the default error code.
        """
        super().__init__(message)
        self.message = message
        self.details = details
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code


class ValidationFailedError(AppError):
    """Raised when a request payload fails validation."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    error_code = "VALIDATION_ERROR"


class OrganizationRegistrationDisabledError(AppError):
    """Raised when public organization registration is disabled."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "REGISTRATION_NOT_FOUND"
    DEFAULT_MESSAGE = "Organization registration is not available."

    def __init__(self) -> None:
        """Initialize the safe disabled-registration response."""
        super().__init__(self.DEFAULT_MESSAGE)


class RegistrationConflictError(AppError):
    """Raised when a registration identity is already in use."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "REGISTRATION_CONFLICT"


class UnknownAgentError(AppError):
    """Raised when a requested agent name is not registered."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "AGENT_NOT_FOUND"


class UnknownOperationError(AppError):
    """Raised when an agent does not advertise the requested operation."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "OPERATION_NOT_FOUND"


class AgentUnavailableError(AppError):
    """Raised when an agent is registered but its implementation is absent.

    This is the expected state for every agent until the real implementations
    are integrated. It maps to 503 rather than 500 because retrying later may
    succeed.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "AGENT_UNAVAILABLE"


class AgentExecutionError(AppError):
    """Raised when a connected agent fails while handling a request."""

    status_code = status.HTTP_502_BAD_GATEWAY
    error_code = "AGENT_EXECUTION_FAILED"


class AgentTimeoutError(AppError):
    """Raised when an agent exceeds its allowed execution time."""

    status_code = status.HTTP_504_GATEWAY_TIMEOUT
    error_code = "AGENT_TIMEOUT"


class FeedbackPersistenceError(AppError):
    """Raised when analyzed feedback cannot be committed to persistent storage."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "FEEDBACK_PERSISTENCE_FAILED"


class JobNotFoundError(AppError):
    """Raised when a requested background job does not exist.

    Covers both a job id that was never issued and one belonging to a job
    dropped by a process restart, which is indistinguishable to a client while
    the in-memory store is process-local.
    """

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "JOB_NOT_FOUND"


class DirectoryNotFoundError(AppError):
    """Raised when an uploaded employee directory cannot be used.

    Covers a directory id that was never issued and one whose stored file is
    gone. The two are deliberately indistinguishable to a client: telling them
    apart would confirm whether a given identifier ever existed, which is a small
    amount of information about a roster nobody is authorized to see.
    """

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "DIRECTORY_NOT_FOUND"


class DatasetNotFoundError(AppError):
    """Raised when an uploaded performance dataset cannot be used.

    Covers a dataset id that was never issued, one whose stored file is gone, and
    one that is not the reserved ``sample`` id. The cases are deliberately
    indistinguishable to a client: the distinction would confirm whether a given
    identifier ever existed, and would turn this endpoint into a probe for server
    file layout.

    A caller must never fall back to another dataset after catching this. A
    fallback would analyse a different file than the one that was selected while
    reporting success.
    """

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "DATASET_NOT_FOUND"


class InvalidCredentialsError(AppError):
    """Raised when login credentials are invalid.

    Maps to 401 Unauthorized. Error messages do not confirm whether the email
    exists, to prevent user enumeration attacks.
    """

    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "INVALID_CREDENTIALS"

    #: The message is fixed. It must not reveal whether the email exists, so
    #: a caller cannot change it into an enumeration oracle.
    DEFAULT_MESSAGE = "Invalid email or password."

    def __init__(
        self,
        message: str | None = None,
        details: Any | None = None,
    ) -> None:
        """Initialize the error.

        Args:
            message: Human-readable description. Defaults to a message that
                does not reveal whether the account exists.
            details: Optional structured detail payload.
        """
        super().__init__(message or self.DEFAULT_MESSAGE, details)


class EmailVerificationRequiredError(AppError):
    """Raised after valid credentials for an enrolled pending account."""

    status_code = status.HTTP_403_FORBIDDEN
    error_code = "EMAIL_VERIFICATION_REQUIRED"
    DEFAULT_MESSAGE = "Email verification is required before sign-in."

    def __init__(self) -> None:
        """Initialize the safe pending-verification response."""
        super().__init__(self.DEFAULT_MESSAGE)


class ForbiddenError(AppError):
    """Raised when an authenticated user lacks permission for the requested
    operation.

    Maps to 403 Forbidden.
    """

    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"


class GmailNotConnectedError(AppError):
    """Raised when an organization has no authorized Gmail mailbox.

    Maps to 409 Conflict rather than 403 or 422: the caller is permitted and
    the request is well formed, but a precondition the operation depends on --
    an existing connection -- is not satisfied. Reconnecting resolves it.
    """

    status_code = status.HTTP_409_CONFLICT
    error_code = "GMAIL_NOT_CONNECTED"

    #: The message is fixed. It must not reveal which mailboxes exist.
    DEFAULT_MESSAGE = "No Gmail mailbox is connected for this organization."


class GoogleOAuthNotConfiguredError(AppError):
    """Raised when the Google OAuth client credentials are absent.

    Maps to 503 Service Unavailable because retrying after an operator
    configures the credentials can succeed. A missing encryption key is
    reported the same way: the routes refuse to run rather than fall back to
    storing a refresh token in plaintext.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "GOOGLE_OAUTH_NOT_CONFIGURED"

    DEFAULT_MESSAGE = "Google sign-in is not configured for this deployment."


class GoogleTokenUnavailableError(AppError):
    """Raised when a stored Gmail credential cannot be decrypted.

    Maps to 503 Service Unavailable. The usual cause is a rotated or replaced
    ``GOOGLE_TOKEN_ENCRYPTION_KEY``; reconnecting the mailbox re-encrypts it
    under the current key. The underlying decryption error is logged
    server-side and never returned.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "GOOGLE_TOKEN_UNAVAILABLE"

    DEFAULT_MESSAGE = (
        "The stored Gmail credentials cannot be read with the current "
        "encryption key. Reconnect the mailbox."
    )


class GmailScopeMissingError(AppError):
    """Raised when a connected mailbox lacks a required Gmail scope."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "GMAIL_SCOPE_MISSING"

    DEFAULT_MESSAGE = (
        "The connected Gmail mailbox does not permit sending. Reconnect Gmail to grant send access."
    )


class EmailSendConflictError(AppError):
    """Raised when an idempotency key cannot be safely reused."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "EMAIL_SEND_CONFLICT"


class EmailSendUncertainError(EmailSendConflictError):
    """Raised when a send's outcome could not be established."""

    error_code = "EMAIL_SEND_UNCERTAIN"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the shared exception handlers to an application.

    Args:
        app: The FastAPI application to configure.
    """

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "app_error code=%s status=%s path=%s detail=%s",
            exc.error_code,
            exc.status_code,
            request.url.path,
            exc.message,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(request, exc.error_code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("validation_error path=%s count=%s", request.url.path, len(exc.errors()))
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_error_body(
                request,
                "VALIDATION_ERROR",
                "Request validation failed.",
                _safe_validation_details(exc.errors()),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(
                request,
                f"HTTP_{exc.status_code}",
                str(exc.detail),
                None,
            ),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception path=%s", request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_body(
                request,
                "INTERNAL_ERROR",
                "An unexpected server error occurred.",
                None,
            ),
        )


def _error_body(request: Request, code: str, message: str, details: Any | None) -> dict[str, Any]:
    """Build the standard error response payload.

    Args:
        request: The active request, used to read the correlation id.
        code: Machine-readable error code.
        message: Human-readable message safe for clients.
        details: Optional structured detail payload.

    Returns:
        A JSON-serializable error body.
    """
    from app.core.logging_config import get_request_id

    return {
        "success": False,
        "error": {"code": code, "message": message, "details": details},
        "request_id": get_request_id(),
    }


def _safe_validation_details(errors: Sequence[Any]) -> list[dict[str, Any]]:
    """Strip non-serializable values out of Pydantic validation errors.

    Args:
        errors: Raw error entries from Pydantic.

    Returns:
        Sanitized error entries containing only loc, msg, and type.
    """
    sanitized: list[dict[str, Any]] = []
    for error in errors:
        sanitized.append(
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
        )
    return sanitized
