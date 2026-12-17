"""HTTP surface for Phase 4.

The host hands every request to `handle_http()` before its own routes run. When
this module returns True the response has already been written, so bot.py only
needs one dispatch line per HTTP verb.

Endpoints (all under the dashboard key unless stated):

  GET  /api/p4/overview
  GET  /api/p4/memory?bot=luffy            entries for a bot plus shared
  GET  /api/p4/memory/md?bot=luffy         that bot's rendered MEMORY.md
  POST /api/p4/memory                      save / forget
  GET  /api/p4/routines?bot=               routines plus automation mirror
  POST /api/p4/routines                    create or update
  POST /api/p4/routines/<id>/<action>      pause | resume | test | run | delete
  GET  /api/p4/routines/<id>/runs          run history
  POST /api/p4/hooks/<slug>                inbound webhook (slug token or key)
  GET  /api/p4/permissions?bot=
  POST /api/p4/permissions                 set one connector rule or the default
  GET  /api/p4/mcp                         servers
  POST /api/p4/mcp                         add or update a server
  POST /api/p4/mcp/call                    call one tool
  POST /api/p4/mcp/<id>/<action>           test | toggle | delete
  GET  /api/p4/skills                      library plus brain skills
  POST /api/p4/skills                      save a skill
  POST /api/p4/skills/<slug>/<action>      run | delete
"""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from . import memory, mcp as mcp_mod, permissions, routines, skills as skills_mod, store

log = logging.getLogger("luffy.p4.api")

PREFIX = "/api/p4"
MAX_BODY = 262144


def _json(handler: Any, payload: Any, status: int = 200) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _text(handler: Any, payload: str, ctype: str = "text/plain; charset=utf-8", status: int = 200) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(payload.encode("utf-8"))


def _read_body(handler: Any) -> Dict[str, Any]:
    try:
        length = int(handler.headers.get("Content-Length", "0") or "0")
    except Exception:
        length = 0
    if length <= 0:
        return {}
    try:
        raw = handler.rfile.read(min(length, MAX_BODY)).decode("utf-8", errors="replace")
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _qs_one(qs: Dict[str, List[str]], name: str, default: str = "") -> str:
    values = qs.get(name) or []
    return str(values[0]) if values else default


def _bot(qs: Dict[str, List[str]], body: Optional[Dict[str, Any]] = None) -> str:
    raw = (body or {}).get("bot") or _qs_one(qs, "bot", "luffy")
    return re.sub(r"[^a-z0-9_-]", "", str(raw).lower())[:32] or "luffy"


def _automations_mirror() -> List[Dict[str, Any]]:
    """The existing deterministic automations, shown beside routines."""
    from . import ctx

    registry = ctx.call("automations", default={}) or {}
    out = []
    for slug, entry in (registry or {}).items():
        if not isinstance(entry, dict):
            continue
        out.append(
            {
                "id": f"auto:{slug}",
                "name": slug,
                "bot_id": "luffy",
                "kind": "automation",
                "enabled": bool(entry.get("enabled", True)),
                "trigger": {"type": "cron", "time_ist": entry.get("time_ist", "06:30")},
                "action": {"type": "automation", "name": slug},
                "last_status": entry.get("last_status", ""),
                "last_run_at": entry.get("last_run_ist", ""),
                "last_output": "",
                "run_count": 0,
                "fail_count": 0,
                "description": str(entry.get("description") or "")[:200],
                "receipt": entry.get("last_receipt"),
            }
        )
    return out


def _overview() -> Dict[str, Any]:
    from . import ctx

    agents = ctx.call("list_agents", default=[]) or []
    bot_ids = [str(a.get("id")) for a in agents if isinstance(a, dict) and a.get("id")]
    return {
        "ok": True,
        "version": "phase4",
        "store": store.stats(),
        "memory": memory.stats(),
        "routines": routines.stats(),
        "mcp": mcp_mod.stats(),
        "skills": skills_mod.stats(),
        "permissions": {
            "bots": len(permissions.overview(bot_ids).get("bots", {})),
            "connectors": len(permissions.CONNECTORS),
        },
        "bots": bot_ids,
        "time": store.now_ist(),
    }


def _memory_payload(bot_id: str) -> Dict[str, Any]:
    entries = memory.entries(bot_id)
    return {
        "ok": True,
        "bot": bot_id,
        "entries": entries,
        "counts": {
            "bot": len([e for e in entries if e.get("scope") == "bot"]),
            "shared": len([e for e in entries if e.get("scope") == "shared"]),
        },
        "stats": memory.stats(),
    }


def handle_http(handler: Any, path: str, qs: Dict[str, List[str]], method: str = "GET") -> bool:
    """Return True when this request belonged to Phase 4."""
    if not path.startswith(PREFIX):
        return False

    tail = path[len(PREFIX) :].strip("/")
    parts = [p for p in tail.split("/") if p]

    # Inbound webhooks authenticate with their own slug token, or the dashboard key.
    if method == "POST" and parts[:1] == ["hooks"] and len(parts) == 2:
        body = _read_body(handler)
        slug = re.sub(r"[^a-z0-9_-]", "", parts[1].lower())
        token = _qs_one(qs, "token") or str(body.get("token") or "")
        key_ok = bool(getattr(handler, "_check_key", None) and handler._check_key(qs))
        match = next(
            (
                r
                for r in routines.list_routines()
                if (r.get("trigger") or {}).get("type") == "webhook"
                and (r.get("trigger") or {}).get("slug") == slug
            ),
            None,
        )
        if not match:
            _json(handler, {"ok": False, "error": f"no routine listening on '{slug}'"}, 404)
            return True
        expected = str((match.get("trigger") or {}).get("token") or "")
        if not key_ok and (not expected or token != expected):
            _json(handler, {"ok": False, "error": "bad webhook token"}, 403)
            return True
        payload = {k: v for k, v in body.items() if k != "token"}
        routines.run_async(str(match.get("id")), trigger="webhook", payload=payload)
        _json(handler, {"ok": True, "routine": match.get("id"), "accepted": True}, 202)
        return True

    key_ok = bool(getattr(handler, "_check_key", None) and handler._check_key(qs))
    if not key_ok:
        _json(handler, {"ok": False, "error": "403 Forbidden"}, 403)
        return True

    try:
        if method == "GET":
            if not parts or parts == ["overview"]:
                _json(handler, _overview())
                return True
            if parts[:1] == ["memory"] and len(parts) >= 2 and parts[1] == "md":
                _text(handler, memory.render_md(_bot(qs)), "text/markdown; charset=utf-8")
                return True
            if parts[:1] == ["memory"]:
                _json(handler, _memory_payload(_bot(qs)))
                return True
            if parts[:1] == ["routines"]:
                if len(parts) == 3 and parts[2] == "runs":
                    _json(handler, {"ok": True, "runs": routines.runs(parts[1], limit=25)})
                    return True
                items = routines.list_routines()
                bot = _bot(qs)
                if _qs_one(qs, "bot"):
                    items = [r for r in items if r.get("bot_id") == bot]
                _json(
                    handler,
                    {
                        "ok": True,
                        "routines": items,
                        "automations": _automations_mirror(),
                        "stats": routines.stats(),
                        "trigger_types": list(routines.TRIGGER_TYPES),
                        "action_types": list(routines.ACTION_TYPES),
                        "events": list(routines.EVENTS),
                    },
                )
                return True
            if parts[:1] == ["permissions"]:
                from . import ctx

                agents = ctx.call("list_agents", default=[]) or []
                bot_ids = [str(a.get("id")) for a in agents if isinstance(a, dict) and a.get("id")]
                _json(handler, dict(_overview_permissions(bot_ids), ok=True))
                return True
            if parts[:1] == ["mcp"]:
                if len(parts) == 2 and parts[1] == "tools":
                    _json(handler, {"ok": True, "servers": mcp_mod.list_servers()})
                    return True
                _json(handler, {"ok": True, "servers": mcp_mod.list_servers(), "stats": mcp_mod.stats()})
                return True
            if parts[:1] == ["skills"]:
                if len(parts) == 2:
                    skill = skills_mod.get_skill(parts[1])
                    if not skill:
                        _json(handler, {"ok": False, "error": "skill not found"}, 404)
                        return True
                    _json(handler, {"ok": True, "skill": skill})
                    return True
                _json(handler, {"ok": True, "skills": skills_mod.list_skills(), "stats": skills_mod.stats()})
                return True
            _json(handler, {"ok": False, "error": "unknown p4 route"}, 404)
            return True

        if method == "POST":
            body = _read_body(handler)
            if parts[:1] == ["memory"]:
                action = str(body.get("action") or "save").lower()
                bot = _bot(qs, body)
                if action == "forget":
                    result = memory.forget(
                        bot,
                        entry_id=str(body.get("id") or ""),
                        query=str(body.get("query") or ""),
                        scope=str(body.get("scope") or "any"),
                    )
                    _json(handler, dict(result, ok=bool(result.get("removed"))))
                    return True
                result = memory.save(
                    bot,
                    str(body.get("text") or ""),
                    scope=str(body.get("scope") or "bot"),
                    tags=body.get("tags") or [],
                    source=str(body.get("source") or "dashboard"),
                )
                if result.get("ok"):
                    routines.on_event("memory.saved", {"bot_id": bot, "scope": result.get("scope", "bot")})
                _json(handler, dict(result, memory=_memory_payload(bot)))
                return True
            if parts[:1] == ["routines"]:
                if len(parts) == 3:
                    routine_id, action = parts[1], parts[2].lower()
                    if action in ("pause", "resume"):
                        _json(handler, dict(routines.set_enabled(routine_id, action == "resume"), ok=True))
                        return True
                    if action == "delete":
                        _json(handler, dict(routines.delete(routine_id), ok=True))
                        return True
                    if action == "test":
                        _json(handler, routines.run_now(routine_id, trigger="manual", test=True))
                        return True
                    if action == "run":
                        _json(handler, routines.run_now(routine_id, trigger="manual", test=bool(body.get("test"))))
                        return True
                    _json(handler, {"ok": False, "error": f"unknown action '{action}'"}, 400)
                    return True
                result = routines.upsert(body)
                _json(handler, result, 200 if result.get("ok") else 400)
                return True
            if parts[:1] == ["permissions"]:
                bot = _bot(qs, body)
                if body.get("default") is not None:
                    _json(handler, permissions.set_default(bot, str(body.get("default"))))
                    return True
                result = permissions.set_rule(
                    bot,
                    str(body.get("connector") or ""),
                    bool(body.get("allowed", True)),
                    scopes=body.get("scopes") or [],
                )
                _json(handler, result, 200 if result.get("ok") else 400)
                return True
            if parts[:1] == ["mcp"]:
                if len(parts) == 3:
                    server_id, action = parts[1], parts[2].lower()
                    if action in ("test", "refresh"):
                        _json(handler, mcp_mod.probe(server_id))
                        return True
                    if action == "toggle":
                        _json(handler, mcp_mod.toggle(server_id, bool(body.get("enabled", True))))
                        return True
                    if action == "delete":
                        _json(handler, mcp_mod.delete(server_id))
                        return True
                    _json(handler, {"ok": False, "error": f"unknown action '{action}'"}, 400)
                    return True
                if len(parts) == 2 and parts[1] == "call":
                    _json(handler, mcp_mod.call(str(body.get("server") or ""), str(body.get("tool") or ""), body.get("arguments") or {}))
                    return True
                result = mcp_mod.upsert(body)
                if result.get("ok") and body.get("probe", True):
                    probe = mcp_mod.probe(result["server"]["id"])
                    result["probe"] = probe
                _json(handler, result, 200 if result.get("ok") else 400)
                return True
            if parts[:1] == ["skills"]:
                if len(parts) == 3:
                    slug, action = parts[1], parts[2].lower()
                    if action == "run":
                        _json(handler, skills_mod.run_skill(slug, str(body.get("args") or ""), str(body.get("chat_id") or ""), test=bool(body.get("test"))))
                        return True
                    if action == "delete":
                        _json(handler, skills_mod.delete_skill(slug))
                        return True
                    _json(handler, {"ok": False, "error": f"unknown action '{action}'"}, 400)
                    return True
                result = skills_mod.save_skill(
                    str(body.get("title") or body.get("slug") or ""),
                    str(body.get("body") or ""),
                    tags=body.get("tags") or [],
                    description=str(body.get("description") or ""),
                )
                _json(handler, result, 200 if result.get("ok") else 400)
                return True
            _json(handler, {"ok": False, "error": "unknown p4 route"}, 404)
            return True

        _json(handler, {"ok": False, "error": "method not allowed"}, 405)
        return True
    except Exception as exc:  # never take the app down for a phase 4 route
        log.warning("phase4 api %s %s failed: %s", method, path, str(exc)[:200])
        _json(handler, {"ok": False, "error": str(exc)[:200]}, 500)
        return True


def _overview_permissions(bot_ids: List[str]) -> Dict[str, Any]:
    return permissions.overview(bot_ids)
