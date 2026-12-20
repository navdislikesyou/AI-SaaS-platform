# AXON — AI Workforce SaaS

AXON is a multi-tenant workspace for organization administrators, managers, and employees. Teams can ask questions about internal documents, draft workplace communications, manage meetings, analyze datasets, and review employee-feedback trends. Each organization has its own users, permissions, and data.

## What ships

| Area | Implemented behavior |
| --- | --- |
| Organization and account management | Opt-in self-service organization registration, first-admin verification and resend, user administration, profile updates, email changes, authenticated password changes, and opt-in password recovery. Verified accounts confirm email changes at both addresses. Credential updates revoke existing sessions. |
| Knowledge | RAG over PDF, DOCX, and TXT with tenant-scoped indexing and retrieval. |
| Automation | Productivity drafting from the active organization roster. A separate backend operation sends manager/admin-confirmed messages from the organization's connected Gmail mailbox. |
| Meetings | AXON meeting records, attendee validation, invitations, and scheduled email reminders. No automatic Google Calendar synchronization. |
| Performance | Background CSV/XLSX analysis with KPIs, comparisons, trends, insights, and chart artifacts. No prediction or classification. |
| Employee Insights | Organization-scoped sentiment analysis, employee analytics, and optional Gmail feedback synchronization. |

Hiring and Research screens are prototypes, not additional integrated agents. Some Settings panels are illustrative; use the Organization workspace for implemented user administration.

## Architecture

- [Backend](backend/README.md): FastAPI, Pydantic, SQLAlchemy async sessions, and Alembic. SQLite is the local default; a PostgreSQL URL is supported by the async driver wiring, which is not a claim of production PostgreSQL rollout.
- [Frontend](frontend/README.md): React 19, React Router, Vite, and AXON CSS. The centralized API client keeps access JWTs in memory and restores sessions with a rotating HttpOnly refresh cookie.
- **Agent execution:** Routes delegate to the registry and orchestrator. Adapters connect Knowledge, Automation, and Employee Insights to the synchronous execution endpoint (blocking work runs in a worker thread). Performance uses a separate background-job API.
- **Knowledge and models:** Knowledge uses Hugging Face embeddings and Chroma, then Ollama for answer generation. Automation uses Ollama for natural-language drafting. Employee Insights uses a RoBERTa sentiment model. Performance uses tabular analytics libraries and does not call an LLM.
- **Tenant isolation:** Private requests derive organization scope from the authenticated principal, not a client-supplied ID. Backend role checks enforce employee, manager, and administrator permissions. Knowledge chunk IDs and reset operations are organization-scoped; retrieval applies an organization filter.

### Email delivery

**AXON transactional email** covers registration verification, current-address verification, address changes, password recovery, and password security notices. Select Brevo or Resend for external delivery. The `local` and `mock` providers capture messages without external delivery. Provider acceptance does not guarantee inbox delivery.

**Connected Gmail** is separate. Google OAuth connects an organization mailbox for feedback synchronization, confirmed Automation sends, and meeting invitations/reminders. Sending requires Gmail send scope; transactional-provider settings do not grant mailbox access.

## Quick start

Use Python 3.12+ and Node.js 20.19+ on the 20.x line or Node.js 22.12+. Install Ollama and optional agent dependencies only for the relevant features.

From the repository root, set up the backend:

```bash
cd backend
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
# macOS/Linux: cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
# Configure a private JWT_SECRET_KEY and verify the intended DATABASE_URL first.
alembic upgrade head
uvicorn app.main:app --reload --port 8000 --no-access-log
```

The API is at `http://127.0.0.1:8000/api/v1`; interactive docs are at `http://127.0.0.1:8000/docs`. Create the first admin using the [backend onboarding instructions](backend/README.md#first-admin-and-feature-flags). Startup requires the database at Alembic head.

In a second terminal from the repository root:

```bash
cd frontend
npm ci
# Optionally copy .env.example to .env to set frontend build-time flags.
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` to the backend on port 8000. If changing origins, align browser CORS and trusted origins, verification URLs, and Google OAuth redirect configuration. The [backend README](backend/README.md#configuration) documents email providers, agent options, and OAuth. The [checked-in backend template](backend/.env.example) leaves registration, verification, email change, and recovery off; an operator's private settings may enable them.

## Development and testing

From `backend/` in the activated environment:

```bash
python -m pytest
python -m pytest tests/test_migrations.py tests/test_tenant_isolation.py tests/test_tenant_isolation_matrix.py
python -m pytest tests/test_knowledge_chroma_isolation.py tests/test_knowledge_local_tools.py
ruff check app tests
mypy app
```

From `frontend/`:

```bash
npm test
npm run lint
npm run build
```

See the [backend test notes](backend/README.md#tests-and-quality-checks) for optional agent suites. Tests must not use a live mailbox or an existing application database. See [AGENTS.md](AGENTS.md) for contribution constraints.

## Deployment boundaries

Back up the intended database and apply migrations before starting the API. Use HTTPS, a private signing secret, trusted browser origins, a verified transactional sender, and reliable outbound connectivity. Keep credentials, reset/verification links, and private data out of logs, including proxy and access logs. The current login endpoint accepts query parameters; do not log full request URLs on that route.

Uploads and activity history use local files. Performance job state is process-local and does not survive a restart or support independent worker polling. Persist the relevant data directories, and explicitly plan shared storage, job durability, and scheduler operation before scaling out. This repository does not establish a completed container or cloud deployment.
