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
