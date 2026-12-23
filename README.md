# Fillip AI Blog Manager MCP + Dashboard

**Fillip AI Blog Manager MCP** is a blog workflow automation platform for researching, generating, validating, and publishing SEO-optimized blogs and social media content. It includes an MCP server (stdio or Streamable HTTP), a production dashboard (React + FastAPI), AI Autopilot, an AI SEO Optimizer, and a standalone scheduler worker.

---

## Quick Start

### 1. Install Dependencies (native / development)

**MCP Server (core):**
```bash
pip install -e .
```

**Dashboard Backend (optional):**
```bash
pip install -e .[dashboard]
```

**Dashboard Frontend (optional):**
```bash
cd dashboard/frontend
npm install
```

### 2. Configure Environment

Copy the template and fill in your server-side values (if `.env` already exists, do not overwrite it; merge new variables manually):
```bash
cp -n .env.example .env
```

`.env` is gitignored and must never be committed. All credentials are server-side only.

**Production requirements enforced at startup (`APP_ENV=production`):**

| Variable | Purpose |
|---|---|
| `APP_ENV=production` | Enables production validation; never silently uses mock CMS/social |
| `AI_PROVIDER=claude` + `ANTHROPIC_API_KEY` | Production AI provider (no fallback provider) |
| `CMS_MODE=live` + `FILLIP_CMS_BASE_URL` + `FILLIP_CMS_API_KEY` | Live CMS Blog API |
| `SOCIAL_MODE=live` + one complete platform OAuth app + `SOCIAL_TOKEN_KEY` | Live social publishing |
| `ADMIN_TOKEN` | Dashboard administrator sign-in (server-side only, never in frontend builds) |

Generate a stable `SOCIAL_TOKEN_KEY` once and keep it secret across restarts:
```bash
python -c "from cryptography.fernet import Fernet; key = Fernet.generate_key(); print(key.decode())"
```

See `.env.example` for the complete list of variables with safe non-secret defaults and secret descriptions. Never overwrite a user's existing `.env`.

**Secret policy:** The dashboard manages non-secret preferences only (active provider/model, image provider, content/SEO preferences, Autopilot, scheduler/campaign preferences, publishing timezone, retries). API keys, OAuth secrets/tokens, CMS auth credentials, encryption keys, base URLs and deployment mode switches can only be changed through server-side `.env` / deployment environment variables. Legacy secrets previously saved by older dashboard versions are ignored at load/runtime and never decrypted, returned, or deleted by the application. Missing credentials produce clear messages such as `Provider not configured. Contact your system administrator.`

### 3. Run Components (native)

**MCP Server (stdio - for Claude Desktop):**
```bash
fillip-blog-mcp
```

**MCP Server (Streamable HTTP - for MCP Inspector or remote clients):**
```bash
fillip-blog-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

**Dashboard Backend (port 8100):**
```bash
fillip-dashboard
# Or directly:
python -m dashboard.backend.main
```

**Dashboard Frontend (Vite dev server, port 5173):**
```bash
cd dashboard/frontend
npm run dev
```

**Scheduler Worker (independent; requires `AUTOMATION_POLL_SECONDS > 0`):**
```bash
# Development: set AUTOMATION_POLL_SECONDS=30 in .env for the scheduler process
python scripts/run_scheduler.py
```

In production use the Docker Compose deployment below so only one scheduler poller runs.

---

## Production Docker Compose Deployment

The Compose stack runs four coordinated services from one multi-stage `Dockerfile`:

| Service | Image target | Exposure | Purpose |
|---|---|---|---|
| `frontend` | `frontend` | `${FRONTEND_PORT:-8080}` -> container `80` | Nginx serving the production Vite build, SPA fallback, same-origin `/api`, `/docs`, `/openapi.json` proxy |
| `dashboard` | `dashboard` | Internal only (`8100`) | FastAPI dashboard backend, auth, settings, REST API |
| `mcp` | `mcp` | `${MCP_HTTP_BIND:-127.0.0.1}:${MCP_HTTP_PORT:-8000}` -> container `8000` | MCP Streamable HTTP server |
| `scheduler` | `scheduler` | None | Dedicated worker; the only process polling due blogs/social/Autopilot |

All backend containers share the persistent named volume `fillip_data` mounted at `/app/data`. The dashboard and MCP containers force `DISABLE_BACKGROUND_POLLING=1` and `AUTOMATION_POLL_SECONDS=0`; only the scheduler runs the poll loop (`SCHEDULER_POLL_SECONDS`, default `60`). MCP stdio remains available for local clients via `fillip-blog-mcp` outside Compose.

### One-command deploy / start

```bash
# 1. Create and fill server-side .env (one time; never commit it; do not overwrite existing .env)
cp -n .env.example .env
# edit .env: ANTHROPIC_API_KEY, FILLIP_CMS_BASE_URL, FILLIP_CMS_API_KEY,
# OAuth apps, SOCIAL_TOKEN_KEY, ADMIN_TOKEN, etc.

# 2. Build and start everything
docker compose up -d --build

# 3. Check status/health and follow logs
docker compose ps
docker compose logs -f
```

After startup:
- Dashboard UI: `http://localhost:${FRONTEND_PORT:-8080}/`
- Dashboard API (same-origin): `http://localhost:${FRONTEND_PORT:-8080}/api/`
- Health: `http://localhost:${FRONTEND_PORT:-8080}/api/health`
- Readiness: `http://localhost:${FRONTEND_PORT:-8080}/api/ready`
- Frontend healthcheck: `http://localhost:${FRONTEND_PORT:-8080}/healthz`
- MCP Streamable HTTP endpoint: `http://127.0.0.1:${MCP_HTTP_PORT:-8000}/mcp` (localhost binding by default)
- API docs (proxied): `http://localhost:${FRONTEND_PORT:-8080}/docs`

Container healthchecks:
- `dashboard`: HTTP `GET /api/ready` on port `8100` (runtime + storage checks).
- `frontend`: HTTP `GET /healthz`; waits for `dashboard` to become healthy (`depends_on: service_healthy`).
- `mcp`: TCP connect to port `8000`.
- `scheduler`: heartbeat file `/tmp/scheduler_heartbeat` updated every 10 seconds.

All services use `restart: unless-stopped`, `init: true`, graceful stop periods, and bounded JSON log rotation (`10m`, 3 files).

### Shutdown, restart, upgrade

```bash
# Stop and remove containers/networks, keeping the persistent data volume
docker compose down

# Restart after changing non-secret settings or .env (recreates changed services)
docker compose up -d --force-recreate

# Restart individual services
docker compose restart dashboard mcp scheduler

# Upgrade code (volume/data preserved)
git pull
docker compose build --pull
docker compose up -d --remove-orphans
```

> `docker compose down -v` deletes the `fillip_data` volume and all persistent data. Use only when you intend to wipe state.

### Explicit development / mock mode on Compose

Mock CMS and mock social publishing are development/test only. The base `docker-compose.yml` pins `APP_ENV=production`; for local mock development explicitly add the dev override:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

`docker-compose.dev.yml` sets `APP_ENV=development`, `AI_PROVIDER=gemini` (or `DEV_AI_PROVIDER`), `CMS_MODE=mock`, and `SOCIAL_MODE=mock`. It requires `ADMIN_TOKEN` to be set in `.env` (no hardcoded admin token is shipped). Automated tests never publish to real services.

### Persistent data: backup and restore

Persistent state lives in the Docker named volume `fillip_blog_manager_data` (`/app/data`):
- `settings.json` (non-secret dashboard preferences; legacy secret blocks preserved untouched)
- `mock_cms.json` (development/test mock drafts)
- `social.json` + encrypted OAuth tokens (protected by `SOCIAL_TOKEN_KEY`)
- `blog_imports.json`, `blog_schedules.json`, `autopilot.json`, `seo_optimizer.json`
- source blog files for filesystem-based `import_blog_files` are read from `BLOG_IMPORT_DIR` (`content/blogs` by default); bind-mount a host directory there in Compose if you use filesystem import instead of dashboard uploads

Backup the volume:
```bash
docker run --rm -v fillip_blog_manager_data:/data -v "$(pwd):/backup" \
  alpine tar czf /backup/fillip_data_backup.tgz -C /data .
```

Restore (stop writers first):
```bash
docker compose stop dashboard mcp scheduler
docker run --rm -v fillip_blog_manager_data:/data -v "$(pwd):/backup" \
  alpine sh -c "rm -rf /data/* && tar xzf /backup/fillip_data_backup.tgz -C /data"
docker compose start dashboard mcp scheduler
```

Keep the same `SOCIAL_TOKEN_KEY` when restoring so encrypted OAuth tokens remain readable. Native runs store the same JSON files under `data/` (or `FILLIP_HOME`); back up that directory and `.env` securely.

### Configuration validation and failure behavior

- Production startup fails fast with clear error messages if Claude credentials, live CMS credentials, live social app credentials or `SOCIAL_TOKEN_KEY` are missing, or if mock CMS/social modes are selected.
- The dashboard backend also requires `ADMIN_TOKEN` in production and exits with a readable configuration error if it is absent.
- Missing optional providers (image/research/social platform) are reported in Settings without crashing; AI/image calls return `configuration_required` (HTTP 503) and never switch to another provider silently.
- Dashboard `/api/ready` reports `app_env`, `ai_provider`, `cms_mode`, `social_mode`, `secret_policy`, and runtime/storage checks without secrets.

### Dashboard authentication

- Users sign in at the dashboard login screen with `ADMIN_TOKEN`. The server verifies it and issues an `HttpOnly`, `SameSite=Lax` signed session cookie (`fillip_admin_session`, TTL `ADMIN_SESSION_TTL_SECONDS`, default 12h). `ADMIN_COOKIE_SECURE=true` forces Secure cookies (also auto-enabled for HTTPS/`X-Forwarded-Proto: https`).
- `ADMIN_TOKEN` is never baked into the frontend bundle (`VITE_ADMIN_TOKEN` is no longer used).
- API clients may still send `X-Admin-Token: <token>`.
- Public endpoints: `/api/health`, `/api/ready`, `/api/auth/status`, `/api/auth/login`, `/api/auth/logout`. All other `/api/*` routes require auth.
- Rate limiting (per client IP, in-memory, configurable via `RATE_LIMIT_*`) protects login, test-connection, and expensive endpoints.
- Responses include security headers; CORS is restricted to dev origins plus any `CORS_ORIGINS` allowlist. In Compose the browser uses the same-origin Nginx `/api` proxy so no cross-origin configuration is needed.
- Logs and API errors redact configured secret values; secret-free structured JSON logs are available with `LOG_FORMAT=json`.

---

## Architecture Overview

```
MCP-Auto Social/
├── .env, .env.example           # Server-side configuration template
├── pyproject.toml               # Python package config
├── Dockerfile                   # Multi-stage frontend + backend/dashboard/mcp/scheduler targets
├── docker-compose.yml           # Production coordinated deployment
├── docker-compose.dev.yml       # Explicit development/mock override
├── data/                        # Persistent stores (gitignored, volume in Compose)
├── content/blogs/               # Blog files for import (.md, .txt)
├── scripts/
│   └── run_scheduler.py         # Standalone scheduler worker with heartbeat
├── src/fillip_content/          # Main package
│   ├── ai/                      # AI providers (Claude, Gemini, Ollama)
│   ├── mcp/                     # MCP server & 47 tools
│   ├── services/                # Business logic services (Autopilot, SEO Optimizer, Settings, ...)
│   ├── integrations/            # CMS, Social, Storage, Images, Research
│   ├── config/                  # Settings and startup validation
│   ├── schemas/                 # Pydantic models
│   ├── utils/                   # Logging + secret redaction
│   └── errors/                  # Exception hierarchy
├── dashboard/
│   ├── backend/
│   │   ├── api/                 # FastAPI REST endpoints, auth, security, settings
│   │   ├── main.py              # Dashboard backend entrypoint
│   │   └── requirements.txt
│   └── frontend/
│       ├── src/                 # React + TypeScript + Vite
│       ├── nginx.conf           # Production static server + /api proxy
│       ├── package.json
│       └── vite.config.ts
└── tests/                       # Network-free mocked test suite
```

---

## Core Features

- **Blog Generation Pipeline**: research -> SEO keywords -> outline -> article -> SEO metadata -> featured image -> validation -> save draft -> publish
- **Social Publishing**: 5 platforms (LinkedIn, Facebook, Instagram, X, YouTube) with mock and live modes
- **AI Autopilot**: one-click AI blog publishing and recurring AI content campaigns with review-first or auto-publish modes and persistent state
- **AI SEO Optimizer**: end-to-end SEO optimization workflow with persistent history and apply/save controls
- **SEO Optimization**: keyword research, metadata generation, auditing, optimization
- **OAuth Flow**: state/PKCE, encrypted token storage, refresh preservation, local callback capture
- **Analytics**: real platform metrics only, snapshot-based change comparisons
- **Automation Rules**: schedule posts, distribute blogs, recurring rules with atomic claims
- **Blog File Import**: Markdown/TXT with frontmatter -> CMS drafts (never publishes)
- **Blog Scheduling**: persistent scheduling with timezone support, retry/backoff, stale claim recovery
- **47 MCP Tools**: registered across 8 categories
- **AI Providers**: Claude (prod), Gemini (dev), Ollama (local) - one per process, no fallback
- **Token Encryption**: Fernet with `SOCIAL_TOKEN_KEY`
- **Centralized Settings**: non-secret preferences managed from the dashboard and persisted across restarts; credentials are environment-only
- **Independent Scheduler**: persistent JSON store, cross-process file locking, single-poller deployment guard
- **Production Dashboard Security**: HttpOnly session cookie auth, rate limits, CORS allowlist, security headers, secret-redacting logs/errors, readiness endpoint

---

## Blog Import & Scheduled Publishing Workflow

### 1. Add Blog Files
Place `.md` or `.txt` files in `content/blogs/`:

```markdown
---
title: "Practical AI Automation for Small Teams"
excerpt: "A practical guide to automating one well-defined workflow."
category: AI Automation
tags: [AI, Automation]
featured_image: https://example.com/cover.png
---

# Practical AI Automation for Small Teams

...article markdown...
```

### 2. Import via Dashboard or MCP
**Dashboard**: Blog Import page -> select files -> Import

**MCP Tool**: `import_blog_files` with optional `files` list and `content_dir`

Files are validated, imported as CMS drafts (never published), duplicates skipped, source files preserved.

### 3. Schedule Publication
**Dashboard**: Blog Schedule page -> select draft blog -> set date/time/timezone -> Schedule

**MCP Tool**: `schedule_blog` with `blog_id`, `scheduled_at`, `timezone`, `idempotency_key`

### 4. Automatic Publishing
Run the scheduler worker:
```bash
# Native: .env: AUTOMATION_POLL_SECONDS=30
python scripts/run_scheduler.py
```
In Docker Compose the `scheduler` service runs automatically with `SCHEDULER_POLL_SECONDS` (default 60).

The worker processes due blogs with:
- Atomic claim (prevents duplicate publication)
- Retry with bounded exponential backoff
- Stale `publishing` claim recovery (checks CMS status)
- Permanent failure for validation/auth/permission errors

### 5. Monitor Status
Dashboard shows scheduled, published, and failed statuses with timestamps and errors.

---

## Dashboard Pages

| Page | Path | Features |
|---|---|---|
| **Overview** | `/` | Real blog/social/schedule stats, recent activity, upcoming posts |
| **AI Blog Creator** | `/blogs/new` | One-click AI blog generation + SEO + optional image, preview/edit, publish/save/schedule |
| **AI Autopilot** | `/autopilot` | One-click AI blog publishing and AI content campaigns |
| **Blog Management** | `/blogs` | Search/filter, edit, preview, publish/unpublish, delete, schedule, retry |
| **Social Media** | `/social` | Connect accounts (OAuth), AI platform drafts, preview, publish/schedule, history/failures |
| **Scheduler** | `/scheduled-posts` | Unified blog + social calendar, date/timezone filters, reschedule/cancel/retry |
| **Blog Import** | `/blogs/import` | Upload .md/.txt files with preview/duplicate detection, import as drafts |
| **Analytics** | `/analytics` | Publishing activity/trends plus real per-post/account platform metrics |
| **Settings** | `/settings` | Centralized non-secret AI/image/CMS/social/timezone/automation preferences + Advanced reference |
| **SEO Studio** | `/seo` | Keyword research, metadata, audit, optimize (Advanced) |
| **AI SEO Optimizer** | `/seo-optimizer` | Guided SEO optimization, recommendations and history |
| **Automations** | `/automations` | Recurring blog-to-social automation rules, run history, enable/edit/delete (Advanced) |
| **Blog Schedules** | `/blogs/schedule` | Blog-only schedule management, reschedule/retry/process due (Advanced) |

---

## MCP Tools (47 total)

### Company Profile
- `get_company_profile`

### Research
- `research_topic`

### Content
- `generate_outline`
- `generate_article`
- `generate_blog`
- `validate_blog_content`

### SEO
- `research_keywords`
- `generate_seo_metadata`
- `audit_seo`
- `optimize_seo`

### Media
- `generate_featured_image`
- `enhance_image`

### Publishing
- `create_blog` / `save_blog_draft`
- `get_blog`
- `list_blogs`
- `update_blog`
- `publish_blog`
- `delete_blog`
- `import_blog_files`
- `schedule_blog` / `create_blog_schedule`
- `list_scheduled_blogs`
- `cancel_scheduled_blog`

### Social
- `list_social_platforms`
- `start_social_connection`
- `complete_social_connection`
- `list_social_accounts`
- `disconnect_social_account`
- `generate_social_post`
- `preview_social_post`
- `publish_social_post`
- `list_scheduled_posts`
- `cancel_scheduled_post`
- `get_social_post`
- `list_social_posts`
- `social_diagnostic`

### Automation
- `create_automation`
- `list_automations`
- `get_automation`
- `set_automation_enabled`
- `delete_automation`
- `run_automation_now`
- `list_automation_runs`
- `distribute_blog`
- `process_due_posts`

### Analytics
- `get_post_metrics`
- `get_account_metrics`
- `summarise_post_performance`

---

## Testing

The test suite is network-free/mocked; automated tests never publish to real services.

```bash
# Mock/unit/integration suite (excludes live CMS integration test)
python -m pytest --ignore=tests/test_blog_api_live.py -q

# Specific areas
python -m pytest tests/test_production_security.py -v
python -m pytest tests/test_settings_managed.py -v
python -m pytest tests/test_dashboard_api.py -v
python -m pytest tests/test_autopilot.py tests/test_seo_optimizer.py -v
python -m pytest tests/test_mcp.py -v

# Frontend production build
cd dashboard/frontend
npm run build
```

`tests/test_blog_api_live.py` requires a live CMS deployment and is excluded from automated runs.

---

## Ports Summary

| Service | Port / Binding | Purpose |
|---|---|---|
| Dashboard Frontend (Compose) | `${FRONTEND_PORT:-8080}` -> 80 | Nginx production build + `/api` proxy |
| Dashboard Frontend (native dev) | 5173 | Vite dev server |
| Dashboard Backend | 8100 (internal in Compose) | FastAPI REST API |
| MCP Server (Streamable HTTP) | `${MCP_HTTP_PORT:-8000}`, bound to `127.0.0.1` by default | MCP endpoint `/mcp` |
| MCP Server (stdio) | stdio | Local desktop MCP clients |
| Scheduler | none | Background worker + heartbeat file |
| OAuth Callback | 8765 | Provider redirect (existing OAuth flow) |

---

## Live Integration Requirements

### CMS (Fillip Blog API)
- Deploy the Fillip CMS Blog API at `/api/integrations/blogs`
- Set `CMS_MODE=live`, `FILLIP_CMS_BASE_URL`, `FILLIP_CMS_API_KEY`
- Production startup rejects `CMS_MODE=mock`

### Social Platforms
Each platform requires its own app credentials in live mode:
- **LinkedIn**: `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`
- **Meta (FB/IG)**: `META_APP_ID`, `META_APP_SECRET`
- **X**: `X_CLIENT_ID`, `X_CLIENT_SECRET`
- **YouTube**: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`

At least one complete app plus `SOCIAL_TOKEN_KEY` is required for `SOCIAL_MODE=live`. Production startup rejects `SOCIAL_MODE=mock`.

### AI Providers
- **Production**: `APP_ENV=production`, `AI_PROVIDER=claude`, `ANTHROPIC_API_KEY`
- **Development**: `AI_PROVIDER=gemini`, `GEMINI_API_KEY`
- **Local development**: `AI_PROVIDER=ollama`, local Ollama instance

### Optional Providers
- **Images**: `IMAGE_PROVIDER=openai` + `OPENAI_API_KEY` (or `IMAGE_PROVIDER_API_KEY`), `IMAGE_PROVIDER=magnific` + `MAGNIFIC_API_KEY`, or a generic HTTP endpoint with `IMAGE_PROVIDER_API_URL`.
- **Research**: `RESEARCH_PROVIDER` + `RESEARCH_API_URL` + `RESEARCH_API_KEY`.

If a provider is missing, features return clear configuration errors; providers are never swapped silently.

---

## License

MIT
