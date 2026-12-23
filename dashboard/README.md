# Fillip AI Blog Manager Dashboard

React + FastAPI dashboard for the Fillip AI Blog Manager. It reuses the existing
`fillip_content` services through `Runtime` (`src/fillip_content/container.py`);
there is no separate MCP server, scheduler, database, or storage layer.

See the root [README](../README.md) for setup, environment variables, MCP tools
and live integration requirements.

## Run locally

```bash
# From the repository root
pip install -e .[dashboard]

# Terminal 1 - backend API on http://127.0.0.1:8100
python -m dashboard.backend.main

# Terminal 2 - frontend on http://127.0.0.1:5173 (proxies /api -> 8100)
cd dashboard/frontend
npm install
npm run dev
```

Useful URLs:

- Dashboard UI: http://127.0.0.1:5173
- Backend health: http://127.0.0.1:8100/api/health
- Swagger / OpenAPI: http://127.0.0.1:8100/docs

The backend reads the project-root `.env` (resolved via `FILLIP_HOME` or the
nearest `pyproject.toml`) and never returns secret values from its endpoints.
Settings are read-only in the dashboard; update `.env` and restart the backend.

## Mock vs live mode

`CMS_MODE=mock` and `SOCIAL_MODE=mock` are the defaults. Mock mode stores drafts,
publishing results, OAuth connections and social posts in local JSON files under
`data/` (or the paths configured in `.env`) and makes **no external publishing
calls**. Mock/simulated results are labelled in the UI and analytics counts
include a mock-mode note.

Live features are credential-dependent and are not exercised by mock mode:

- AI writing / SEO / social copy: the selected `AI_PROVIDER` (`claude`, `gemini`
  or `ollama`) must have valid credentials/URL. There is no silent fallback; a
  missing provider returns HTTP 503 `configuration_required`.
- Featured images: optional; generation requires `IMAGE_PROVIDER` and its key.
- CMS publishing: `CMS_MODE=live`, `FILLIP_CMS_BASE_URL`, `FILLIP_CMS_API_KEY`.
- Social OAuth and publishing: `SOCIAL_MODE=live`, `SOCIAL_TOKEN_KEY`, and the
  OAuth app credentials for each platform (LinkedIn, Meta/Facebook/Instagram, X,
  YouTube).
- Analytics post/account metrics: requested live from each platform. Values that
  are unavailable are reported as unavailable; nothing is estimated or invented.
- Background scheduling: `AUTOMATION_POLL_SECONDS > 0` or an external scheduler
  calling the process-due endpoints.

The dashboard never auto-publishes from generation, draft creation, or import.

## Optional admin token

Set `ADMIN_TOKEN` in the backend process environment to require an
`X-Admin-Token` header on all `/api/*` routes except `/api/health`. Set
`VITE_ADMIN_TOKEN` in `dashboard/frontend/.env` (or the Vite build environment)
to the same value so the frontend sends the header. Keep both values secret and
out of version control. Without `ADMIN_TOKEN` exported, local development has
no token protection. Note that `ADMIN_TOKEN` in the project `.env` is not read
by the auth middleware; it must be present in the backend process environment.

## Tests and build

```bash
# Dashboard API tests (mock CMS/social + fake AI, no network)
python -m pytest tests/test_dashboard_api.py -q

# Frontend type-check + production build
cd dashboard/frontend
npm run build
```
