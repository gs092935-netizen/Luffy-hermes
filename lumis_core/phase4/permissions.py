"""Per-bot connector permissions.

A bot can be given or denied a connector on its own: Luffy may keep Gmail while
a research bot is limited to the web, and a client-facing bot may be denied
outbound mail entirely. The default for a bot with no explicit rule is "allow",
so adding this layer never silently breaks an agent that already worked.

Rules are checked on every tool call the host routes through
`connector_denied()`, which returns a human reason when the call must stop.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from . import store

KEY = "p4:permissions:v1"
CACHE_TTL = 20.0
_cache: Dict[str, Any] = {"doc": None, "ts": 0.0}

CONNECTORS: List[Dict[str, str]] = [
    {"name": "gmail", "label": "Gmail", "kind": "app"},
    {"name": "googlesheets", "label": "Google Sheets", "kind": "app"},
    {"name": "googlecalendar", "label": "Google Calendar", "kind": "app"},
    {"name": "googledrive", "label": "Google Drive", "kind": "app"},
    {"name": "github", "label": "GitHub", "kind": "app"},
    {"name": "slack", "label": "Slack", "kind": "app"},
    {"name": "notion", "label": "Notion", "kind": "app"},
    {"name": "telegram", "label": "Telegram", "kind": "app"},
    {"name": "instagram", "label": "Instagram", "kind": "app"},
    {"name": "linkedin", "label": "LinkedIn", "kind": "app"},
    {"name": "daytona", "label": "Cloud computer", "kind": "runtime"},
    {"name": "web", "label": "Live web", "kind": "runtime"},
    {"name": "vault", "label": "Secret vault", "kind": "runtime"},
    {"name": "memory", "label": "Memory", "kind": "runtime"},
    {"name": "mcp", "label": "MCP servers", "kind": "runtime"},
    {"name": "automation", "label": "Automations", "kind": "runtime"},
]

_CONNECTOR_NAMES = {c["name"] for c in CONNECTORS}

_APP_PREFIXES = {
    "GMAIL": "gmail",
    "GOOGLESHEETS": "googlesheets",
    "GOOGLE_SHEETS": "googlesheets",
    "SHEETS": "googlesheets",
    "GOOGLECALENDAR": "googlecalendar",
    "GOOGLE_CALENDAR": "googlecalendar",
    "CALENDAR": "googlecalendar",
    "GOOGLEDRIVE": "googledrive",
    "GOOGLE_DRIVE": "googledrive",
    "DRIVE": "googledrive",
    "GITHUB": "github",
    "SLACK": "slack",
    "NOTION": "notion",
    "TELEGRAM": "telegram",
    "INSTAGRAM": "instagram",
    "LINKEDIN": "linkedin",
    "TWITTER": "twitter",
    "YOUTUBE": "youtube",
}

_TOOL_CONNECTORS = {
    "web_search": "web",
    "fetch_web": "web",
    "fetch_reddit": "web",
    "fetch_youtube_transcript": "web",
    "daytona_exec": "daytona",
    "daytona_python": "daytona",
    "vault_read": "vault",
    "vault_write": "vault",
    "vault_search": "vault",
    "memory_save": "memory",
    "memory_search": "memory",
    "run_automation": "automation",
    "create_automation": "automation",
    "toggle_automation": "automation",
    "list_automations": "automation",
}


def _empty() -> Dict[str, Any]:
    return {"bots": {}, "updated_at": store.iso_now()}


def _doc() -> Dict[str, Any]:
    """Rules change rarely and are read on every tool call, so keep them briefly."""
    now = time.time()
    cached = _cache.get("doc")
    if isinstance(cached, dict) and (now - float(_cache.get("ts") or 0)) < CACHE_TTL:
        return cached
    doc = store.get(KEY, None)
    if not isinstance(doc, dict):
        doc = _empty()
    doc.setdefault("bots", {})
    _cache["doc"] = doc
    _cache["ts"] = now
    return doc


def _invalidate() -> None:
    _cache["doc"] = None
    _cache["ts"] = 0.0


def bot_rules(bot_id: str) -> Dict[str, Any]:
    doc = _doc()
    rules = doc["bots"].get(bot_id) or {}
    return {
        "bot_id": bot_id,
        "default": rules.get("default", "allow"),
        "connectors": rules.get("connectors", {}),
        "updated_at": rules.get("updated_at", ""),
    }


def set_rule(bot_id: str, connector: str, allowed: bool, scopes: Optional[List[str]] = None) -> Dict[str, Any]:
    connector = re.sub(r"[^a-z0-9_-]", "", str(connector or "").lower())
    if connector not in _CONNECTOR_NAMES:
        return {"ok": False, "error": f"unknown connector '{connector}'"}

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["bots"].setdefault(bot_id, {"default": "allow", "connectors": {}})
        entry.setdefault("connectors", {})[connector] = {
            "allowed": bool(allowed),
            "scopes": [str(s)[:40] for s in (scopes or [])][:12],
            "updated_at": store.iso_now(),
        }
        entry["updated_at"] = store.iso_now()
        doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    _invalidate()
    return {"ok": True, "bot_id": bot_id, "connector": connector, "allowed": bool(allowed)}


def set_default(bot_id: str, policy: str) -> Dict[str, Any]:
    policy = "allow" if str(policy).lower() != "deny" else "deny"

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["bots"].setdefault(bot_id, {"connectors": {}})
        entry["default"] = policy
        entry["updated_at"] = store.iso_now()
        doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    _invalidate()
    return {"ok": True, "bot_id": bot_id, "default": policy}


def allowed(bot_id: str, connector: str) -> bool:
    rules = bot_rules(bot_id)
    explicit = (rules["connectors"] or {}).get(connector)
    if explicit is not None:
        return bool(explicit.get("allowed"))
    return rules.get("default", "allow") == "allow"


def connector_for_tool(tool_name: str, args: Optional[Dict[str, Any]] = None) -> str:
    """Which connector a tool call touches, for permission checks."""
    args = args or {}
    name = str(tool_name or "")
    if name.startswith("composio"):
        action = str(args.get("action_name") or "").upper()
        for prefix, connector in _APP_PREFIXES.items():
            if action.startswith(prefix + "_"):
                return connector
        app = re.sub(r"[^a-z0-9_]", "", str(args.get("app_name") or "").lower())
        if app in _CONNECTOR_NAMES:
            return app
        return "composio"
    if name.startswith("p4_mcp"):
        return "mcp"
    if name.startswith("p4_memory"):
        return "memory"
    if name.startswith("p4_routine"):
        return "automation"
    return _TOOL_CONNECTORS.get(name, "")


def connector_denied(bot_id: str, tool_name: str, args: Optional[Dict[str, Any]] = None) -> str:
    """Empty string when the call may proceed, otherwise the reason it may not."""
    connector = connector_for_tool(tool_name, args)
    if not connector or not bot_id:
        return ""
    if allowed(bot_id, connector):
        return ""
    return (
        f"PERMISSION_DENIED: bot @{bot_id} is not allowed to use the {connector} connector. "
        f"Ask the boss to enable it in Settings > Routines > Permissions."
    )


def overview(bot_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    doc = _doc()
    bots = sorted(set(list(doc["bots"].keys()) + list(bot_ids or [])))
    return {
        "connectors": CONNECTORS,
        "bots": {bot: bot_rules(bot) for bot in bots},
        "updated_at": doc.get("updated_at", ""),
    }
