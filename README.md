# Fillip AI Blog Manager MCP

![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)
![Tests: 148 passed](https://img.shields.io/badge/tests-148--passed-brightgreen.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)

**Fillip AI Blog Manager MCP** — Blog workflow automation platform researching, generating, validating, and publishing SEO-optimized blogs and social media content. MCP server integrable with AI providers and social platforms.

## Installation

```bash
pip install -e src/  # Python 3.11+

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
| `CMS_MODE` | mock/live |
| `SOCIAL_MODE` | mock/live |

Generate production key:

```bash
python -c "from cryptography.fernet import Fernet; key = Fernet.generate_key(); print(key.decode())"
```

## Quick Start

### MCP Server

```bash
fillip-blog-mcp  # stdio transport
```

### Scheduler Worker (Independent!)

```bash
python scripts/run_scheduler.py
```

Runs without Claude Desktop — processes scheduled posts autonomously.

### Tests

```bash
python -m pytest tests/ -q  # 148 passed
```

## Core Features

- Blog generation pipeline (research→outline→article→SEO→image→save→publish)
- Social media mock publishing (5 platforms, 148 tests pass)
- SEO optimization, topic research
- Automation rules (schedule, run now, duplicate prevention)
- 70+ MCP tools registered
- AI providers: Claude (prod), Gemini (dev), Ollama (local)
- Token encryption with Fernet
- Independent scheduler worker

## Project Structure

```
MCP-Auto Social/
├── .env, .env.example  # Configuration
├── pyproject.toml      # Project config
├── data/               # Persistent stores
├── docs/               # Documentation
├── scripts/            # run_scheduler.py (new)
├── src/                # fillip_content package
│   ├── ai/             # Claude/Gemini/Ollama
│   ├── mcp/            # 70+ tools
│   ├── services/       # Business logic
│   └── integrations/   # Social/CMS APIs
└── tests/              # 148 mock tests
```

## Social Integrations

**Mock mode** (default): All operations simulated, 148/148 tests pass.

**Live mode**: Set `SOCIAL_MODE=live` + platform credentials (META, LinkedIn, X, YouTube API keys). Never falls back to mock.

## AI Providers

- **Development**: `AI_PROVIDER=gemini` + `GEMINI_API_KEY`
- **Production**: `APP_ENV=production` + `AI_PROVIDER=claude` + `ANTHROPIC_API_KEY` (enforced)
- **Local**: `AI_PROVIDER=ollama` + local Ollama instance

One provider per process, no silent fallback.

## Scheduler

Schedule posts with `scheduled_at` timestamp. Run `python scripts/run_scheduler.py` independently for continuous processing. Supports immediate and scheduled publishing modes with idempotency key duplicate prevention.

## License

MIT