# AXON backend

FastAPI application for multi-tenant organization management, account security,
document Q&A, productivity workflows, meetings, performance analytics, and
employee insights. The [root README](../README.md) describes the product and
[frontend README](../frontend/README.md) describes the browser application.

## Setup and startup

Run from `backend/` with Python 3.12+:

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
# macOS/Linux: cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
# Set a private JWT_SECRET_KEY and verify DATABASE_URL before migrating.
alembic upgrade head
uvicorn app.main:app --reload --port 8000 --no-access-log
```

The default bind address is loopback. Open `http://127.0.0.1:8000/docs` for the
actual API contract or fetch `/openapi.json`. `/api/v1/health` reports liveness;
`/api/v1/ready` reports registry and agent readiness. The latter is not a
live check of every external service. Keep request URLs and bodies out of
access/proxy logs: the existing login form sends credentials as query parameters.

Startup checks that the database is at the sole Alembic head, currently
`b6c7d8e9f0a1`. It does not create missing tables or apply migrations.
See the [migration guide](alembic/README) for upgrade and verification details.

### First admin and feature flags

For self-service onboarding set `ORGANIZATION_REGISTRATION_ENABLED=true` and
frontend `VITE_ORGANIZATION_REGISTRATION_ENABLED=true`. To require verification
of newly registered administrators, set `EMAIL_VERIFICATION_ENABLED=true` and
configure a transactional provider and frontend URL. A verification delivery
failure does not roll back registration: the account stays pending, the response
reports dispatch status, and the user can request a resend. Enrolled pending
accounts remain blocked even if the global enrollment flag changes.

The local [bootstrap utility](bootstrap_admin.py) is an alternative to the
registration flow. Inspect its arguments with `python bootstrap_admin.py --help`
and use it only against a deliberately selected, migrated database. Its password
argument is visible to the shell/process; do not use a real production secret in
examples or command history. Bootstrap does not run email verification.

`EMAIL_CHANGE_ENABLED` gates starting an address change.
`PASSWORD_RESET_ENABLED` gates requesting and redeeming reset links; it requires a
JWT secret. These switches and registration/enrollment default to false in the
application. The [example backend configuration](.env.example) omits
`ORGANIZATION_REGISTRATION_ENABLED` and `EMPLOYEE_INSIGHTS_AGENT_ENABLED`;
both are valid settings that default to false. Authenticated change-password
is separate from password recovery.

## Architecture

| Location | Responsibility |
| --- | --- |
| [app/main.py](app/main.py), [app/core](app/core/) | Application factory, lifespan, versioned routing, CORS, session engine, request IDs, configuration, and error handling |
| [app/api](app/api/), [app/schemas](app/schemas/) | HTTP contracts, authenticated principals, role dependencies, and input validation |
| [app/models.py](app/models.py), [alembic](alembic/) | Organizations, users, refresh tokens, email verification/change/reset state, feedback, Gmail/OAuth state, email audits, and meetings/reminders |
| [app/agents](app/agents/), [app/services](app/services/) | Registry, adapters, orchestration, account and email workflows, uploads, jobs, and scheduling |
| [knowledge_agent](knowledge_agent/), [automation_agent](automation_agent/), [employee_insights](employee_insights/), [performance_agent](performance_agent/) | Agent implementations and analysis logic |

Synchronous agent routes delegate to the orchestrator, registry, and an
adapter. Blocking inference is offloaded to worker threads and bounded by
concurrency and timeout settings. A timed-out thread holds its slot until it
finishes. Routers and the orchestrator do not import implementation internals.
Performance instead dispatches through the job manager.

### Agents and optional dependencies

```bash
python -m pip install -r requirements.txt -r requirements-agents.txt
# Start Ollama separately, then pull the configured generation model:
ollama pull llama3.1:8b
```

| Agent | Operations and dependencies |
| --- | --- |
| Knowledge | `ingest_document`, `query`; PDF/DOCX/TXT loading and splitting, BGE embeddings by default, Chroma retrieval, Ollama generation. Set `KNOWLEDGE_AGENT_ENABLED`. |
| Automation | `draft_action`, `draft_html`; Ollama and the authenticated organization's employee roster. Its backend adapter separately supports privileged `send_email`. Set `AUTOMATION_AGENT_ENABLED`. |
| Employee Insights | `extract_feedback`, `employee_summary`, `sync_gmail` plus feedback and summary routes; sentiment inference uses RoBERTa and loads lazily. Set `EMPLOYEE_INSIGHTS_AGENT_ENABLED`; Gmail sync additionally needs OAuth. |
| Performance | CSV/XLSX analytics and charts, not predictive ML. Install the tabular-analysis dependencies; no Ollama needed. The generic catalog advertises no executable capabilities. `PERFORMANCE_AGENT_ENABLED` does not gate the job routes. |

`OLLAMA_BASE_URL` defaults to `http://localhost:11434`, and `OLLAMA_MODEL` to
`llama3.1:8b`. Pull the model tag you configure. Embedding and sentiment models
need network/cache access when not already cached. Enabled adapters attempt
initialization; a caught construction error leaves an agent unavailable. View
`GET /api/v1/agents` and server startup logs rather than treating flags as health checks.

Knowledge stamps organization ownership on indexed chunks, namespaces IDs by
tenant, and restricts collection resets and retrieval to the requesting
organization. Legacy unowned records are not returned to an authenticated
tenant. The [standalone Knowledge tools](knowledge_agent/checks/README.md)
use separate in-memory indexes, not the application index.

## HTTP contracts

Paths below are relative to `/api/v1`. Many successful routes return an
`APIResponse` envelope with `data` and `message`; login, refresh and
`/auth/me` return the user model directly. Use OpenAPI for the exact route
schema and the error envelope rather than assuming identical response shapes.

| Feature | Routes |
| --- | --- |
| Sessions | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me` |
| Onboarding | `POST /organizations/register`, `POST /auth/verify-email`, `POST /auth/resend-verification` |
| Account | `GET /account/me`, `PATCH /account/profile`, `POST /account/password` |
| Email security | `POST /account/email/verify-current` and `/account/email/verify-current/confirm`; `GET` and `POST /account/email-change`, with `POST` suffixes `/confirm`, `/cancel`, and `/resend` |
| Recovery | `POST /auth/forgot-password`, `POST /auth/reset-password` |
| Agent execution | `GET /agents`, `GET /agents/{agent_name}`, `POST /agents/execute` |
| User management | `GET /users/` lists active organization users; `POST /users/`, `PATCH /users/{user_id}`, and activate/deactivate routes require admin; manager assignment has manager/admin checks |
| Directory and uploads | `GET /automation/employees` (manager/admin); legacy `/automation/directories` upload/list/detail; `GET` and `POST /knowledge/documents` |
| Employee Insights | `GET /employee-insights/feedback`, `/employee-insights/summary/monthly`, `/employee-insights/summary/employee` |
| Gmail | `GET /google/oauth/authorize`, `GET /google/oauth/callback`, `GET` and `DELETE /google/connection` |
| Meetings | `GET` and `POST /meetings`, `GET/PATCH/DELETE /meetings/{meeting_id}`, plus `/reschedule`, `/reminders`, and `/send-invitation` operations |
| Analytics and activity | `GET` and `POST /performance/datasets`, `POST /performance/jobs`, `GET /performance/jobs/{job_id}` and its artifact route; `GET /activity-history` |

A drafting request uses the authenticated session; do not pass a
client-selected organization or role:

```http
POST /api/v1/agents/execute
Authorization: Bearer <access-token>
Content-Type: application/json

{"agent":"automation","operation":"draft_action","payload":{"instruction":"Draft a project status update."}}
```

User creation provisions a temporary password for an authorized admin; it is
not a transactional employee invitation sender. Uploaded directory entries
cannot act as recipients for a confirmed send or attendees in place of active
organization user IDs.

### Performance jobs

Submit an analysis with `dataset_id` obtained from the upload API. The reserved
`sample` ID works only when the server has a file at
`PERFORMANCE_SAMPLE_DATASET_PATH`; a clean checkout does not bundle the
Financials CSV. The mutually exclusive legacy `file_path` field is restricted to
a server allowlisted directory; use dataset IDs for browser workflows. Unknown
or inaccessible dataset IDs do not fall back to another dataset.

Submission returns 202; poll the job until `completed` or `failed` after
`queued` and `running`. Chart artifacts belong to the job. Jobs are process-local:
they disappear on restart and polling cannot be routed independently across
workers. There is no Celery, Redis, or database-backed job queue. See the
[manual Performance checks](performance_agent/checks/README.md).

## Authentication and tenant isolation

- Use the bearer token in the `Authorization` header. The refresh cookie is
  HttpOnly, rotated on refresh, and secured in production. Refresh/logout
  validate the request origin against `TRUSTED_ORIGINS`. Passwords are stored as
  Argon2 hashes and refresh tokens are stored as hashes.
- Derive tenant scope from the authenticated user and enforce roles in the
  backend. Inactive organizations/users and enrolled unverified users are
  denied protected access. Team queries and private artifacts are scoped to
  the caller rather than an organization ID supplied by the client.
- Verification, email-change, and reset tokens are stored as hashes, scoped to
  their purpose, expire, and are consumed once. Verified address changes
  require both addresses to confirm; legacy unverified accounts have a
  password-confirmed path. Email changes and password updates revoke affected
  sessions. Claims from old access tokens fail the token-version check.
- Recovery requests return generic responses and apply persistent account and
  client limits plus a resend cooldown. Only active eligible accounts with a
  verified current address receive reset links. Authenticated password change
  verifies the current password and rate-limits attempts. Delivery failure for
  a post-update security notice does not undo the credential change.

## Configuration

[Settings](app/core/config.py) and [the example environment](.env.example)
define supported keys. Run from `backend/` so the expected private environment
file is loaded; process environment variables can override it. Never commit
that file or any real secrets.

| Setting | Use |
| --- | --- |
| `DATABASE_URL` | Defaults to `sqlite:///./app.db`; plain SQLite and PostgreSQL URLs are normalized to `aiosqlite` and `asyncpg`. Rehearse migrations on backups or staging before a real rollout. |
| `ENVIRONMENT`, `DEBUG`, `JWT_SECRET_KEY` | Set a strong signing secret. Production requires it and does not allow debug or wildcard CORS. |
| `CORS_ORIGINS`, `TRUSTED_ORIGINS`, `SAMESITE` | Explicit browser origins and refresh cookie behavior. Default allowed origins include `http://localhost:5173`. Set HTTPS for production and for cross-site cookies using `none`. |
| `EMAIL_VERIFICATION_URL` | Frontend verification URL; its origin is also used for current-address, address-change, and password-reset links. Default `http://localhost:5173/verify-email`. Use the deployed HTTPS origin in production. |
| `PASSWORD_RESET_*`, `EMAIL_VERIFICATION_*SECONDS`, `EMAIL_CHANGE_RESEND_COOLDOWN_SECONDS` | Expiry, throttling, and resend configuration. Trust forwarded client addresses only from proxy IPs explicitly configured through `PASSWORD_RESET_TRUSTED_PROXY_IPS`. |
| `KNOWLEDGE_CHROMA_PATH`, `KNOWLEDGE_EMBEDDING_MODEL` | Application Chroma directory and embedding model. |
| `*_UPLOAD_DIR`, `*_UPLOAD_MANIFEST_PATH`, `*_MAX_UPLOAD_BYTES` | Local document, employee directory, and dataset upload storage and limits. |

### AXON transactional email

The [transactional email service](app/services/transactional_email.py) renders
and dispatches application mail; it does not use a connected Gmail account.

| `TRANSACTIONAL_EMAIL_PROVIDER` | Required setup |
| --- | --- |
| `brevo` | `BREVO_API_KEY` and verified `BREVO_SENDER_EMAIL`; `BREVO_SENDER_NAME` defaults to AXON. Allow outbound HTTPS to Brevo. |
| `resend` | `RESEND_API_KEY` and verified `TRANSACTIONAL_EMAIL_FROM`. Allow outbound HTTPS to Resend. |
| `local` / `mock` | In-memory capture without external delivery. Local file capture can be enabled with `LOCAL_EMAIL_CAPTURE_PATH`; the file may contain live links and must not be committed or exposed. |

`TRANSACTIONAL_EMAIL_TIMEOUT_SECONDS` defaults to 10. For production recovery
use Brevo or Resend with a verified sender and an HTTPS frontend URL. Treat API
acceptance as distinct from delivery or confirmation. Keep provider credentials
and complete verification/reset URLs out of logs.

### Organization Gmail OAuth and meetings

Enable `GOOGLE_OAUTH_ENABLED` and supply `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, and `GOOGLE_TOKEN_ENCRYPTION_KEY`. Enable the Gmail API
and register the exact `GOOGLE_REDIRECT_URI` for the authorization callback.
`FRONTEND_BASE_URL` controls the UI redirect. One organization mailbox is
connected by a manager/admin; OAuth state uses PKCE and stored credentials are
encrypted. Current consent requests Gmail read and send scopes; an older
read-only connection must be reauthorized before sending.

Automation drafts without external effects. The privileged backend send
requires a manager/admin, literal `confirm: true`, an idempotency key, and
active organization recipient IDs resolved server-side. Sends are audited; an
uncertain outcome is not blindly retried. Meeting creation/rescheduling/
cancellation manages AXON records and reminder state, not Google Calendar.
Explicit invitations and the lifespan reminder scheduler use the same
organization Gmail infrastructure; ordinary meeting writes are not a
transactional Brevo send. Scheduler reminder state is persisted in the database.

## Tests and quality checks

Run from `backend/` in the activated environment:

```bash
python -m pytest
python -m pytest tests/test_migrations.py tests/test_tenant_isolation.py tests/test_tenant_isolation_matrix.py
python -m pytest tests/test_organization_registration.py tests/test_email_verification.py tests/test_account_api.py tests/test_account_email_change.py tests/test_account_email_concurrency.py tests/test_password_reset.py tests/test_transactional_email.py
python -m pytest tests/test_knowledge_adapter.py tests/test_knowledge_documents_api.py tests/test_knowledge_chroma_isolation.py tests/test_knowledge_local_tools.py
python -m pytest tests/test_gmail_send.py tests/test_meeting_crud.py tests/test_meeting_lifecycle.py
ruff check app tests
ruff format --check app tests
mypy app
```

Unit and API suites use temporary databases, fixture embeddings, and mocked
services. Live-agent tests in [test_agent_integration.py](tests/test_agent_integration.py)
are opt-in and may need local models and documents. Never send real mail in
automated tests or reuse a live database. PostgreSQL URL/driver tests do not
establish a successful production database migration.

Uploads, Chroma data, and activity JSON require local persistence. Plan
artifact retention, mailbox credentials, backups, logging, and scheduler
ownership before deployment. Do not treat the local job and storage design as
a horizontally scaled deployment.
