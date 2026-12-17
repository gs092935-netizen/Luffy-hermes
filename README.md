# Lumis AI

Lumis AI is a mobile-first autonomous agent workspace built on top of the Luffy Hermes runtime. The current release keeps Telegram, GitHub Brain, jobs, webhooks and Daytona integrations intact while exposing a protected installable PWA at `/app`.

## Current app features

- Mobile PWA with Chat, Ops, Agents and Brain tabs
- Custom mascot cards with colors, custom names and pin-to-top behavior
- Live job, uptime, integration and vault snapshot
- GitHub-backed persistent brain and audit trail
- Protected dashboard and chat APIs using `DASHBOARD_KEY`
- Persistent settings/workspace APIs: `GET/POST /api/settings`, `GET/POST /api/workspaces`
- Model Provider Hub API: `GET/POST /api/providers` for non-secret provider profiles
- SQLite-backed Lumis foundation in `lumis_core/` for settings, workspaces, agents and provider profiles
- Deterministic provider registry with capability-aware fallback selection

## Phase 4: memory, routines, permissions, MCP and skills

`lumis_core/phase4/` adds the agent's standing machinery. The dashboard screen
lives at `/app/routines` and every action is also a tool the agent can call.

- **Memory** (`memory.py`): one `MEMORY.md` per bot plus a shared pool. Save,
  recall and forget by id or query; a repeated fact refreshes its timestamp
  instead of duplicating. The bot's memory block is added to the system prompt
  on every turn.
- **Routines** (`routines.py`): triggers `cron`, `interval`, `webhook`, `event`
  and `watch` (URL hash change); actions `prompt`, `automation`, `skill` and
  `mcp`. Every run is recorded with status, duration, output and any
  `RECEIPT_JSON` receipt. Pause, resume, test and run-now are available from the
  screen, `/routines`, and the `p4_routine` tool.
- **Connector permissions** (`permissions.py`): per-bot allow/deny for 16
  connectors, checked on every tool call. A bot with no rule keeps its access.
- **MCP** (`mcp.py`): stdio and http (JSON or SSE) transports, tool discovery
  cached per server, `tools/call` flattened to text.
- **Skills** (`skills.py`): save / show / run / delete; saved skills are mirrored
  into `brain/skills/<slug>.md` so the prompt builder sees them.

HTTP surface: `/api/p4/overview`, `/api/p4/memory`, `/api/p4/routines`,
`/api/p4/permissions`, `/api/p4/mcp`, `/api/p4/skills` and
`/api/p4/hooks/<slug>` for inbound webhooks (slug token or dashboard key).

## Local run

```bash
python3 -m pip install -r requirements.txt
DASHBOARD_KEY=dev-key PORT=10000 python3 bot.py
```

Open `http://localhost:10000/app?key=dev-key`.

## Important environment variables

`DASHBOARD_KEY` protects the web app and APIs. `LUMIS_STATE_DB` optionally selects the SQLite state path; the default is `/opt/data/lumis.db` in a container. Existing Hermes variables such as `TELEGRAM_BOT_TOKEN`, `NVIDIA_API_KEY`, `GROQ_API_KEY`, `DAYTONA_API_KEY`, `GITHUB_TOKEN` and `GITHUB_REPO` continue to work.

Provider profiles deliberately store only routing metadata (provider, model, base URL, capabilities and priority). API keys are not accepted by these browser-facing endpoints and remain environment/secret-manager concerns.

## Architecture direction

The repository is being migrated in small vertical slices rather than rewritten in one risky change:

1. Foundation: themes, workspaces, persistent state, provider registry and packaging.
2. Runtime: model adapters, fallback routing, cloud-computer provider adapters and health checks.
3. Experience: real-time activity, screenshots, agent takeover and richer mascot states.

Credentials should remain in environment variables or a future encrypted secret adapter. The SQLite foundation deliberately does not expose secrets to the browser.

## Approvals, vault and personal API keys (Phase 3)

Phase 3 adds the three surfaces that make an autonomous bot safe to leave alone.
Everything lives in `lumis_core/` and is reached through one page, `/control`
(`/control?key=<DASHBOARD_KEY>`), also linked from the app chat and the settings
vault sheet.

### Approvals — `lumis_core/approvals.py`

- Three modes: **Ask** (risky work parks a card in the chat), **Auto** (runs on
  its own inside the limits) and **Never** (risky work is refused).
- Every tool call passes `ApprovalCenter.gate()` inside `execute_tool`. It answers
  `allow`, `ask` (a pending card) or `deny` (block list or spending limit).
- Inline cards in the app chat: **Allow once**, **Always** (adds `tool:<name>` to
  the allow list) and **Deny**.
- Allow/block patterns: `tool:web_search`, `action:gmail_send`, `domain:groq.com`.
- Spending limits: per action and per day, in any currency. An amount above a
  limit stops the call before anything is paid; approved amounts land in a daily
  ledger shown as "spent today".

### Vault — `lumis_core/secret_vault.py`

Six kinds: API key, website login, command credential, card, contact and
one-time-password seed. Values are Fernet-encrypted with a key derived from
`DASHBOARD_KEY` and stored in Postgres, so they survive a deploy. The browser and
the model only ever see a masked preview (`gsk_••••cdef`, `•••• 1111`); TOTP
codes are generated server-side. Each entry has a per-bot access list, and a bot
that is not on it cannot use the secret. `request_secret` lets a bot ask for a
credential: a card appears in the app, the user types the value, and the bot only
learns that it is saved. Existing SQLite vault entries are migrated on boot and
nothing is deleted.

### Personal API keys and `/api/v1` — `lumis_core/api_keys.py`

Keys look like `lfy_sk_…`, are stored as SHA-256 hashes and are shown once. The
OpenAI-compatible surface is `GET /api/v1/models` and
`POST /api/v1/chat/completions` (streaming or not), authenticated with
`Authorization: Bearer lfy_sk_…`.

```bash
curl https://<app>/api/v1/chat/completions \
  -H "Authorization: Bearer lfy_sk_..." \
  -H "Content-Type: application/json" \
  -d '{"model":"luffy","messages":[{"role":"user","content":"status?"}]}'
```

### Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/p3/overview` | counts for all three surfaces |
| GET | `/api/p3/approvals` | policy, pending cards, history |
| POST | `/api/p3/approvals/decide` | `allow_once` / `always` / `deny` |
| GET/POST | `/api/p3/policy` | mode, allow/block lists, limits |
| GET | `/api/p3/vault` | masked entries and secret requests |
| POST | `/api/p3/vault/save`, `/delete`, `/use`, `/totp` | vault operations |
| POST | `/api/p3/secret-requests/resolve`, `/cancel` | fill a bot's request |
| GET/POST | `/api/p3/keys`, `/keys/create`, `/keys/revoke` | personal API keys |
| GET/POST | `/api/v1/models`, `/api/v1/chat/completions` | OpenAI-compatible |

Storage: `lumis_core/phase3_db.py` writes whole JSON documents to Postgres when
`DATABASE_URL` is reachable and falls back to the local SQLite file, so a laptop
run works without Neon. Tests: `python3 tests/test_phase3.py`.
