# AGENTS.md — AXON

Instructions for coding agents working in this repository. Use the current
implementation and tests as the source of truth. See the [root overview](README.md),
[backend guide](backend/README.md), and [frontend guide](frontend/README.md) for setup.

## Scope and boundaries

- Preserve existing working-tree changes and user data. Make minimal, compatible
  edits for the requested task; do not add unrelated features or alter retrieval,
  generation, or provider behavior without being asked.
- [backend/app](backend/app/) owns FastAPI routes and dependencies, Pydantic
  contracts, SQLAlchemy models, and application services. Keep the orchestrator
  dispatch-only. Routers do not import concrete agent implementations.
- Knowledge, Automation, and Employee Insights integrate through
  [adapters](backend/app/agents/adapters/). Keep optional imports and service
  construction guarded so missing dependencies degrade to unavailable. Use the
  adapter timeout/concurrency path for blocking work: never abandon a timed-out
  thread without keeping its slot until it exits.
- Performance integrates through the [job manager](backend/app/services/job_manager.py),
  not generic execution. Keep pandas out of routers and analytics free of
  ML prediction/classification. Preserve the in-process job design unless
  explicitly asked to replace it. Browser requests use dataset IDs; reject
  inaccessible IDs rather than falling back to a different dataset. Preserve
  server-side allowlisting for the legacy path workflow and sanitize returned errors.
- [frontend/src](frontend/src/) owns routes, components, hooks, styles, and browser
  state. Reuse the [auth context](frontend/src/context/AuthContext.jsx) and
  [API client](frontend/src/services/api.js). Keep authorization and side effects
  on the backend. Do not treat prototype Hiring/Research or illustrative Settings
  controls as implemented backend modules.

## Tenant isolation and security

- Derive the organization and role from the authenticated principal. Never use
  a client-provided tenant ID, a packaged roster, or a shared fallback tenant to
  authorize access. Preserve active-account, active-organization, and enrolled
  verification checks. Enforce RBAC in API dependencies/services, not just the UI.
- Resolve Automation recipients and meeting attendees from active organization
  users using their IDs; do not accept arbitrary addresses or uploaded contacts
  as substitutes. Preserve async session propagation from the API through
  orchestrator and adapter. Legacy uploaded-directory endpoints are not the
  roster for verified sending.
- Knowledge must stamp organization ownership at index time, scope chunk IDs
  and reset operations to the tenant, and filter retrieval before building the
  prompt. Do not expose unowned legacy chunks to tenants. Standalone
  [Knowledge developer utilities](backend/knowledge_agent/checks/README.md)
  require a valid explicit organization UUID and an isolated in-memory store;
  never point a utility at the application's vector store to bypass auth.
- Keep JWTs in browser memory and refresh tokens in rotating HttpOnly cookies.
  Preserve origin checks, expiry, account verification, token-version checks,
  and refresh revocation. Preserve Argon2 password hashing, authenticated
  reauthorization, and transactional concurrency checks during credential changes.
- Treat verification, email-change, and recovery links as credentials. Keep
  hashes, purpose/snapshot checks, expiry, one-time consumption, cooldown,
  rate limits, and public non-enumeration behavior. A partially confirmed
  verified-account email change must not replace the address prematurely.
  Do not enable security feature flags or modify active environment files
  unless requested. Checked-in templates are not evidence of local or
  production enablement.
- AXON system mail goes through [transactional_email.py](backend/app/services/transactional_email.py):
  Brevo/Resend for live delivery, local/mock for capture or tests. Provider
  acceptance is not inbox delivery. Registration remains pending on dispatch
  failure; a password notice failure does not roll back an update.
- Gmail OAuth is a separate organization connection. Keep the Automation
  package draft-only; confirmed sends belong to the backend and require a
  manager/admin, literal confirmation, validated recipients and idempotency.
  Preserve the email audit and uncertain-outcome handling. AXON meeting
  reminders and invitations use Gmail, not Brevo; do not imply Calendar sync.
- Never log or expose passwords, tokens, API keys, raw provider errors, internal
  paths, or stack traces in API responses. Avoid query-bearing access logs
  for credential routes and never send real email during automated tests.

## Persistence and conventions

- [Alembic migrations](backend/alembic/) are authoritative. Keep a single head,
  add forward revisions rather than modifying applied ones, and test with a
  disposable database. Never stamp, migrate, reset, or reconcile a real database
  without explicit authorization and a verified backup. The API refuses startup
  when the target database is not at head.
- Keep backend environment settings centralized in
  [config.py](backend/app/core/config.py); use checked-in example files for
  safe defaults and placeholders. Local manifests and jobs are not a shared
  multi-worker persistence layer.
- Python: use absolute imports rooted at `backend/`, future annotations,
  built-in generics, annotated signatures, imperative public docstrings,
  snake_case names, and Pydantic models at API boundaries. Ruff owns
  formatting (100-character target). Follow the existing route error
  handling and response models; do not silently wrap direct auth responses
  or return raw exceptions.
- React: keep route guards, auth hydration, service calls, and shared CSS in
  their existing layers. Preserve loading/empty/error states and accessible
  controls. Clear URL token parameters only after retaining the token safely;
  never persist raw tokens or credentials in local/session storage.

## Validation and Git

From `backend/` with the activated environment, use `python -m pytest` with
relevant file targets, `python -m pytest tests/conformance.py` for adapter
contracts, `ruff check app tests`, and `mypy app`. For migration and tenant
changes, include the dedicated suites in the [backend guide](backend/README.md#tests-and-quality-checks).
Use temporary databases and fake providers. Live-agent tests are opt-in.
From `frontend/`, use `npm test`, `npm run lint`, and `npm run build` for
relevant changes. Documentation-only work needs link/path and diff checks,
not model downloads or live migrations.

Use a feature branch when appropriate, conventional commit messages, and
targeted staging. Review `git diff --cached` and run `git diff --check`.
Never stage active `.env` files, database files or backups (including
unignored SQLite variants), email captures, OAuth credentials, local reset
helpers, model weights, uploads, or generated outputs. Do not commit or push
without authorization.
