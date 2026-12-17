"""Runtime hooks the Phase 4 package borrows from the host app.

bot.py owns the agent loop, Telegram, the deterministic automation runner and
the GitHub brain. Phase 4 never imports bot.py (that would be a cycle), so the
host registers the handful of callables it can provide at boot and every module
here reaches them through RUNTIME.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

log = logging.getLogger("luffy.p4")

RUNTIME: Dict[str, Optional[Callable[..., Any]]] = {
    "run_agent_turn": None,   # (chat_id, prompt, max_turns) -> reply text
    "notify": None,           # (chat_id, text) -> None, Telegram delivery
    "run_automation": None,   # (slug, dry_run) -> receipt text
    "fetch": None,            # (url) -> page text for change detection
    "brain_read": None,       # (path, default) -> text
    "brain_write": None,      # (path, text, message) -> bool
    "brain_list": None,       # (folder) -> [names]
    "list_agents": None,      # () -> [{id,name,...}]
    "chat_for_agent": None,   # (agent_id) -> chat key
    "agent_for_chat": None,   # (chat_id) -> agent_id
    "audit": None,            # (chat_id, event, detail) -> None
    "connector_status": None, # () -> {name: bool}
    "automations": None,      # () -> {slug: registry entry}
}


def register(**hooks: Callable[..., Any]) -> None:
    for name, fn in hooks.items():
        if name in RUNTIME and callable(fn):
            RUNTIME[name] = fn


def call(name: str, *args: Any, default: Any = None) -> Any:
    fn = RUNTIME.get(name)
    if not fn:
        return default
    try:
        return fn(*args)
    except Exception as exc:  # a host hook must never take a routine down
        log.warning("phase4 hook %s failed: %s", name, str(exc)[:200])
        return default


def have(name: str) -> bool:
    return bool(RUNTIME.get(name))
