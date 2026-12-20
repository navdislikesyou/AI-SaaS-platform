# AXON frontend

React 19 and Vite single-page application using React Router, Lucide icons, Framer Motion, Recharts, and the AXON CSS styles. See the [root overview](../README.md) and [backend setup](../backend/README.md).

## Local development

Use Node.js 20.19+ on the 20.x line or Node.js 22.12+. From this directory:

```bash
npm ci
npm run dev
```

Vite serves `http://localhost:5173` and proxies `/api` to `http://127.0.0.1:8000`. [Example configuration](.env.example) sets `VITE_API_URL=/api/v1`; this relative base works with the development proxy and requires equivalent routing in a deployed host. Set an explicit API base only when the backend has matching CORS, trusted origins, and cookie settings. Frontend environment settings are public build inputs, never secrets.

`VITE_ORGANIZATION_REGISTRATION_ENABLED` defaults to false. Enable it together with backend `ORGANIZATION_REGISTRATION_ENABLED` for self-service onboarding. Email verification, email change, and recovery are controlled by the backend. A visible recovery route does not establish that recovery is enabled.

## Routes and feature status

| Route | Purpose |
| --- | --- |
| `/`, `/login` | Public landing page and sign-in |
| `/register`, `/verify-email` | Registration and first-admin verification, with safe resend |
| `/forgot-password`, `/reset-password` | Recovery request and password reset |
| `/verify-current-email`, `/confirm-email-change` | Current-address verification and email-change confirmation |
| `/orchestrator`, `/agents` | Authenticated dashboard and agent catalog |
| `/agents/knowledge` | Upload, index, and query documents; organization-specific document history |
| `/agents/automation`, `/agents/communication` | Automation workspace and route alias: drafting, connected Gmail sends, meeting workflows |
| `/agents/performance` | Dataset upload, job polling, and results |
| `/insights`, `/agents/insights` | Employee Insights, not Performance |
| `/organization` | Administrator workspace for user management |
| `/settings` | Profile, address verification/change, and authenticated password change |

Hiring and Research screens are prototypes. Some Settings controls (such as the invite and per-agent permission dialogs) are UI-only. The registered employee roster is the source for confirmed Gmail recipients; uploaded-directory APIs are legacy and do not grant access to arbitrary recipients.

## Architecture and security

- [App routes](src/App.jsx) and [AuthContext](src/context/AuthContext.jsx) gate protected pages and restore authenticated session state on load. Frontend roles control presentation only; the backend authorizes every private operation.
- [API client](src/services/api.js) adds the in-memory bearer token, sends credentials for cookie-based refresh, and coordinates refresh/retry. The [auth service](src/services/authService.js) owns authentication and account requests. Never put JWTs, passwords, or raw verification/reset tokens in browser storage. The cross-tab confirmation signal carries no secret.
- Pages live in [pages](src/pages/), shared UI in [components](src/components/), and reusable fetch/interaction logic in [hooks](src/hooks/). Preserve loading, error, and empty states and the existing [AXON styles](src/styles/).
- Email links point at frontend pages. Clear token query parameters after retaining the token in memory; only the appropriate confirmation or password submission consumes the token. The app re-fetches account state after email confirmation and honors backend session revocation. A password update returns the user to sign-in.
- The browser calls AXON, not Brevo or Gmail directly. Keep authorization, recipient checks, external side effects, and provider credentials on the backend.

## Checks and serving

```bash
npm test
npm run lint
npm run build
npm run preview
```

Vitest and Testing Library exercise components and mocked API flows; they do not send real email. `npm run build` produces `dist/`; `preview` is for local inspection. For deployment, serve the built assets with a single-page route fallback and HTTPS. Keep email-link origins aligned with the host, and route `/api/v1` to FastAPI rather than serving the SPA for API requests.

See the [repository agent instructions](../AGENTS.md) for coding and staging rules.
