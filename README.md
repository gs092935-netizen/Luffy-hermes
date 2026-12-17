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
