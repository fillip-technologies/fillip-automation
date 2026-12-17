# Fillip AI Blog Manager MCP

![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)
![Tests: 159 passed](https://img.shields.io/badge/tests-159--passed-brightgreen.svg)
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
processes scheduled posts and automatic automations. Supports graceful
`SIGINT`/`SIGTERM` shutdown.

### Tests

```bash
python -m pytest tests/ -q  # 159 passed (all network-free/mocked)
```

## Core Features

- Blog generation pipeline (research→outline→article→SEO→image→validation→save→publish)
- Social publishing for 5 platforms (LinkedIn, Facebook, Instagram, X, YouTube) with mock and live clients; X and YouTube support video, Instagram requires a public image URL
- SEO optimization, topic research
- OAuth connection flow with state/PKCE, encrypted token storage, refresh preservation, and local loopback callback capture (live mode)
- Analytics from real platform metrics only, with unavailable vs zero distinction and snapshot-based change comparisons
- Automation rules (schedule, run now, atomic due-post claims, retry/backoff, duplicate prevention)
- 42 MCP tools registered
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
│   ├── mcp/            # 42 registered tools
│   ├── services/       # Business logic
│   └── integrations/   # Social/CMS APIs
└── tests/              # 159 mock/network-free tests
```

## Social Integrations

**Mock mode** (default): all OAuth/publishing/metrics operations are simulated locally; no network calls are made.

**Live mode**: set `SOCIAL_MODE=live` plus the platform app credentials for the platforms you use (Meta, LinkedIn, X, YouTube). Each platform is validated independently and missing credentials produce a clear configuration error; live mode never falls back to mock. In live mode a loopback local callback listener captures OAuth redirects automatically where possible; non-loopback redirects (for example HTTPS tunnels) and busy ports fall back to manual code entry via `complete_social_connection`. Tokens are encrypted with Fernet and refreshed tokens preserve existing refresh tokens when a provider omits them.

## AI Providers

- **Development**: `AI_PROVIDER=gemini` + `GEMINI_API_KEY`
- **Production**: `APP_ENV=production` + `AI_PROVIDER=claude` + `ANTHROPIC_API_KEY` (enforced)
- **Local**: `AI_PROVIDER=ollama` + local Ollama instance

One provider per process, no silent fallback.

## Scheduler

Schedule posts with `scheduled_at` timestamp. Run `python scripts/run_scheduler.py` independently for continuous processing (set `AUTOMATION_POLL_SECONDS` to a positive value, e.g. `30`; due work can also be triggered explicitly with the `process_due_posts` tool). Due posts are atomically claimed before publishing, retried with backoff on rate-limit/request errors up to `AUTOMATION_MAX_ATTEMPTS`, and interrupted `publishing` claims older than 15 minutes are failed permanently for verification instead of risking duplicate publication. Supports immediate and scheduled publishing with idempotency-key duplicate prevention.

## License

MIT