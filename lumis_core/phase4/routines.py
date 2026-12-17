"""Background routines: triggers, runs, history, pause and test.

A routine is a saved "when X, do Y" pair. Five triggers:

  cron      daily / weekday time in IST, with a catch-up window
  interval  every N minutes
  webhook   an inbound POST to /api/p4/hooks/<slug>
  event     an internal event such as memory.saved or routine.failed
  watch     a URL whose content hash changed

and four actions: a free-text prompt to the bot, a saved deterministic
automation (the lead finder and friends, which keep their RECEIPT_JSON
contract), a saved skill, or one tool on an MCP server.

Every run is recorded with its status, duration and output, so the dashboard can
show real history instead of a hopeful "last run: OK".
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from . import ctx, memory, mcp as mcp_mod, skills as skills_mod, store

log = logging.getLogger("luffy.p4.routines")

KEY = "p4:routines:v1"
RUNS_PREFIX = "p4:runs:v1:"
MAX_RUNS = 25
TICK_SECONDS = 20

IST = timezone(timedelta(hours=5, minutes=30))

TRIGGER_TYPES = ("cron", "interval", "webhook", "event", "watch")
ACTION_TYPES = ("prompt", "automation", "skill", "mcp")
EVENTS = (
    "message.received",
    "routine.finished",
    "routine.failed",
    "memory.saved",
    "mcp.connected",
    "agent.created",
)

_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_thread: Optional[threading.Thread] = None
_stop = threading.Event()


def _empty() -> Dict[str, Any]:
    return {"items": {}, "updated_at": store.iso_now()}


def _doc() -> Dict[str, Any]:
    doc = store.get(KEY, None)
    if not isinstance(doc, dict):
        return _empty()
    doc.setdefault("items", {})
    return doc


def _lock_for(routine_id: str) -> threading.Lock:
    with _locks_guard:
        if routine_id not in _locks:
            _locks[routine_id] = threading.Lock()
        return _locks[routine_id]


def _rid(name: str) -> str:
    base = re.sub(r"[^a-z0-9_-]", "-", (name or "").strip().lower()).strip("-")[:32]
    return base or ("rt-" + uuid.uuid4().hex[:6])


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def _clean_trigger(trigger: Dict[str, Any], name: str) -> Dict[str, Any]:
    kind = str((trigger or {}).get("type") or "cron").lower()
    if kind not in TRIGGER_TYPES:
        kind = "cron"
    out: Dict[str, Any] = {"type": kind}
    if kind == "cron":
        raw = str(trigger.get("time_ist") or "09:00").strip()
        if not re.match(r"^\d{1,2}:\d{2}$", raw):
            raw = "09:00"
        hh, mm = raw.split(":")
        out["time_ist"] = f"{int(hh):02d}:{int(mm):02d}"
        days = trigger.get("days", "*")
        if isinstance(days, list) and days:
            out["days"] = sorted({int(d) for d in days if str(d).isdigit() and 1 <= int(d) <= 7})
        else:
            out["days"] = "*"
        out["catchup_minutes"] = max(1, min(120, int(trigger.get("catchup_minutes") or 15)))
    elif kind == "interval":
        out["every_minutes"] = max(5, min(10080, int(trigger.get("every_minutes") or 60)))
    elif kind == "webhook":
        slug = re.sub(r"[^a-z0-9_-]", "-", str(trigger.get("slug") or name).lower()).strip("-")[:40]
        out["slug"] = slug or ("hook-" + uuid.uuid4().hex[:6])
        out["token"] = str(trigger.get("token") or uuid.uuid4().hex[:16])
    elif kind == "event":
        event = str(trigger.get("event") or "routine.finished").strip()
        out["event"] = event if event in EVENTS else "routine.finished"
    elif kind == "watch":
        out["url"] = str(trigger.get("url") or "").strip()[:500]
        out["interval_minutes"] = max(5, min(1440, int(trigger.get("interval_minutes") or 60)))
        out["mode"] = "hash"
    return out


def _clean_action(action: Dict[str, Any]) -> Dict[str, Any]:
    kind = str((action or {}).get("type") or "prompt").lower()
    if kind not in ACTION_TYPES:
        kind = "prompt"
    out: Dict[str, Any] = {"type": kind}
    if kind == "prompt":
        out["prompt"] = str(action.get("prompt") or "").strip()[:4000]
    elif kind == "automation":
        out["name"] = re.sub(r"[^a-zA-Z0-9_-]", "", str(action.get("name") or ""))[:60]
    elif kind == "skill":
        out["skill"] = skills_mod.slugify(str(action.get("skill") or ""))
        out["args"] = str(action.get("args") or "").strip()[:1000]
    elif kind == "mcp":
        out["server"] = str(action.get("server") or "").strip()[:60]
        out["tool"] = str(action.get("tool") or "").strip()[:80]
        args = action.get("args")
        out["args"] = args if isinstance(args, dict) else {}
    return out


def upsert(payload: Dict[str, Any]) -> Dict[str, Any]:
    name = str(payload.get("name") or "").strip()[:80]
    if not name:
        return {"ok": False, "error": "name required"}
    trigger = _clean_trigger(payload.get("trigger") or {}, name)
    action = _clean_action(payload.get("action") or {})
    if action["type"] == "prompt" and not action.get("prompt"):
        return {"ok": False, "error": "prompt action needs a prompt"}
    if action["type"] == "automation" and not action.get("name"):
        return {"ok": False, "error": "automation action needs a name"}
    if action["type"] == "skill" and not action.get("skill"):
        return {"ok": False, "error": "skill action needs a skill"}
    if action["type"] == "mcp" and not (action.get("server") and action.get("tool")):
        return {"ok": False, "error": "mcp action needs server and tool"}
    if trigger["type"] == "watch" and not trigger.get("url", "").startswith("http"):
        return {"ok": False, "error": "watch trigger needs an http(s) url"}
    routine_id = str(payload.get("id") or "").strip() or _rid(name)
    bot_id = re.sub(r"[^a-z0-9_-]", "", str(payload.get("bot_id") or "luffy").lower())[:32] or "luffy"
    result: Dict[str, Any] = {}

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        existing = doc["items"].get(routine_id, {})
        entry = {
            "id": routine_id,
            "name": name,
            "bot_id": bot_id,
            "description": str(payload.get("description") or "")[:300],
            "enabled": bool(payload.get("enabled", existing.get("enabled", True))),
            "notify": bool(payload.get("notify", existing.get("notify", True))),
            "trigger": trigger,
            "action": action,
            "state": existing.get("state", {}),
            "run_count": int(existing.get("run_count") or 0),
            "fail_count": int(existing.get("fail_count") or 0),
            "last_run_at": existing.get("last_run_at", ""),
            "last_status": existing.get("last_status", ""),
            "last_output": existing.get("last_output", ""),
            "created_at": existing.get("created_at", store.iso_now()),
            "updated_at": store.iso_now(),
        }
        doc["items"][routine_id] = entry
        doc["updated_at"] = store.iso_now()
        result.update(entry)
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": True, "routine": result}


def get(routine_id: str) -> Optional[Dict[str, Any]]:
    return _doc()["items"].get(routine_id)


def list_routines() -> List[Dict[str, Any]]:
    return sorted(_doc()["items"].values(), key=lambda r: (r.get("bot_id", ""), r.get("name", "")))


def delete(routine_id: str) -> Dict[str, Any]:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        doc["items"].pop(routine_id, None)
        doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    store.put(RUNS_PREFIX + routine_id, [])
    return {"ok": get(routine_id) is None}


def set_enabled(routine_id: str, enabled: bool) -> Dict[str, Any]:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["items"].get(routine_id)
        if entry:
            entry["enabled"] = bool(enabled)
            entry["updated_at"] = store.iso_now()
            doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    entry = get(routine_id)
    return {"ok": bool(entry), "routine": entry}


def runs(routine_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    data = store.get(RUNS_PREFIX + routine_id, [])
    if not isinstance(data, list):
        return []
    return data[-limit:][::-1]


def _append_run(routine_id: str, record: Dict[str, Any]) -> None:
    def mutate(current: Any) -> List[Dict[str, Any]]:
        items = current if isinstance(current, list) else []
        items.append(record)
        return items[-MAX_RUNS:]

    store.update(RUNS_PREFIX + routine_id, [], mutate)


def _patch_routine(routine_id: str, patch: Dict[str, Any]) -> None:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["items"].get(routine_id)
        if entry:
            entry.update(patch)
            entry["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)


def _touch_state(routine_id: str, patch: Dict[str, Any]) -> None:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["items"].get(routine_id)
        if entry:
            state = entry.get("state") or {}
            state.update(patch)
            entry["state"] = state
        return doc

    store.update(KEY, _empty(), mutate)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
def _chat_for(routine: Dict[str, Any]) -> str:
    bot_id = routine.get("bot_id") or "luffy"
    chat_id = ctx.call("chat_for_agent", bot_id, default="")
    return str(chat_id or "")


AGENT_FAILURE_MARKERS = (
    "LLM call failed",
    "provider reachable nahi",
    "no provider configured",
    "LLM HTTP",
)


def _agent_failed(output: str) -> bool:
    """The agent loop reports some failures as text instead of raising."""
    head = (output or "")[:300]
    return any(marker.lower() in head.lower() for marker in AGENT_FAILURE_MARKERS)


def _action_prompt(routine: Dict[str, Any], payload: Optional[Dict[str, Any]], test: bool) -> str:
    action = routine.get("action") or {}
    prefix = f"[Routine: {routine.get('name')} · {action.get('type')}]\n"
    if test:
        prefix = "[TEST RUN — do not send external messages]\n" + prefix
    if payload:
        prefix += "Trigger payload: " + json.dumps(payload, ensure_ascii=False)[:800] + "\n"
    return prefix + str(action.get("prompt") or "")


def execute(routine: Dict[str, Any], trigger: str = "manual", payload: Optional[Dict[str, Any]] = None, test: bool = False) -> Dict[str, Any]:
    """Run one routine once and record the result."""
    routine_id = str(routine.get("id") or "")
    if not routine_id:
        return {"ok": False, "error": "routine has no id"}
    lock = _lock_for(routine_id)
    if not lock.acquire(blocking=False):
        return {"ok": False, "error": "already running", "skipped": True}

    started = time.time()
    run_id = "run-" + uuid.uuid4().hex[:8]
    action = routine.get("action") or {}
    bot_id = routine.get("bot_id") or "luffy"
    chat_id = _chat_for(routine)
    output = ""
    error = ""
    receipt: Any = None
    status = "success"
    try:
        if action.get("type") == "automation":
            name = str(action.get("name") or "")
            output = ctx.call("run_automation", name, bool(test), default="") or ""
            if not output:
                error = f"automation '{name}' returned nothing"
            else:
                match = re.search(r"<<<RECEIPT_JSON>>>\s*(\{.*?\})\s*<<<END_RECEIPT_JSON>>>", output, re.S)
                if match:
                    try:
                        receipt = json.loads(match.group(1))
                    except Exception:
                        receipt = None
                if "ERROR" in output[:400].upper() and not receipt:
                    error = output[:300]
        elif action.get("type") == "skill":
            result = skills_mod.run_skill(
                str(action.get("skill") or ""),
                str(action.get("args") or ""),
                chat_id,
                bot_id=bot_id,
                test=test,
            )
            output = str(result.get("output") or "")
            if not result.get("ok"):
                error = str(result.get("error") or "skill failed")
        elif action.get("type") == "mcp":
            result = mcp_mod.call(str(action.get("server") or ""), str(action.get("tool") or ""), action.get("args") or {})
            output = str(result.get("text") or result.get("error") or "")
            if not result.get("ok"):
                error = str(result.get("error") or "mcp call failed")
        else:
            prompt = _action_prompt(routine, payload, test)
            output = ctx.call("run_agent_turn", chat_id, prompt, 6, default="") or ""
            if not output:
                error = "agent returned nothing"
            elif _agent_failed(output):
                error = output[:300]
    except Exception as exc:  # a failing routine must not kill the scheduler
        error = str(exc)[:300]
        log.warning("routine %s failed: %s", routine_id, error)
    finally:
        lock.release()

    if error:
        status = "error"
    duration_ms = int((time.time() - started) * 1000)
    record = {
        "id": run_id,
        "routine_id": routine_id,
        "routine_name": routine.get("name", ""),
        "bot_id": bot_id,
        "trigger": "test" if test else trigger,
        "status": status,
        "started_at": store.iso_now(),
        "duration_ms": duration_ms,
        "output": output[:4000],
        "receipt": receipt,
        "error": error,
        "test": bool(test),
    }
    _append_run(routine_id, record)
    patch: Dict[str, Any] = {
        "last_run_at": record["started_at"],
        "last_status": status,
        "last_output": output[:600],
        "run_count": int(routine.get("run_count") or 0) + 1,
    }
    if status == "error":
        patch["fail_count"] = int(routine.get("fail_count") or 0) + 1
    _patch_routine(routine_id, patch)

    if not test and routine.get("notify", True) and chat_id and output:
        if "NO_ALERT" not in output.upper() and "SILENT_OK" not in output.upper():
            ctx.call("notify", chat_id, f"[Routine: {routine.get('name')}]\n{output[:3000]}")
    ctx.call("audit", chat_id, f"routine:{status}", f"{routine_id} {record['trigger']} {duration_ms}ms")

    if status == "error":
        on_event("routine.failed", {"routine_id": routine_id, "name": routine.get("name", ""), "error": error}, skip=routine_id)
    else:
        on_event("routine.finished", {"routine_id": routine_id, "name": routine.get("name", "")}, skip=routine_id)
    return dict(record, ok=status == "success")


def run_async(routine_id: str, trigger: str = "manual", payload: Optional[Dict[str, Any]] = None, test: bool = False) -> Dict[str, Any]:
    routine = get(routine_id)
    if not routine:
        return {"ok": False, "error": "routine not found"}

    def _work() -> None:
        execute(routine, trigger=trigger, payload=payload, test=test)

    threading.Thread(target=_work, daemon=True).start()
    return {"ok": True, "queued": routine_id, "trigger": trigger, "test": test}


def run_now(routine_id: str, trigger: str = "manual", test: bool = False, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Synchronous run for the Test button and the agent tool."""
    routine = get(routine_id)
    if not routine:
        return {"ok": False, "error": "routine not found"}
    return execute(routine, trigger=trigger, payload=payload, test=test)


def on_event(event: str, payload: Optional[Dict[str, Any]] = None, skip: str = "") -> int:
    """Fan an internal event out to every routine listening for it."""
    fired = 0
    for routine in list_routines():
        if not routine.get("enabled", True) or routine.get("id") == skip:
            continue
        trigger = routine.get("trigger") or {}
        if trigger.get("type") != "event" or trigger.get("event") != event:
            continue
        run_async(str(routine.get("id")), trigger="event", payload={"event": event, **(payload or {})})
        fired += 1
    return fired


# ---------------------------------------------------------------------------
# Trigger evaluation
# ---------------------------------------------------------------------------
def _cron_due(routine: Dict[str, Any], now: datetime) -> bool:
    trigger = routine.get("trigger") or {}
    state = routine.get("state") or {}
    if state.get("last_run_date") == now.strftime("%Y-%m-%d"):
        return False
    raw = str(trigger.get("time_ist") or "09:00")
    try:
        hh, mm = [int(x) for x in raw.split(":")]
    except Exception:
        return False
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    delta = (now - target).total_seconds()
    catchup = int(trigger.get("catchup_minutes") or 15) * 60
    if not (0 <= delta <= catchup):
        return False
    days = trigger.get("days", "*")
    if isinstance(days, list) and days and now.isoweekday() not in days:
        return False
    return True


def _interval_due(routine: Dict[str, Any], now_ts: float) -> bool:
    trigger = routine.get("trigger") or {}
    state = routine.get("state") or {}
    every = int(trigger.get("every_minutes") or 60) * 60
    last = float(state.get("last_run_ts") or 0)
    if not last:
        return True
    return (now_ts - last) >= every


def _watch_due(routine: Dict[str, Any], now_ts: float) -> bool:
    trigger = routine.get("trigger") or {}
    state = routine.get("state") or {}
    every = int(trigger.get("interval_minutes") or 60) * 60
    last = float(state.get("last_checked_ts") or 0)
    return (now_ts - last) >= every


def check_watch(routine: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch a watched URL, compare its hash and run on a real change."""
    trigger = routine.get("trigger") or {}
    url = str(trigger.get("url") or "")
    routine_id = str(routine.get("id") or "")
    if not url:
        return {"ok": False, "error": "no url"}
    content = ctx.call("fetch", url, default="") or ""
    if not content:
        _touch_state(routine_id, {"last_checked_ts": time.time(), "last_error": "fetch returned nothing"})
        return {"ok": False, "error": "fetch returned nothing"}
    digest = hashlib.sha256(content.encode("utf-8", errors="ignore")).hexdigest()[:16]
    state = routine.get("state") or {}
    previous = state.get("last_hash", "")
    _touch_state(
        routine_id,
        {"last_checked_ts": time.time(), "last_hash": digest, "last_snippet": content[:300]},
    )
    if not previous:
        return {"ok": True, "baseline": True, "hash": digest}
    if previous == digest:
        return {"ok": True, "changed": False, "hash": digest}
    execute(
        routine,
        trigger="watch",
        payload={"url": url, "previous_hash": previous, "new_hash": digest, "snippet": content[:1200]},
    )
    return {"ok": True, "changed": True, "hash": digest}


def tick() -> Dict[str, Any]:
    """One scheduler pass; returns what it fired."""
    now = datetime.now(IST)
    now_ts = time.time()
    fired: List[str] = []
    for routine in list_routines():
        if not routine.get("enabled", True):
            continue
        routine_id = str(routine.get("id") or "")
        trigger = routine.get("trigger") or {}
        kind = trigger.get("type")
        try:
            if kind == "cron" and _cron_due(routine, now):
                _touch_state(routine_id, {"last_run_date": now.strftime("%Y-%m-%d"), "last_run_ts": now_ts})
                run_async(routine_id, trigger="cron")
                fired.append(routine_id)
            elif kind == "interval" and _interval_due(routine, now_ts):
                _touch_state(routine_id, {"last_run_ts": now_ts})
                run_async(routine_id, trigger="interval")
                fired.append(routine_id)
            elif kind == "watch" and _watch_due(routine, now_ts):
                threading.Thread(target=check_watch, args=(routine,), daemon=True).start()
                fired.append(routine_id)
        except Exception as exc:
            log.warning("tick %s failed: %s", routine_id, str(exc)[:200])
    return {"checked_at": store.now_ist(), "fired": fired}


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()

    def _loop() -> None:
        while not _stop.is_set():
            try:
                tick()
            except Exception as exc:
                log.warning("routine scheduler error: %s", str(exc)[:200])
            _stop.wait(TICK_SECONDS)

    _thread = threading.Thread(target=_loop, daemon=True, name="p4-routines")
    _thread.start()
    log.info("Phase 4 routine scheduler started (tick %ss)", TICK_SECONDS)


def stop() -> None:
    _stop.set()


def stats() -> Dict[str, Any]:
    items = list_routines()
    return {
        "total": len(items),
        "enabled": sum(1 for r in items if r.get("enabled", True)),
        "failing": sum(1 for r in items if r.get("last_status") == "error"),
        "by_trigger": {
            kind: sum(1 for r in items if (r.get("trigger") or {}).get("type") == kind)
            for kind in TRIGGER_TYPES
        },
    }
