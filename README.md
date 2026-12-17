# Fillip AI Blog Manager MCP

![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)
![Tests: 191 passed](https://img.shields.io/badge/tests-191--passed-brightgreen.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)

**Fillip AI Blog Manager MCP** — Blog workflow automation platform researching, generating, validating, and publishing SEO-optimized blogs and social media content. MCP server integrable with AI providers and social platforms.

## Installation

```bash
pip install -e .  # Python 3.11+ (run from the repo root)

# Or via Docker
docker-compose up --build fillip-blog-mcp
```

## Configuration

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

### Key Environment Variables

| Variable | Purpose |
|---|---|
| `AI_PROVIDER` | claude/gemini/ollama |
| `APP_ENV` | development/test/production |
| `ANTHROPIC_API_KEY` | Claude key (prod required) |
| `GEMINI_API_KEY` | Gemini key (dev) |
| `SOCIAL_TOKEN_KEY` | Fernet key for OAuth encryption |
| `CMS_MODE` | `mock` (local JSON) / `live` (requires deployed Fillip CMS REST API; no mock fallback) |
| `SOCIAL_MODE` | `mock` / `live` (requires at least one platform app; no mock fallback) |
| `AUTOMATION_POLL_SECONDS` | Poll interval in seconds (`0` disables the in-process loop; required `> 0` for standalone scheduler) |
| `BLOG_IMPORT_DIR` | Folder scanned by `import_blog_files` (default `content/blogs`) |
| `SCHEDULER_TIMEZONE` | Default IANA timezone for naive `scheduled_at` values (default `Asia/Kolkata`) |
| `LOG_FORMAT` | `text` (default) or `json` structured stderr logs |

Generate production key:

```bash
python -c "from cryptography.fernet import Fernet; key = Fernet.generate_key(); print(key.decode())"
```

## Quick Start

### MCP Server

```bash
fillip-blog-mcp  # stdio transport (default)
fillip-blog-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

### Scheduler Worker (Independent!)

```bash
# Requires AUTOMATION_POLL_SECONDS > 0 in .env or the environment.
python scripts/run_scheduler.py
```

Runs without Claude Desktop — loads the same project `.env`/configuration and
processes scheduled social posts, scheduled blog publications and automatic
automations. Supports graceful
`SIGINT`/`SIGTERM` shutdown.

### Tests

```bash
python -m pytest tests/ -q  # 191 passed (all network-free/mocked)
```

## Core Features

- Blog generation pipeline (research→outline→article→SEO→image→validation→save→publish)
- Social publishing for 5 platforms (LinkedIn, Facebook, Instagram, X, YouTube) with mock and live clients; X and YouTube support video, Instagram requires a public image URL
- SEO optimization, topic research
- OAuth connection flow with state/PKCE, encrypted token storage, refresh preservation, and local loopback callback capture (live mode)
- Analytics from real platform metrics only, with unavailable vs zero distinction and snapshot-based change comparisons
- Automation rules (schedule, run now, atomic due-post claims, retry/backoff, duplicate prevention)
- Blog file import from Markdown/TXT as drafts and persistent scheduled blog publishing
- 47 MCP tools registered
- AI providers: Claude (prod), Gemini (dev), Ollama (local) — one per process, no silent fallback
- Token encryption with Fernet; optional JSON structured stderr logs
- Independent scheduler worker with persistent JSON store and cross-process file locking

> Live external publishing requires real platform credentials, permissions and a
> deployed Fillip CMS REST API (`CMS_MODE=live`). The test suite mocks all HTTP
> and does not claim live-app verification.

## Project Structure

```
MCP-Auto Social/
├── .env, .env.example  # Configuration
├── context.md          # Architecture/status hand-off notes
├── pyproject.toml      # Project config
├── data/               # Persistent stores (runtime, gitignored)
├── scripts/            # run_scheduler.py (standalone worker)
├── src/                # fillip_content package
│   ├── ai/             # Claude/Gemini/Ollama
│   ├── mcp/            # 47 registered tools
│   ├── services/       # Business logic
│   └── integrations/   # Social/CMS APIs
└── tests/              # 191 mock/network-free tests
```

## Fillip CMS Integration

`CMS_MODE=mock` is the default and remains unchanged: drafts, publishing and
media are stored locally and clearly marked simulated. No mock fallback occurs
from live mode.

When the website Blog API is deployed, configure live mode with:

```bash
CMS_MODE=live
FILLIP_CMS_BASE_URL=https://www.filliptechnologies.com/api/integrations/blogs
FILLIP_CMS_API_KEY=  # set only in local .env/environment; never commit
```

The base URL already includes `/api/integrations/blogs` and is used without a
trailing slash. Live requests use `Authorization: Bearer <FILLIP_CMS_API_KEY>`
and JSON (`Content-Type: application/json`) for JSON bodies. Endpoints are:

- `GET /` (list; supports `page`, `limit` up to 200 and optional `published`)
- `GET /{slug}` and `POST /` (create; send HTML `content` and camelCase fields)
- `PATCH /{slug}` (partial update; never sends `slug` or `published`)
- `POST /{slug}/publish` with `{"published": true|false}`
- `DELETE /{slug}` (explicit confirmation required in the MCP tool)
- `POST /upload` (multipart form-data field `file`; PNG, JPG, WEBP, GIF, AVIF; max 5 MB)

The website API is **not deployed yet**. All live adapter tests use mocked HTTP
responses only; no real network request or live API call is made, and the real
API key is never stored in source, tests, fixtures or documentation.

## Blog File Import and Scheduled Publishing

Add finished articles to `content/blogs/` (or set `BLOG_IMPORT_DIR`) as `.md` or
`.txt` files. Markdown frontmatter is optional and supports `title`, `excerpt`,
`category`, `tags` and `featured_image`; missing title/excerpt defaults are
derived from the content or filename without changing the source file.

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

Import all files in `content/blogs/` as drafts (or pass selected filenames):

```json
{"files": ["first.md", "second.txt"]}
```

`import_blog_files` validates with the existing validation service, creates CMS
drafts (never publishes), skips files already imported, and returns each
filename, blog ID, slug, status and errors. Source files are never modified or
deleted; imported files are tracked in `data/blog_imports.json`.

Schedule an existing draft for automatic publication (naive datetimes use the
configured timezone, default `Asia/Kolkata`; the blog remains a draft until due):

```json
{"blog_id": "mock_...", "scheduled_at": "2026-12-20T09:30:00", "timezone": "Asia/Kolkata"}
```

Use `schedule_blog` (or `create_blog_schedule`) once per draft; `idempotency_key`
makes retries safe. Repeat for each draft (for example 10 imported blogs with
different `scheduled_at` values). Inspect and cancel with `list_scheduled_blogs`
and `cancel_scheduled_blog`. Schedules persist in `data/blog_schedules.json`.

Run the standalone worker to publish due blogs automatically (and continue
processing scheduled social posts/automations):

```bash
# Set AUTOMATION_POLL_SECONDS=30 (or another positive value) in .env/environment.
python scripts/run_scheduler.py
```

Due blogs publish through `BlogService.publish_blog()` with atomic claims
(cross-process/file-locked), restart-safe state, duplicate prevention, bounded
exponential backoff and retry counters for temporary errors, and immediate
permanent failure for validation/auth/permission errors. Status, attempts, last
error, scheduled time and publication time are stored per schedule.

## Social Integrations

**Mock mode** (default): all OAuth/publishing/metrics operations are simulated locally; no network calls are made.

**Live mode**: set `SOCIAL_MODE=live` plus the platform app credentials for the platforms you use (Meta, LinkedIn, X, YouTube). Each platform is validated independently and missing credentials produce a clear configuration error; live mode never falls back to mock. In live mode a loopback local callback listener captures OAuth redirects automatically where possible; non-loopback redirects (for example HTTPS tunnels) and busy ports fall back to manual code entry via `complete_social_connection`. Tokens are encrypted with Fernet and refreshed tokens preserve existing refresh tokens when a provider omits them.

## AI Providers

- **Development**: `AI_PROVIDER=gemini` + `GEMINI_API_KEY`
- **Production**: `APP_ENV=production` + `AI_PROVIDER=claude` + `ANTHROPIC_API_KEY` (enforced)
- **Local**: `AI_PROVIDER=ollama` + local Ollama instance

One provider per process, no silent fallback.

## Scheduler

Schedule posts with `scheduled_at` timestamp. Run `python scripts/run_scheduler.py` independently for continuous processing (set `AUTOMATION_POLL_SECONDS` to a positive value, e.g. `30`; due work can also be triggered explicitly with the `process_due_posts` tool). Due social posts and scheduled blogs are atomically claimed before publishing, retried with bounded backoff on rate-limit/request errors up to `AUTOMATION_MAX_ATTEMPTS`, and interrupted `publishing` claims older than 15 minutes are failed permanently (or reconciled against CMS status for blogs) instead of risking duplicate publication. Supports immediate and scheduled publishing with idempotency-key duplicate prevention.

## License

MIT