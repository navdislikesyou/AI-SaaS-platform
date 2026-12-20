"""Centralized application configuration.

All environment-specific values are read here so that no other module
reads ``os.environ`` directly. Settings are loaded from environment
variables and, when present, a local ``.env`` file.
"""

from __future__ import annotations

from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    """Application settings resolved from the environment.

    Attributes:
        app_name: Human-readable application name.
        app_version: Semantic version of the deployed backend.
        environment: Deployment environment.
        debug: Enables verbose errors. Must stay false in production.
        api_v1_prefix: Mount prefix for the version 1 API.
        host: Interface the server binds to.
        port: Port the server binds to.
        cors_origins: Origins allowed to call the API from a browser.
        log_level: Root log level name.
        log_format: ``console`` for local development, ``json`` for shipping.
        log_request_body: Whether to log request bodies. Off by default
            because bodies can contain user data.
        knowledge_agent_enabled: Whether to attempt constructing the Knowledge
            Agent at startup. A construction failure degrades it to unavailable
            rather than blocking startup.
        automation_agent_enabled: Whether to attempt constructing the Automation
            Agent at startup, with the same failure behaviour.
        performance_agent_enabled: Whether the Performance Analyzer is listed as
            available in the agent catalog. It does not gate the job API: jobs
            run whether or not this flag is set.
        knowledge_chroma_path: Directory backing the Knowledge Agent vector
            store. Relative paths resolve from the backend directory.
        knowledge_embedding_model: HuggingFace embedding model identifier.
        knowledge_upload_dir: Directory holding documents uploaded through the
            Knowledge document API. Relative paths resolve from the backend
            directory. Local disk is a development-MVP choice; a deployment
            needs persistent, shared storage.
        knowledge_upload_manifest_path: JSON manifest recording the metadata of
            each uploaded document. Holds no document contents and no vectors.
        knowledge_max_upload_bytes: Largest accepted upload, enforced while
            streaming so an oversized file is never fully buffered.
        automation_upload_dir: Directory holding employee directories uploaded
            through the Automation directory API. Relative paths resolve from
            the backend directory. Local disk is a development-MVP choice, for
            the same reasons as the Knowledge upload directory.
        automation_upload_manifest_path: JSON manifest recording the metadata of
            each uploaded employee directory. Holds no employee records; those
            live in the upload directory.
        automation_max_upload_bytes: Largest accepted employee directory upload.
            These are small text files, so the limit is far lower than the
            Knowledge document limit.
        automation_max_directory_employees: Largest accepted employee count in
            one directory. Bounds the work a single draft can do and the memory
            one request may use.
        performance_upload_dir: Directory holding datasets uploaded through the
            Performance dataset API. Relative paths resolve from the backend
            directory. Local disk is a development-MVP choice, for the same
            reasons as the Knowledge upload directory: uploaded datasets are not
            shared between instances and a deployment needs persistent, shared
            storage.
        performance_upload_manifest_path: JSON manifest recording the metadata of
            each uploaded dataset. Holds no dataset contents.
        performance_max_upload_bytes: Largest accepted dataset upload, enforced
            while streaming so an oversized file is never fully buffered. Matches
            the Knowledge limit rather than the Automation one: the Performance
            Analyzer loads a dataset into a DataFrame in memory, so the limit is
            about parser memory, not about the file being large.
        performance_sample_dataset_path: Backend-relative path of the dataset
            shipped with the Performance Analyzer, exposed to clients under the
            reserved id ``sample``. This is the one dataset a browser client can
            reach without uploading anything, and it is resolved here on the
            server so no client ever supplies a filesystem path.
        DATABASE_URL: Connection string for the application database.
            SQLite ``sqlite:///./app.db`` for local development; configurable
            to ``postgresql://user:password@host:port/db`` for production.
            Read at application startup to initialise Alembic and the
            async session factory.
        jwt_access_token_expire_minutes: Lifetime of an access token, in
            minutes. The expiry is written into the token as the ``exp``
            claim and enforced when the token is verified, so a token that
            was copied out of the browser stops working after this long even
            if it was never revoked. The refresh token is the long-lived
            credential that renews it.
        ollama_base_url: Base URL of the local Ollama server.
        ollama_model: Ollama model tag used for generation.
        knowledge_agent_timeout_seconds: Wall-clock budget for one Knowledge
            Agent operation. Sized for CPU-bound generation plus embedding.
        automation_agent_timeout_seconds: Wall-clock budget for one Automation
            Agent operation.
        performance_agent_timeout_seconds: Reserved. Not currently read by any
            code: the job runner enforces no time limit, so a Performance job
            runs until it completes or fails and never returns 504.
        agent_max_concurrency: Upper bound on agent operations executing at
            once, across all agents. Real agents are CPU-bound, so this is
            deliberately far below anyio's default thread limiter of 40.
        google_oauth_enabled: Master switch for the Employee Insights Gmail
            connection. Off by default so an deployment without Google
            credentials never advertises the feature.
        google_client_id: OAuth client identifier from Google Cloud Console.
        google_client_secret: OAuth client secret from Google Cloud Console.
        google_token_encryption_key: Passphrase used to encrypt the stored
            Gmail credentials at rest. Derived into a Fernet key with SHA-256.
            Without it the connection routes report 503 rather than storing a
            refresh token in plaintext.
        google_redirect_uri: Redirect URI registered on the OAuth client. Must
            match exactly, including the path, or Google rejects the flow.
        frontend_base_url: Origin the callback redirects back to once consent
            finishes.
        gmail_readonly_scope: The single Gmail scope requested. Read-only, so
            the application can never send, modify, or delete mail.
        gmail_sync_default_query: Gmail search query applied when a sync
            request omits one. Overridable per request.
        gmail_sync_max_results: Largest ``max_results`` a sync may request.
        google_oauth_state_ttl_seconds: Lifetime of a pending OAuth state
            before it expires and can no longer be exchanged.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AI SaaS Platform API"
    app_version: str = "0.1.0"
    environment: Environment = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    host: str = "127.0.0.1"
    port: int = 8000

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    log_level: str = "INFO"
    log_format: Literal["console", "json"] = "console"
    log_request_body: bool = False

    knowledge_agent_enabled: bool = False
    automation_agent_enabled: bool = False
    performance_agent_enabled: bool = False
    employee_insights_agent_enabled: bool = False

    #: Public organization registration is opt-in and remains disabled by default.
    organization_registration_enabled: bool = False
    email_verification_enabled: bool = False
    email_change_enabled: bool = False
    password_reset_enabled: bool = False
    password_reset_token_expire_seconds: int = Field(default=1800, gt=0, le=86400)
    password_reset_resend_cooldown_seconds: int = Field(default=60, ge=0, le=3600)
    password_reset_rate_window_seconds: int = Field(default=3600, gt=0, le=86400)
    password_reset_account_limit: int = Field(default=5, gt=0, le=100)
    password_reset_client_limit: int = Field(default=30, gt=0, le=1000)
    password_reset_trusted_proxy_ips: list[str] = Field(default_factory=list)
    email_change_resend_cooldown_seconds: int = Field(default=300, ge=0)
    email_verification_token_expire_seconds: int = Field(default=86_400, gt=0)
    email_verification_resend_cooldown_seconds: int = Field(default=300, ge=0)
    email_verification_url: str = "http://localhost:5173/verify-email"
    transactional_email_provider: str = "local"
    transactional_email_from: str = ""
    transactional_email_timeout_seconds: float = Field(default=10.0, gt=0)
    resend_api_key: str = ""
    brevo_api_key: str = ""
    brevo_sender_email: str = ""
    brevo_sender_name: str = "AXON"
    local_email_capture_path: Path | None = None

    knowledge_chroma_path: Path = Path("knowledge_agent/data/chroma_db")
    knowledge_embedding_model: str = "BAAI/bge-base-en-v1.5"

    knowledge_upload_dir: Path = Path("uploads/knowledge")
    knowledge_upload_manifest_path: Path = Path("uploads/knowledge/documents.json")
    knowledge_max_upload_bytes: int = 25 * 1024 * 1024

    automation_upload_dir: Path = Path("uploads/automation")
    automation_upload_manifest_path: Path = Path("uploads/automation/directories.json")
    automation_max_upload_bytes: int = 2 * 1024 * 1024
    automation_max_directory_employees: int = 5000

    performance_upload_dir: Path = Path("uploads/performance")
    performance_upload_manifest_path: Path = Path("uploads/performance/datasets.json")
    performance_max_upload_bytes: int = 25 * 1024 * 1024
    performance_sample_dataset_path: Path = Path(
        "performance_agent/data/Financials_standardized.csv"
    )

    database_url: str = "sqlite:///./app.db"
    jwt_secret_key: str = ""
    jwt_access_token_expire_minutes: int = Field(default=15, gt=0)
    samesite: Literal["lax", "strict", "none"] = "lax"
    trusted_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    @field_validator("password_reset_trusted_proxy_ips")
    @classmethod
    def _validate_reset_proxy_ips(cls, value: list[str]) -> list[str]:
        """Require literal proxy IPs, never arbitrary forwarded hostnames."""
        for address in value:
            ip_address(address)
        return value

    @model_validator(mode="after")
    def _validate_jwt_secret(self) -> Settings:
        if self.is_production and not self.jwt_secret_key:
            raise ValueError("JWT_SECRET_KEY must be set when ENVIRONMENT=production.")
        if self.password_reset_enabled and not self.jwt_secret_key:
            raise ValueError("JWT_SECRET_KEY must be set when PASSWORD_RESET_ENABLED=true.")
        if self.password_reset_enabled:
            frontend_url = urlsplit(self.email_verification_url)
            if not frontend_url.netloc or frontend_url.scheme not in {"http", "https"}:
                raise ValueError("EMAIL_VERIFICATION_URL must have an HTTP(S) frontend origin.")
            if self.is_production and frontend_url.scheme != "https":
                raise ValueError("EMAIL_VERIFICATION_URL must use HTTPS in production.")
            if self.is_production and self.transactional_email_provider not in {"resend", "brevo"}:
                raise ValueError("Password recovery requires Resend or Brevo in production.")
        if (
            self.is_production
            and (self.email_verification_enabled or self.password_reset_enabled)
            and self.transactional_email_provider == "local"
        ):
            raise ValueError(
                "A non-local transactional email provider is required for production "
                "email verification."
            )
        if self.transactional_email_provider == "resend" and (
            not self.resend_api_key or not self.transactional_email_from
        ):
            raise ValueError(
                "RESEND_API_KEY and TRANSACTIONAL_EMAIL_FROM must be set "
                "when TRANSACTIONAL_EMAIL_PROVIDER=resend."
            )
        if self.transactional_email_provider == "brevo" and (
            not self.brevo_api_key
            or not self.brevo_sender_email
            or "@" not in self.brevo_sender_email
        ):
            raise ValueError(
                "BREVO_API_KEY and BREVO_SENDER_EMAIL must be set when "
                "TRANSACTIONAL_EMAIL_PROVIDER=brevo."
            )
        return self

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    knowledge_agent_timeout_seconds: float = 300.0
    automation_agent_timeout_seconds: float = 180.0
    performance_agent_timeout_seconds: float = 600.0
    employee_insights_agent_timeout_seconds: float = 180.0

    agent_max_concurrency: int = 4

    # ---- Google OAuth (Employee Insights Gmail connection) ----
    google_oauth_enabled: bool = False
    google_client_id: str = ""
    google_client_secret: str = ""
    #: Passphrase the stored Gmail credentials are encrypted with. Derived into
    #: a Fernet key with SHA-256, so any non-empty value works. Rotating it
    #: invalidates every stored connection and forces a reconnect.
    google_token_encryption_key: str = ""
    #: Must match a redirect URI registered on the OAuth client exactly,
    #: including the path.
    google_redirect_uri: str = "http://localhost:8000/api/v1/google/oauth/callback"
    #: Origin the OAuth callback redirects back to after consent.
    frontend_base_url: str = "http://localhost:5173"
    gmail_readonly_scope: str = "https://www.googleapis.com/auth/gmail.readonly"
    gmail_send_scope: str = "https://www.googleapis.com/auth/gmail.send"
    #: Upper bound on the number of recipients a single send_email call may address.
    gmail_send_max_recipients: int = Field(default=50, gt=0, le=500)
    #: Upper bound on the HTML body size (bytes) a single send_email call may carry.
    gmail_send_max_html_bytes: int = Field(default=500_000, gt=0, le=2_000_000)
    #: Used when a sync request omits ``query``. Overridable per request.
    gmail_sync_default_query: str = "newer_than:30d -in:spam -in:trash"
    #: Upper bound a client may request in one sync. Bounds the work a single
    #: operation can do, matching the Automation directory and upload limits.
    gmail_sync_max_results: int = Field(default=100, gt=0, le=500)
    #: How long a pending OAuth state survives before it expires.
    google_oauth_state_ttl_seconds: int = Field(default=600, gt=0)

    @property
    def google_oauth_configured(self) -> bool:
        """Report whether Google OAuth can serve a request.

        Returns:
            True when the feature is enabled and every credential it needs is
            present. Missing anything degrades the routes to 503 rather than
            failing at import time.
        """
        return bool(
            self.google_oauth_enabled
            and self.google_client_id
            and self.google_client_secret
            and self.google_token_encryption_key
        )

    @property
    def backend_dir(self) -> Path:
        """Return the backend package directory.

        Agent paths are stored relative to this directory so that they do not
        depend on the process working directory.

        Returns:
            The directory containing app/ and the agent packages.
        """
        return Path(__file__).resolve().parents[2]

    @property
    def resolved_knowledge_chroma_path(self) -> Path:
        """Return the Knowledge Agent vector store directory.

        Returns:
            An absolute path to the Chroma persistence directory.
        """
        path = self.knowledge_chroma_path
        return path if path.is_absolute() else self.backend_dir / path

    def resolve_upload_path(self, path: Path) -> Path:
        """Resolve a configured path against the backend directory.

        Args:
            path: A configured path, absolute or backend-relative.

        Returns:
            An absolute path that does not depend on the process working
            directory.
        """
        return path if path.is_absolute() else self.backend_dir / path

    @property
    def resolved_knowledge_upload_dir(self) -> Path:
        """Return the directory that stores uploaded knowledge documents.

        Returns:
            An absolute path to the upload directory.
        """
        return self.resolve_upload_path(self.knowledge_upload_dir)

    @property
    def resolved_knowledge_upload_manifest_path(self) -> Path:
        """Return the document manifest file path.

        Returns:
            An absolute path to the JSON manifest.
        """
        return self.resolve_upload_path(self.knowledge_upload_manifest_path)

    @property
    def resolved_automation_upload_dir(self) -> Path:
        """Return the directory that stores uploaded employee directories.

        Returns:
            An absolute path to the upload directory.
        """
        return self.resolve_upload_path(self.automation_upload_dir)

    @property
    def resolved_automation_upload_manifest_path(self) -> Path:
        """Return the employee directory manifest file path.

        Returns:
            An absolute path to the JSON manifest.
        """
        return self.resolve_upload_path(self.automation_upload_manifest_path)

    @property
    def resolved_performance_upload_dir(self) -> Path:
        """Return the directory that stores uploaded performance datasets.

        Returns:
            An absolute path to the upload directory.
        """
        return self.resolve_upload_path(self.performance_upload_dir)

    @property
    def resolved_performance_upload_manifest_path(self) -> Path:
        """Return the performance dataset manifest file path.

        Returns:
            An absolute path to the JSON manifest.
        """
        return self.resolve_upload_path(self.performance_upload_manifest_path)

    @property
    def resolved_performance_sample_dataset_path(self) -> Path:
        """Return the packaged sample dataset path.

        Returns:
            An absolute path to the CSV shipped inside the agent package.
        """
        return self.resolve_upload_path(self.performance_sample_dataset_path)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Allow comma-separated origins in addition to a JSON list.

        Args:
            value: Raw value from the environment.

        Returns:
            Parsed origin list, or the original value when already a list.
        """
        if isinstance(value, str) and not value.strip().startswith("["):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        """Uppercase the log level name.

        Args:
            value: Raw level string.

        Returns:
            Uppercased level name.
        """
        return value.upper()

    @property
    def is_production(self) -> bool:
        """Report whether the app is running in production.

        Returns:
            True when the environment is production.
        """
        return self.environment == "production"

    @property
    def wildcard_cors_enabled(self) -> bool:
        """Report whether any CORS origin is a wildcard.

        Returns:
            True when ``*`` appears in the configured origins.
        """
        return "*" in self.cors_origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached settings instance.

    Returns:
        The process-wide Settings object.
    """
    return Settings()
