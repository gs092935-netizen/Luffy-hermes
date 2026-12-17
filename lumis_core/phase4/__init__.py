"""Phase 4: memory, routines, connector permissions, MCP and the skill library.

The host app calls four things:

    P4.configure(...)          register the host hooks (agent loop, Telegram, brain)
    P4.start()                 start the routine scheduler thread
    P4.handle_http(...)        dispatch /api/p4/* and /app/routines
    P4.agent_tools()           the five p4_* tool definitions
    P4.execute_tool(...)       run one of those tools
    P4.memory_context(...)     per-bot memory block for the system prompt
    P4.connector_denied(...)   per-bot connector permission check

Everything else lives in the sibling modules and is reachable from here for the
dashboard, the Telegram commands and tests.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import api, ctx, mcp, memory, permissions, routines, skills, store, tools

__all__ = [
    "api",
    "ctx",
    "mcp",
    "memory",
    "permissions",
    "routines",
    "skills",
    "store",
    "tools",
    "configure",
    "start",
    "handle_http",
    "agent_tools",
    "is_agent_tool",
    "execute_tool",
    "memory_context",
    "connector_denied",
    "command",
    "notify",
    "overview",
]


def configure(**hooks: Any) -> None:
    ctx.register(**hooks)


def start() -> None:
    routines.start()


def stop() -> None:
    routines.stop()


def handle_http(handler: Any, path: str, qs: Dict[str, List[str]], method: str = "GET") -> bool:
    return api.handle_http(handler, path, qs, method=method)


def agent_tools() -> List[Dict[str, Any]]:
    return tools.specs()


def is_agent_tool(name: str) -> bool:
    return tools.is_p4_tool(name)


def execute_tool(name: str, args: Dict[str, Any], chat_id: str) -> str:
    return tools.execute(name, args or {}, chat_id)


def memory_context(chat_id: str, query: str = "", limit: int = 8) -> str:
    bot_id = str(ctx.call("agent_for_chat", chat_id, default="luffy") or "luffy")
    try:
        return memory.context_block(bot_id, query, limit=limit)
    except Exception:
        return ""


def connector_denied(bot_id: str, tool_name: str, args: Optional[Dict[str, Any]] = None) -> str:
    try:
        return permissions.connector_denied(bot_id, tool_name, args)
    except Exception:
        return ""


def notify(event: str, payload: Optional[Dict[str, Any]] = None) -> int:
    return routines.on_event(event, payload or {})


def overview() -> Dict[str, Any]:
    return api._overview()


def command(chat_id: str, cmd: str, arg: str) -> str:
    """Telegram / chat command surface: /mem, /routines, /routine, /mcp, /skillx."""
    from . import ctx as _ctx

    bot_id = str(_ctx.call("agent_for_chat", chat_id, default="luffy") or "luffy")
    words = (arg or "").split(maxsplit=1)
    sub = words[0].lower() if words else ""
    rest = words[1].strip() if len(words) > 1 else ""

    if cmd == "/mem":
        if sub == "save" and rest:
            result = memory.save(bot_id, rest, scope="bot", source="chat")
            return f"Saved to @{bot_id} memory." if result.get("ok") else f"Save failed: {result.get('error')}"
        if sub == "shared" and rest:
            result = memory.save(bot_id, rest, scope="shared", source="chat")
            return "Saved to shared memory." if result.get("ok") else f"Save failed: {result.get('error')}"
        if sub == "forget" and rest:
            result = memory.forget(bot_id, query=rest)
            return f"Forgot {result.get('removed', 0)} entries."
        if sub in ("", "show"):
            return memory.render_md(bot_id)[:3800]
        hits = memory.recall(bot_id, arg, limit=8)
        return "\n".join(f"- {h.get('text')}" for h in hits) or "No memory matches."

    if cmd in ("/routines", "/routine"):
        if sub in ("", "list"):
            items = routines.list_routines()
            if not items:
                return "No routines yet. Create one in Settings > Routines, or say: 'daily 6:30 baje leads dhundo'."
            return "Routines:\n" + "\n".join(
                f"- [{r.get('id')}] {r.get('name')} @{r.get('bot_id')} "
                f"{'ON' if r.get('enabled', True) else 'PAUSED'} | last {r.get('last_status') or 'never'}"
                for r in items
            )
        if sub == "pause" and rest:
            routines.set_enabled(rest, False)
            return f"Routine `{rest}` paused."
        if sub == "resume" and rest:
            routines.set_enabled(rest, True)
            return f"Routine `{rest}` resumed."
        if sub == "run" and rest:
            record = routines.run_now(rest, trigger="manual", test=True)
            return f"{record.get('status')} in {record.get('duration_ms')}ms\n{(record.get('output') or record.get('error') or '')[:3000]}"
        if sub == "runs" and rest:
            items = routines.runs(rest, limit=8)
            return "\n".join(f"- {r.get('started_at')} {r.get('trigger')} {r.get('status')}" for r in items) or "No runs yet."
        return "Usage: /routines [list] | /routine pause|resume|run|runs <id>"

    if cmd == "/mcp":
        if sub in ("", "list"):
            servers = mcp.list_servers()
            if not servers:
                return "No MCP servers. Add one in Settings > Routines > MCP."
            return "\n".join(
                f"- [{s.get('id')}] {s.get('name')} ({s.get('transport')}) tools={len(s.get('tools') or [])} {s.get('last_status') or ''}"
                for s in servers
            )
        if sub == "tools" and rest:
            probe = mcp.probe(rest)
            if not probe.get("ok"):
                return f"Probe failed: {probe.get('error')}"
            return "\n".join(f"- {t.get('name')}: {t.get('description', '')[:90]}" for t in probe.get("tools", []))
        return "Usage: /mcp [list] | /mcp tools <server>"

    if cmd == "/skills":
        items = skills.list_skills()
        return "Skills:\n" + "\n".join(f"- {i.get('slug')}" for i in items) if items else "No skills saved."

    return ""
