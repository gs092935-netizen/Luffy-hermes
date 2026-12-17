"""The five tools Phase 4 adds to the agent's tool list.

They are grouped by noun with an `op` argument instead of one tool per verb, so
the system prompt grows by five definitions rather than twenty. Every name
starts with `p4_` so the host can route it without touching the existing
dispatch chain.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from . import memory, mcp as mcp_mod, permissions, routines, skills as skills_mod, store

PREFIX = "p4_"

_TOOL_NAMES = ("p4_memory", "p4_routine", "p4_mcp", "p4_skill", "p4_permission")


def specs() -> List[Dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "p4_memory",
                "description": "Persistent memory. op=save stores a standing fact (scope 'bot' for this agent only, 'shared' for every agent), op=recall searches memory, op=forget deletes one entry by id or query, op=md prints the MEMORY.md.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": ["save", "recall", "forget", "md"]},
                        "text": {"type": "string", "description": "The fact to save (op=save)"},
                        "query": {"type": "string", "description": "Search text (op=recall / forget)"},
                        "id": {"type": "string", "description": "Entry id to delete (op=forget)"},
                        "scope": {"type": "string", "enum": ["bot", "shared", "any"], "default": "bot"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "p4_routine",
                "description": "Background routines. op=list shows them with last status, op=create saves one (trigger cron/interval/webhook/event/watch, action prompt/automation/skill/mcp), op=toggle pauses or resumes, op=run fires it now (test=true runs without notifying), op=history shows recent runs.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": ["list", "create", "toggle", "run", "history", "delete"]},
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "bot_id": {"type": "string", "default": "luffy"},
                        "trigger_type": {"type": "string", "enum": ["cron", "interval", "webhook", "event", "watch"]},
                        "time_ist": {"type": "string", "description": "HH:MM IST for cron"},
                        "days": {"type": "array", "items": {"type": "integer"}, "description": "ISO weekdays 1=Mon..7=Sun, omit for every day"},
                        "every_minutes": {"type": "integer"},
                        "url": {"type": "string", "description": "URL for a watch trigger"},
                        "slug": {"type": "string", "description": "Webhook path for a webhook trigger"},
                        "event": {"type": "string", "description": "Event name for an event trigger"},
                        "action_type": {"type": "string", "enum": ["prompt", "automation", "skill", "mcp"]},
                        "prompt": {"type": "string"},
                        "automation": {"type": "string", "description": "Saved automation slug, e.g. agent1_lead_finder"},
                        "skill": {"type": "string"},
                        "mcp_server": {"type": "string"},
                        "mcp_tool": {"type": "string"},
                        "enabled": {"type": "boolean"},
                        "test": {"type": "boolean", "default": False},
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "p4_mcp",
                "description": "MCP servers. op=servers lists registered servers, op=add registers one (transport http or stdio), op=tools handshakes and lists that server's tools, op=call runs one of its tools, op=test re-probes a server.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": ["servers", "add", "tools", "call", "test", "delete"]},
                        "name": {"type": "string"},
                        "id": {"type": "string"},
                        "transport": {"type": "string", "enum": ["http", "stdio"]},
                        "url": {"type": "string"},
                        "command": {"type": "string"},
                        "args": {"type": "array", "items": {"type": "string"}},
                        "server": {"type": "string"},
                        "tool": {"type": "string"},
                        "arguments": {"type": "object"},
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "p4_skill",
                "description": "Reusable skill library. op=list shows saved skills, op=show prints one, op=save stores a new SOP, op=run executes a skill with an argument.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": ["list", "show", "save", "run", "delete"]},
                        "skill": {"type": "string"},
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "args": {"type": "string"},
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "p4_permission",
                "description": "Per-bot connector permissions. op=show lists what a bot may use, op=set allows or denies one connector for one bot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": ["show", "set"]},
                        "bot_id": {"type": "string", "default": "luffy"},
                        "connector": {"type": "string"},
                        "allowed": {"type": "boolean"},
                    },
                    "required": ["op"],
                },
            },
        },
    ]


def is_p4_tool(name: str) -> bool:
    return str(name or "").startswith(PREFIX)


def _bot_from_chat(chat_id: str) -> str:
    from . import ctx

    return str(ctx.call("agent_for_chat", chat_id, default="luffy") or "luffy")


def execute(name: str, args: Dict[str, Any], chat_id: str) -> str:
    args = args or {}
    bot_id = str(args.get("bot_id") or _bot_from_chat(chat_id) or "luffy")
    op = str(args.get("op") or "").strip().lower()

    if name == "p4_memory":
        if op == "save":
            result = memory.save(
                bot_id,
                str(args.get("text") or ""),
                scope=str(args.get("scope") or "bot"),
                tags=args.get("tags") or [],
                source="chat",
            )
            if not result.get("ok"):
                return f"Memory save failed: {result.get('error')}"
            tag = "updated existing" if result.get("deduped") else "saved"
            routines.on_event("memory.saved", {"bot_id": bot_id, "scope": result.get("scope", "bot")})
            return f"Memory {tag} [{result.get('id')}] ({result.get('scope', 'bot')}): {result.get('text')}"
        if op == "recall":
            hits = memory.recall(bot_id, str(args.get("query") or ""), limit=10)
            if not hits:
                return "No memory matches."
            return "\n".join(
                f"- [{e.get('id')}] ({'shared' if e.get('scope') == 'shared' else 'bot'}) {e.get('text')}" for e in hits
            )
        if op == "forget":
            result = memory.forget(
                bot_id,
                entry_id=str(args.get("id") or ""),
                query=str(args.get("query") or ""),
                scope=str(args.get("scope") or "any"),
            )
            if not result.get("removed"):
                return "Nothing matched, nothing forgotten."
            return f"Forgot {result['removed']} memory entr{'y' if result['removed'] == 1 else 'ies'}."
        if op == "md":
            return memory.render_md(bot_id)
        return "p4_memory op must be save, recall, forget or md."

    if name == "p4_routine":
        if op == "list":
            items = routines.list_routines()
            if not items:
                return "No routines yet."
            lines = []
            for r in items:
                trig = r.get("trigger") or {}
                when = trig.get("time_ist") or (f"every {trig.get('every_minutes')}m" if trig.get("every_minutes") else trig.get("slug") or trig.get("url") or trig.get("event") or "")
                lines.append(
                    f"- [{r.get('id')}] {r.get('name')} @{r.get('bot_id')} | {trig.get('type')} {when} | "
                    f"{'ON' if r.get('enabled', True) else 'PAUSED'} | last: {r.get('last_status') or 'never'} {str(r.get('last_run_at') or '')[:16]}"
                )
            return "Routines:\n" + "\n".join(lines)
        if op == "create":
            payload = {
                "id": args.get("id") or "",
                "name": args.get("name") or "",
                "bot_id": bot_id,
                "trigger": {
                    "type": args.get("trigger_type") or "cron",
                    "time_ist": args.get("time_ist") or "09:00",
                    "days": args.get("days") or "*",
                    "every_minutes": args.get("every_minutes"),
                    "url": args.get("url") or "",
                    "slug": args.get("slug") or "",
                    "event": args.get("event") or "",
                },
                "action": {
                    "type": args.get("action_type") or "prompt",
                    "prompt": args.get("prompt") or "",
                    "name": args.get("automation") or "",
                    "skill": args.get("skill") or "",
                    "server": args.get("mcp_server") or "",
                    "tool": args.get("mcp_tool") or "",
                },
                "enabled": args.get("enabled", True),
            }
            result = routines.upsert(payload)
            if not result.get("ok"):
                return f"Routine create failed: {result.get('error')}"
            r = result["routine"]
            trig = r.get("trigger") or {}
            extra = ""
            if trig.get("type") == "webhook":
                extra = f"\nWebhook URL: /api/p4/hooks/{trig.get('slug')} (token {trig.get('token')})"
            return f"Routine `{r['id']}` saved: {trig.get('type')} → {r.get('action', {}).get('type')}{extra}"
        if op == "toggle":
            result = routines.set_enabled(str(args.get("id") or ""), bool(args.get("enabled", True)))
            if not result.get("ok"):
                return "Routine not found."
            return f"Routine `{args.get('id')}` is now {'ON' if result['routine'].get('enabled') else 'PAUSED'}."
        if op == "run":
            record = routines.run_now(str(args.get("id") or ""), trigger="manual", test=bool(args.get("test")))
            if not record.get("ok") and record.get("error") and not record.get("output"):
                return f"Run failed: {record.get('error')}"
            head = f"{'TEST' if record.get('test') else 'RUN'} {record.get('status')} in {record.get('duration_ms')}ms"
            return f"{head}\n{(record.get('output') or record.get('error') or '')[:3000]}"
        if op == "history":
            items = routines.runs(str(args.get("id") or ""), limit=10)
            if not items:
                return "No runs recorded yet."
            return "\n".join(
                f"- {r.get('started_at')} {r.get('trigger')} {r.get('status')} {r.get('duration_ms')}ms {(r.get('error') or r.get('output') or '')[:120]}"
                for r in items
            )
        if op == "delete":
            routines.delete(str(args.get("id") or ""))
            return f"Routine `{args.get('id')}` deleted."
        return "p4_routine op must be list, create, toggle, run, history or delete."

    if name == "p4_mcp":
        if op == "servers":
            servers = mcp_mod.list_servers()
            if not servers:
                return "No MCP servers registered."
            return "\n".join(
                f"- [{s.get('id')}] {s.get('name')} ({s.get('transport')}) "
                f"{'ON' if s.get('enabled', True) else 'OFF'} tools={len(s.get('tools') or [])} "
                f"status={s.get('last_status') or 'unknown'}"
                for s in servers
            )
        if op == "add":
            result = mcp_mod.upsert(
                {
                    "name": args.get("name") or "",
                    "transport": args.get("transport") or "http",
                    "url": args.get("url") or "",
                    "command": args.get("command") or "",
                    "args": args.get("args") or [],
                }
            )
            if not result.get("ok"):
                return f"MCP add failed: {result.get('error')}"
            probe = mcp_mod.probe(result["server"]["id"])
            return (
                f"MCP server `{result['server']['id']}` saved. "
                f"Probe: {'ok' if probe.get('ok') else 'error'} — {probe.get('tool_count', 0)} tools"
                + (f" ({probe.get('error')})" if probe.get("error") else "")
            )
        if op in ("tools", "test"):
            probe = mcp_mod.probe(str(args.get("server") or args.get("id") or ""))
            if not probe.get("ok"):
                return f"MCP probe failed: {probe.get('error')}"
            return f"{probe.get('tool_count')} tools:\n" + "\n".join(
                f"- {t.get('name')}: {t.get('description', '')[:100]}" for t in probe.get("tools", [])
            )
        if op == "call":
            result = mcp_mod.call(
                str(args.get("server") or ""),
                str(args.get("tool") or ""),
                args.get("arguments") or {},
            )
            if not result.get("ok"):
                return f"MCP call failed: {result.get('error') or result.get('text')}"
            return result.get("text") or "(empty result)"
        if op == "delete":
            mcp_mod.delete(str(args.get("id") or ""))
            return f"MCP server `{args.get('id')}` deleted."
        return "p4_mcp op must be servers, add, tools, call, test or delete."

    if name == "p4_skill":
        if op == "list":
            items = skills_mod.list_skills()
            if not items:
                return "No skills saved yet."
            return "\n".join(f"- {i.get('slug')} ({i.get('source')}): {i.get('description', '')[:90]}" for i in items)
        if op == "show":
            skill = skills_mod.get_skill(str(args.get("skill") or ""))
            if not skill:
                return "Skill not found."
            return str(skill.get("body") or "")[:4000]
        if op == "save":
            result = skills_mod.save_skill(
                str(args.get("title") or args.get("skill") or ""),
                str(args.get("body") or ""),
                tags=args.get("tags") or [],
            )
            if not result.get("ok"):
                return f"Skill save failed: {result.get('error')}"
            return f"Skill `{result['skill']['slug']}` saved and mirrored to brain/skills."
        if op == "run":
            result = skills_mod.run_skill(
                str(args.get("skill") or ""),
                str(args.get("args") or ""),
                chat_id,
                bot_id=bot_id,
            )
            if not result.get("ok"):
                return f"Skill run failed: {result.get('error')}"
            return str(result.get("output") or "(no output)")[:4000]
        if op == "delete":
            skills_mod.delete_skill(str(args.get("skill") or ""))
            return f"Skill `{args.get('skill')}` removed from the library."
        return "p4_skill op must be list, show, save, run or delete."

    if name == "p4_permission":
        if op == "show":
            rules = permissions.bot_rules(bot_id)
            lines = [f"@{bot_id} default: {rules.get('default')}"]
            for name_, rule in (rules.get("connectors") or {}).items():
                lines.append(f"- {name_}: {'allow' if rule.get('allowed') else 'deny'}")
            return "\n".join(lines)
        if op == "set":
            result = permissions.set_rule(bot_id, str(args.get("connector") or ""), bool(args.get("allowed", True)))
            if not result.get("ok"):
                return f"Permission update failed: {result.get('error')}"
            return f"@{bot_id} connector `{result['connector']}` is now {'allowed' if result['allowed'] else 'denied'}."
        return "p4_permission op must be show or set."

    return f"Unknown Phase 4 tool: {name}"
