"""Rakazo phase 2 - the fleet layer for Luffy's bots.

What lives here, one feature per section:

1. Per-bot settings: model, thinking level, fallback models, tool toggles.
2. Instruction version history with undo.
3. Open Work scratchpad (the bot's own working notes, fed back into its prompt).
4. Bot templates, one tap to a new bot.
5. Chat-driven ``update_bot`` so the user can change a bot by talking to it.
6. Bot-to-bot ``message_bot`` / ``handoff_to_bot`` with chat cards.
7. Background ``run_subagent`` with a status tool.
8. Fleet tools ``spawn_bot`` / ``set_child_instructions``.

Everything is additive: bot.py keeps one ``configure()`` call and a handful of
single-line hooks, the UI is ``lumis_ui/phase2.js``, and durable state sits in
the same app_kv table the settings screen already uses.
"""
from __future__ import annotations

import json
import re
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))
KV_PREFIX = "fleet."
THINKING_LEVELS = ("off", "low", "medium", "high")
THINKING_TOKENS = {"off": 1600, "low": 2600, "medium": 6144, "high": 9000}
MAX_BACKGROUND_RUNS = 2
RUN_HISTORY = 30
MAX_BOTS = 24

# Tool groups are what the Tools tab toggles. A tool that is not listed in any
# group stays always-on, so a new tool added elsewhere never silently vanishes.
TOOL_GROUPS: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("research", "Research", ("web_search", "fetch_web", "fetch_reddit", "fetch_youtube_transcript", "codebase_map")),
    ("computer", "Cloud computer", ("daytona_exec", "daytona_python")),
    ("memory", "Memory and vault", ("memory_save", "memory_search", "vault_read", "vault_write", "vault_search",
                                    "playbook_save", "playbook_read", "context_doctor", "learn_skill", "rollback_file")),
    ("teams", "Teams and subagents", ("delegate_subagents", "create_team", "list_teams", "run_team", "run_multiple_teams",
                                      "ministry_of_experts", "kanban_create_card", "kanban_update_card", "kanban_board",
                                      "start_background_goal")),
    ("automation", "Automations", ("create_automation", "run_automation", "list_automations", "toggle_automation",
                                   "schedule_routine", "watch_url")),
    ("apps", "Connected apps", ("composio_connect", "composio_list_apps", "composio_search_actions", "composio_execute")),
    ("publish", "Publishing", ("page_publish",)),
    ("fleet", "Fleet", ("list_bots", "update_bot", "message_bot", "handoff_to_bot", "run_subagent",
                        "subagent_status", "spawn_bot", "set_child_instructions", "work_note", "work_read")),
]

TOOL_GROUP_OF: Dict[str, str] = {}
for _gid, _glabel, _gtools in TOOL_GROUPS:
    for _t in _gtools:
        TOOL_GROUP_OF[_t] = _gid

TOOL_SPECS: List[Dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "list_bots",
        "description": "List every bot in the fleet with its model, thinking level, parent and tool groups.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "update_bot",
        "description": ("Change another bot (or yourself) from chat: rename, rewrite the persona, set the model, "
                        "set the thinking level, set fallback models, or switch tool groups on and off. Every persona "
                        "change is saved as a new instruction version, so it can be undone."),
        "parameters": {"type": "object", "properties": {
            "bot": {"type": "string", "description": "Bot name or id"},
            "name": {"type": "string"},
            "persona": {"type": "string", "description": "Full replacement instructions"},
            "persona_append": {"type": "string", "description": "Extra instructions appended to the current ones"},
            "model": {"type": "string", "description": "Model profile id, or 'default' to clear"},
            "thinking": {"type": "string", "enum": ["off", "low", "medium", "high"]},
            "fallback_models": {"type": "array", "items": {"type": "string"}},
            "enable_groups": {"type": "array", "items": {"type": "string"}},
            "disable_groups": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string", "description": "Why this change was made, kept in the version history"},
        }, "required": ["bot"]}}},
    {"type": "function", "function": {
        "name": "message_bot",
        "description": "Send a message to another bot and get its reply back. A card appears in the chat.",
        "parameters": {"type": "object", "properties": {
            "bot": {"type": "string"},
            "message": {"type": "string"},
        }, "required": ["bot", "message"]}}},
    {"type": "function", "function": {
        "name": "handoff_to_bot",
        "description": ("Hand a task over to another bot, with context. The task lands in that bot's Open Work "
                        "scratchpad and a handoff card appears in the chat."),
        "parameters": {"type": "object", "properties": {
            "bot": {"type": "string"},
            "task": {"type": "string"},
            "context": {"type": "string"},
        }, "required": ["bot", "task"]}}},
    {"type": "function", "function": {
        "name": "run_subagent",
        "description": ("Start a background subagent run so the user keeps chatting. Poll it with subagent_status. "
                        "Use for long jobs: research sweeps, scraping rounds, multi-step builds."),
        "parameters": {"type": "object", "properties": {
            "goal": {"type": "string"},
            "name": {"type": "string", "description": "Short label for the run"},
        }, "required": ["goal"]}}},
    {"type": "function", "function": {
        "name": "subagent_status",
        "description": "Check background subagent runs: running, done or failed, with the result.",
        "parameters": {"type": "object", "properties": {
            "run_id": {"type": "string", "description": "Leave empty for the latest runs"},
        }}}},
    {"type": "function", "function": {
        "name": "spawn_bot",
        "description": ("Create a new bot in the fleet. Optionally from a template (researcher, outreach, coder, "
                        "reviewer, ops, chief) and under a parent bot."),
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "template": {"type": "string", "enum": ["researcher", "outreach", "coder", "reviewer", "ops", "chief"]},
            "persona": {"type": "string"},
            "model": {"type": "string"},
            "parent": {"type": "string", "description": "Parent bot name or id"},
        }, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "set_child_instructions",
        "description": "Write the instructions for a child bot you spawned. Saved as a new instruction version.",
        "parameters": {"type": "object", "properties": {
            "bot": {"type": "string"},
            "instructions": {"type": "string"},
            "mode": {"type": "string", "enum": ["replace", "append"], "default": "replace"},
        }, "required": ["bot", "instructions"]}}},
    {"type": "function", "function": {
        "name": "work_note",
        "description": "Add a note to your own Open Work scratchpad so the next turn starts with it.",
        "parameters": {"type": "object", "properties": {
            "note": {"type": "string"},
            "replace": {"type": "boolean", "default": False},
        }, "required": ["note"]}}},
    {"type": "function", "function": {
        "name": "work_read",
        "description": "Read your own Open Work scratchpad.",
        "parameters": {"type": "object", "properties": {}}}},
]

ACTIVITY_LABELS: Dict[str, str] = {
    "list_bots": "Checking the bot fleet",
    "update_bot": "Updating a bot's settings",
    "message_bot": "Messaging another bot",
    "handoff_to_bot": "Handing work to another bot",
    "run_subagent": "Starting a background subagent",
    "subagent_status": "Checking subagent runs",
    "spawn_bot": "Spawning a new bot",
    "set_child_instructions": "Writing child bot instructions",
    "work_note": "Writing to Open Work",
    "work_read": "Reading Open Work",
}

TEMPLATES: List[Dict[str, Any]] = [
    {"slug": "researcher", "name": "Researcher", "tagline": "Digs, checks sources, writes it up",
     "persona": ("You are a careful researcher. Search widely, open the real pages, and report only what you could "
                 "verify. Every claim carries its source URL. Say plainly when something could not be checked."),
     "thinking": "high", "tool_groups": ["research", "memory", "fleet"]},
    {"slug": "outreach", "name": "Outreach", "tagline": "Finds leads and writes the first message",
     "persona": ("You do outreach. Find real leads with real contact details, check them, and draft short honest "
                 "messages in the user's voice. Never invent a contact or a fact. Show drafts before anything is sent."),
     "thinking": "medium", "tool_groups": ["research", "apps", "memory", "fleet"]},
    {"slug": "coder", "name": "Coder", "tagline": "Builds and fixes code",
     "persona": ("You write and fix code. Read the existing code first, change as little as possible, and test what "
                 "you changed. Report the exact file, the change and the result."),
     "thinking": "high", "tool_groups": ["computer", "research", "memory", "fleet"]},
    {"slug": "reviewer", "name": "Reviewer", "tagline": "Finds what is wrong before the user does",
     "persona": ("You are a strict reviewer. Check the work against the request, list what is missing or wrong with "
                 "evidence, and give the smallest fix. Do not praise."),
     "thinking": "medium", "tool_groups": ["research", "memory", "fleet"]},
    {"slug": "ops", "name": "Ops", "tagline": "Runs the recurring work",
     "persona": ("You run recurring operations: routines, automations, monitors. Keep proof for every run: what ran, "
                 "when, and the real numbers. Flag a broken run instead of reporting a generic success."),
     "thinking": "medium", "tool_groups": ["automation", "research", "memory", "fleet"]},
    {"slug": "chief", "name": "Chief", "tagline": "Plans and delegates to the fleet",
     "persona": ("You coordinate. Break the goal into steps, hand each step to the right bot with handoff_to_bot, "
                 "then assemble one clear answer for the user. Do not do every step yourself."),
     "thinking": "high", "tool_groups": ["fleet", "teams", "research", "memory"]},
]


def _now() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")


def _iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def _clean_id(value: Any) -> str:
    return re.sub(r"[^a-z0-9_-]", "", str(value or "").lower())[:32]


def _clean_model(value: Any) -> str:
    """Model ids keep their provider prefix and slashes: groq:openai/gpt-oss-120b."""
    return re.sub(r"[^A-Za-z0-9_.:/-]", "", str(value or ""))[:80]


class Fleet:
    """The whole phase 2 surface. bot.py keeps one instance in FLEET."""

    def __init__(self, deps: Dict[str, Any]) -> None:
        self.d = deps
        self.cache: Dict[str, Any] = {}
        self.lock = threading.RLock()
        self.runs: List[Dict[str, Any]] = []
        self.threads: Dict[str, threading.Thread] = {}
        self.cancel: Dict[str, threading.Event] = {}

    # ------------------------------------------------------------- plumbing
    def _kv_get(self, key: str, default: Any = None) -> Any:
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        getter = self.d.get("kv_get")
        value = default
        if callable(getter):
            try:
                got = getter(key, None)
                if got is not None:
                    value = got
            except Exception:
                value = default
        with self.lock:
            self.cache[key] = value
        return value

    def _kv_set(self, key: str, value: Any) -> bool:
        with self.lock:
            self.cache[key] = value
        setter = self.d.get("kv_set")
        if callable(setter):
            try:
                return bool(setter(key, value))
            except Exception:
                return False
        return False

    def _agents(self) -> List[Dict[str, Any]]:
        loader = self.d.get("list_agents")
        try:
            return list(loader() or []) if callable(loader) else []
        except Exception:
            return []

    def _save_agents(self, agents: List[Dict[str, Any]]) -> bool:
        saver = self.d.get("save_agents")
        try:
            return bool(saver(agents)) if callable(saver) else False
        except Exception:
            return False

    def _agent(self, bot_id: str) -> Optional[Dict[str, Any]]:
        bot_id = _clean_id(bot_id)
        for agent in self._agents():
            if agent.get("id") == bot_id:
                return agent
        return None

    def _resolve(self, name_or_id: Any) -> Optional[Dict[str, Any]]:
        """Bots are addressed by id or by the name the user actually sees."""
        want = str(name_or_id or "").strip()
        if not want:
            return None
        agents = self._agents()
        want_id = _clean_id(want)
        for agent in agents:
            if agent.get("id") == want_id:
                return agent
        low = want.lower()
        for agent in agents:
            if str(agent.get("name", "")).strip().lower() == low:
                return agent
        for agent in agents:
            if low and low in str(agent.get("name", "")).strip().lower():
                return agent
        return None

    def _chat_key(self, bot_id: str) -> str:
        fn = self.d.get("chat_key")
        try:
            return str(fn(bot_id)) if callable(fn) else bot_id
        except Exception:
            return bot_id

    def _bot_for_chat(self, chat_id: str) -> str:
        fn = self.d.get("bot_for_chat")
        try:
            return _clean_id(fn(chat_id)) if callable(fn) else _clean_id(chat_id)
        except Exception:
            return _clean_id(chat_id)

    def _add_message(self, bot_id: str, role: str, text: str) -> bool:
        fn = self.d.get("add_message")
        if not callable(fn):
            return False
        try:
            return bool(fn(bot_id, role[:40], text))
        except Exception:
            return False

    # ------------------------------------------------------------- settings
    def _settings_key(self, bot_id: str) -> str:
        return f"{KV_PREFIX}settings.{bot_id}"

    def default_settings(self) -> Dict[str, Any]:
        return {
            "model": "",
            "thinking": "medium",
            "fallback_models": [],
            "tool_groups": {gid: True for gid, _label, _tools in TOOL_GROUPS},
            "disabled_tools": [],
            "updated_at": "",
        }

    def settings(self, bot_id: str) -> Dict[str, Any]:
        bot_id = _clean_id(bot_id)
        raw = self._kv_get(self._settings_key(bot_id), None)
        out = self.default_settings()
        if isinstance(raw, dict):
            if isinstance(raw.get("model"), str):
                out["model"] = raw["model"][:80]
            if raw.get("thinking") in THINKING_LEVELS:
                out["thinking"] = raw["thinking"]
            if isinstance(raw.get("fallback_models"), list):
                out["fallback_models"] = [str(m)[:80] for m in raw["fallback_models"]][:4]
            if isinstance(raw.get("tool_groups"), dict):
                for gid in out["tool_groups"]:
                    if gid in raw["tool_groups"]:
                        out["tool_groups"][gid] = bool(raw["tool_groups"][gid])
            if isinstance(raw.get("disabled_tools"), list):
                out["disabled_tools"] = [str(t)[:60] for t in raw["disabled_tools"]][:60]
            out["updated_at"] = str(raw.get("updated_at") or "")
        return out

    def save_settings(self, bot_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        bot_id = _clean_id(bot_id)
        current = self.settings(bot_id)
        if "model" in patch:
            model = str(patch.get("model") or "").strip()[:80]
            current["model"] = "" if model.lower() in ("", "default", "auto") else _clean_model(model)
        if "thinking" in patch:
            level = str(patch.get("thinking") or "").strip().lower()
            if level in THINKING_LEVELS:
                current["thinking"] = level
        if "fallback_models" in patch and isinstance(patch.get("fallback_models"), list):
            seen: List[str] = []
            for item in patch["fallback_models"]:
                name = _clean_model(str(item or ""))
                if name and name != current.get("model") and name not in seen:
                    seen.append(name)
            current["fallback_models"] = seen[:4]
        groups = patch.get("tool_groups")
        if isinstance(groups, dict):
            for gid, value in groups.items():
                if gid in current["tool_groups"]:
                    current["tool_groups"][gid] = bool(value)
        for gid in patch.get("enable_groups") or []:
            if gid in current["tool_groups"]:
                current["tool_groups"][gid] = True
        for gid in patch.get("disable_groups") or []:
            if gid in current["tool_groups"]:
                current["tool_groups"][gid] = False
        if isinstance(patch.get("disabled_tools"), list):
            current["disabled_tools"] = [str(t)[:60] for t in patch["disabled_tools"]][:60]
        current["updated_at"] = _now()
        self._kv_set(self._settings_key(bot_id), current)
        return current

    # -------------------------------------------------------- instructions
    def _history_key(self, bot_id: str) -> str:
        return f"{KV_PREFIX}instr.{bot_id}"

    def history(self, bot_id: str) -> List[Dict[str, Any]]:
        bot_id = _clean_id(bot_id)
        raw = self._kv_get(self._history_key(bot_id), None)
        rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
        if not rows:
            agent = self._agent(bot_id)
            persona = str((agent or {}).get("persona") or "")
            rows = [{"v": 1, "persona": persona, "ts": str((agent or {}).get("created_at") or ""),
                     "by": "seed", "note": "Starting instructions"}]
            self._kv_set(self._history_key(bot_id), rows)
        return rows

    def push_instructions(self, bot_id: str, persona: str, note: str = "", by: str = "user") -> Dict[str, Any]:
        bot_id = _clean_id(bot_id)
        rows = self.history(bot_id)
        persona = str(persona or "").strip()[:600]
        next_v = max([int(r.get("v", 0) or 0) for r in rows] + [0]) + 1
        entry = {"v": next_v, "persona": persona, "ts": _now(), "by": by[:20], "note": str(note or "")[:200]}
        rows.append(entry)
        self._kv_set(self._history_key(bot_id), rows[-30:])
        agents = self._agents()
        for agent in agents:
            if agent.get("id") == bot_id:
                agent["persona"] = persona
                self._save_agents(agents)
                break
        return {"ok": True, "version": entry, "history": rows[-30:]}

    def undo_instructions(self, bot_id: str, to_version: Optional[int] = None) -> Dict[str, Any]:
        """Restore an older instruction version. The undo itself is a new
        version, so history stays append-only and an undo can be undone."""
        bot_id = _clean_id(bot_id)
        rows = self.history(bot_id)
        if len(rows) < 2:
            return {"ok": False, "error": "There is no earlier version to go back to."}
        if to_version is None:
            target = rows[-2]
        else:
            target = next((r for r in rows if int(r.get("v", 0) or 0) == int(to_version)), None)
            if target is None:
                return {"ok": False, "error": f"Version {to_version} not found."}
        result = self.push_instructions(
            bot_id,
            str(target.get("persona") or ""),
            note=f"Undo to v{target.get('v')}",
            by="undo",
        )
        result["restored_from"] = target.get("v")
        return result

    # ------------------------------------------------------------- scratch
    def _work_key(self, bot_id: str) -> str:
        return f"{KV_PREFIX}work.{bot_id}"

    def scratch(self, bot_id: str) -> Dict[str, Any]:
        bot_id = _clean_id(bot_id)
        raw = self._kv_get(self._work_key(bot_id), None)
        out = {"text": "", "updated_at": "", "log": []}
        if isinstance(raw, dict):
            out["text"] = str(raw.get("text") or "")[:8000]
            out["updated_at"] = str(raw.get("updated_at") or "")
            if isinstance(raw.get("log"), list):
                out["log"] = [r for r in raw["log"] if isinstance(r, dict)][-20:]
        return out

    def save_scratch(self, bot_id: str, text: Optional[str] = None, note: Optional[str] = None,
                     kind: str = "note", replace: bool = False) -> Dict[str, Any]:
        bot_id = _clean_id(bot_id)
        current = self.scratch(bot_id)
        if text is not None:
            current["text"] = str(text)[:8000]
        if note:
            entry = {"ts": _now(), "kind": str(kind or "note")[:20], "text": str(note)[:600]}
            current["log"] = (current["log"] + [entry])[-20:]
            if replace:
                current["text"] = str(note)[:8000]
            else:
                block = f"- [{entry['ts']}] {entry['text']}"
                current["text"] = (current["text"].rstrip() + "\n" + block).strip()[:8000]
        current["updated_at"] = _now()
        self._kv_set(self._work_key(bot_id), current)
        return current

    # --------------------------------------------------------- prompt hooks
    def apply_to_snapshot(self, snap: Dict[str, Any], bot_id: str) -> None:
        """Per-bot model, fallbacks and thinking level reach the model call."""
        bot_id = _clean_id(bot_id)
        settings = self.settings(bot_id)
        if settings.get("model"):
            snap["preferred_profile"] = settings["model"]
        snap["model_fallbacks"] = list(settings.get("fallback_models") or [])
        snap["fleet_thinking"] = settings.get("thinking") or "medium"
        snap["fleet_bot"] = bot_id

    def max_tokens(self, bot_id: str) -> int:
        level = self.settings(bot_id).get("thinking") or "medium"
        return THINKING_TOKENS.get(level, 6144)

    def stream_model(self, bot_id: str, fallback: str) -> str:
        """The streamed chat only speaks to Groq, so a bot's chosen model profile
        is used there when it is a Groq profile; otherwise the default stays."""
        chosen = str(self.settings(bot_id).get("model") or "")
        if not chosen:
            return fallback
        if chosen.startswith("groq:"):
            return chosen.split(":", 1)[1] or fallback
        fn = self.d.get("profiles")
        try:
            for profile in (fn() if callable(fn) else []) or []:
                if str(profile.get("id") or "") != chosen:
                    continue
                if str(profile.get("provider") or "").lower() == "groq" and profile.get("model"):
                    return str(profile["model"])
        except Exception:
            return fallback
        return fallback

    def prepend_system(self, sys_prompt: str, bot_id: str) -> str:
        parts: List[str] = []
        level = self.settings(bot_id).get("thinking") or "medium"
        if level != "off":
            directive = {
                "low": "Reasoning level: low. Answer directly, one pass.",
                "medium": "Reasoning level: medium. Check your own answer once before sending.",
                "high": ("Reasoning level: high. Plan before you act, check each step against the request, "
                         "and verify the result before you claim it is done."),
            }.get(level, "")
            if directive:
                parts.append("## THINKING LEVEL\n" + directive)
        work = self.scratch(bot_id)
        text = str(work.get("text") or "").strip()
        if text:
            parts.append("## OPEN WORK (your own scratchpad, written by you earlier)\n" + text[:2500])
        if not parts:
            return sys_prompt
        return "\n\n".join(parts) + "\n\n" + sys_prompt

    def filter_tools(self, tools: List[Dict[str, Any]], bot_id: str) -> List[Dict[str, Any]]:
        """Drop tools whose group this bot has switched off."""
        if not tools:
            return tools
        settings = self.settings(bot_id)
        groups = settings.get("tool_groups") or {}
        disabled = set(settings.get("disabled_tools") or [])
        kept: List[Dict[str, Any]] = []
        for tool in tools:
            try:
                name = str(tool["function"]["name"])
            except Exception:
                kept.append(tool)
                continue
            group = TOOL_GROUP_OF.get(name)
            if name in disabled:
                continue
            if group and groups.get(group) is False:
                continue
            kept.append(tool)
        return kept

    # ------------------------------------------------------------ templates
    def template_list(self) -> List[Dict[str, Any]]:
        return [dict(t) for t in TEMPLATES]

    def create_bot(self, name: str, persona: str = "", template: str = "", model: str = "",
                   parent_id: str = "", color: str = "") -> Dict[str, Any]:
        name = re.sub(r"\s+", " ", str(name or "").strip())[:40]
        if not name:
            return {"ok": False, "error": "A bot needs a name."}
        agents = self._agents()
        if len(agents) >= MAX_BOTS:
            return {"ok": False, "error": f"{MAX_BOTS} bots is the limit."}
        tpl = next((t for t in TEMPLATES if t["slug"] == str(template or "").strip().lower()), None)
        if tpl and not persona:
            persona = tpl["persona"]
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "bot"
        bot_id = base
        suffix = 2
        while any(a.get("id") == bot_id for a in agents):
            bot_id = f"{base}-{suffix}"
            suffix += 1
        palette = self.d.get("palette") or ["#4F7BFF", "#8B5CF6", "#F59E0B", "#10B981", "#EC4899", "#06B6D4", "#F97316", "#A3E635"]
        used = {a.get("color") for a in agents}
        chosen = color if re.match(r"^#[0-9A-Fa-f]{6}$", str(color or "")) else next(
            (c for c in palette if c not in used), palette[len(agents) % len(palette)])
        mascots = self.d.get("mascots")
        mascot_id = ""
        try:
            known = [m["id"] for m in (mascots() if callable(mascots) else [])]
            mascot_id = known[len(agents) % len(known)] if known else ""
        except Exception:
            mascot_id = ""
        agent = {
            "id": bot_id,
            "name": name,
            "persona": str(persona or "").strip()[:600],
            "model": "",
            "color": chosen,
            "mascot_id": mascot_id,
            "created_at": _now(),
            "is_default": False,
        }
        agents.append(agent)
        saved = self._save_agents(agents)
        settings_patch: Dict[str, Any] = {}
        if tpl:
            settings_patch["thinking"] = tpl.get("thinking", "medium")
            wanted = set(tpl.get("tool_groups") or [])
            if wanted:
                settings_patch["tool_groups"] = {gid: (gid in wanted or gid == "fleet") for gid, _l, _t in TOOL_GROUPS}
        if model:
            settings_patch["model"] = model
        if settings_patch:
            self.save_settings(bot_id, settings_patch)
        if parent_id:
            self._kv_set(f"{KV_PREFIX}parent.{bot_id}", _clean_id(parent_id))
        if tpl:
            self.save_scratch(bot_id, note=f"Created from the {tpl['name']} template.", kind="template")
        return {"ok": bool(saved), "bot": agent, "template": tpl["slug"] if tpl else "",
                "saved": bool(saved)}

    def parent_of(self, bot_id: str) -> str:
        return _clean_id(self._kv_get(f"{KV_PREFIX}parent.{_clean_id(bot_id)}", "") or "")

    def children_of(self, bot_id: str) -> List[str]:
        out = []
        for agent in self._agents():
            other = str(agent.get("id") or "")
            if other and self.parent_of(other) == _clean_id(bot_id):
                out.append(other)
        return out

    # ---------------------------------------------------------------- runs
    def _runs_store(self) -> List[Dict[str, Any]]:
        with self.lock:
            return list(self.runs)

    def _persist_runs(self) -> None:
        with self.lock:
            rows = self.runs[-RUN_HISTORY:]
        self._kv_set(f"{KV_PREFIX}runs", rows)

    def start_run(self, bot_id: str, goal: str, name: str = "") -> Dict[str, Any]:
        goal = str(goal or "").strip()
        if not goal:
            return {"ok": False, "error": "A subagent needs a goal."}
        with self.lock:
            active = [r for r in self.runs if r.get("status") == "running"]
        if len(active) >= MAX_BACKGROUND_RUNS:
            return {"ok": False, "error": f"{MAX_BACKGROUND_RUNS} background runs are already going. Check subagent_status first."}
        run_id = uuid.uuid4().hex[:8]
        record = {
            "id": run_id,
            "bot": _clean_id(bot_id),
            "bot_name": str((self._agent(bot_id) or {}).get("name") or bot_id),
            "name": str(name or goal)[:60],
            "goal": goal[:1200],
            "status": "running",
            "started_at": _now(),
            "started_ts": time.time(),
            "finished_at": "",
            "result": "",
            "error": "",
        }
        with self.lock:
            self.runs.append(record)
            self.cancel[run_id] = threading.Event()

        def _worker() -> None:
            try:
                agent = self._agent(bot_id) or {}
                reply = self._run_turn(
                    chat_id=f"sub-{run_id}"[:32],
                    text=(
                        "Background subagent task. Work on it on your own and finish it.\n"
                        f"Task: {goal}"
                    ),
                    bot_id=bot_id,
                    persona=str(agent.get("persona") or ""),
                    name=str(agent.get("name") or bot_id),
                    max_turns=6,
                )
                with self.lock:
                    event = self.cancel.get(run_id)
                    if event is not None and event.is_set():
                        record["status"] = "cancel requested"
                    else:
                        record["status"] = "done"
                    record["result"] = str(reply or "")[:6000]
                    record["finished_at"] = _now()
            except Exception as exc:  # noqa: BLE001 - a run must never kill the server
                self.d.get("log") and self.d["log"].warning("fleet run %s failed: %s", run_id, exc)
                with self.lock:
                    record["status"] = "failed"
                    record["error"] = f"{type(exc).__name__}: {exc}"[:400]
                    record["finished_at"] = _now()
            finally:
                self._persist_runs()

        thread = threading.Thread(target=_worker, daemon=True, name=f"fleet-run-{run_id}")
        with self.lock:
            self.threads[run_id] = thread
        thread.start()
        self._persist_runs()
        return {"ok": True, "run": dict(record)}

    def _run_turn(self, chat_id: str, text: str, bot_id: str, persona: str, name: str,
                  max_turns: int = 2) -> str:
        runner = self.d.get("run_turn")
        if not callable(runner):
            return "The agent runner is not available right now."
        agent = self._agent(bot_id) or {}
        model = self.settings(bot_id).get("model") or str(agent.get("model") or "")
        return str(runner(
            chat_id,
            text,
            max_turns=max_turns,
            agent_persona=persona,
            agent_name=name,
            model_override=model,
            agent_id=bot_id,
        ) or "")

    def run_status(self, run_id: str = "") -> Dict[str, Any]:
        rows = self._runs_store()
        if run_id:
            row = next((r for r in rows if r.get("id") == run_id), None)
            if not row:
                return {"ok": False, "error": f"Run {run_id} not found."}
            return {"ok": True, "run": row}
        return {"ok": True, "runs": list(reversed(rows[-10:]))}

    # ------------------------------------------------------- bot-to-bot work
    def _card(self, from_id: str, to_name: str, kind: str, text: str) -> None:
        agent = self._agent(from_id) or {}
        from_name = str(agent.get("name") or from_id)
        role = f"handoff:{from_name}\u2192{to_name}"[:40]
        self._add_message(from_id, role, text)

    def message_bot(self, from_id: str, target: str, message: str) -> Dict[str, Any]:
        agent = self._resolve(target)
        if not agent:
            return {"ok": False, "error": f"No bot called {target}."}
        if agent.get("id") == _clean_id(from_id):
            return {"ok": False, "error": "That is you. Name another bot."}
        message = str(message or "").strip()
        if not message:
            return {"ok": False, "error": "Message is empty."}
        sender = self._agent(from_id) or {}
        prompt = (
            f"{sender.get('name', 'Another bot')} sent you this message:\n{message}\n\n"
            "Answer it directly and briefly, in English."
        )
        try:
            reply = self._run_turn(
                chat_id=self._chat_key(str(agent["id"]))[:32],
                text=prompt,
                bot_id=str(agent["id"]),
                persona=str(agent.get("persona") or ""),
                name=str(agent.get("name") or agent["id"]),
                max_turns=2,
            )
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
        self._card(from_id, str(agent.get("name") or agent["id"]), "message", f"{message}\n\n{reply}"[:1200])
        return {"ok": True, "bot": agent.get("name"), "reply": reply}

    def handoff_to_bot(self, from_id: str, target: str, task: str, context: str = "") -> Dict[str, Any]:
        agent = self._resolve(target)
        if not agent:
            return {"ok": False, "error": f"No bot called {target}."}
        task = str(task or "").strip()
        if not task:
            return {"ok": False, "error": "The handoff needs a task."}
        sender = self._agent(from_id) or {}
        bot_id = str(agent["id"])
        self.save_scratch(bot_id, note=f"Handoff from {sender.get('name', 'user')}: {task}"
                                       + (f"\nContext: {context}" if context else ""), kind="handoff")
        prompt = (
            f"{sender.get('name', 'The user')} handed you this task and you now own it.\n"
            f"Task: {task}\n"
            + (f"Context: {context}\n" if context else "")
            + "Do the work now, then report back in a few lines: what you did, what you found, what is left."
        )
        try:
            reply = self._run_turn(
                chat_id=self._chat_key(bot_id)[:32],
                text=prompt,
                bot_id=bot_id,
                persona=str(agent.get("persona") or ""),
                name=str(agent.get("name") or bot_id),
                max_turns=4,
            )
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
        self._card(from_id, str(agent.get("name") or bot_id), "handoff", f"{task}\n\n{reply}"[:1200])
        return {"ok": True, "bot": agent.get("name"), "reply": reply}

    # ------------------------------------------------------------- tool run
    def is_fleet_tool(self, name: str) -> bool:
        return name in TOOL_GROUP_OF and TOOL_GROUP_OF.get(name) == "fleet"

    def run_tool(self, name: str, args: Dict[str, Any], chat_id: str, user_prompt: str = "") -> str:
        bot_id = self._bot_for_chat(chat_id)
        args = args or {}
        if name == "list_bots":
            return self.describe_bots()
        if name == "update_bot":
            return self.tool_update_bot(bot_id, args)
        if name == "message_bot":
            res = self.message_bot(bot_id, str(args.get("bot") or ""), str(args.get("message") or ""))
            if not res.get("ok"):
                return f"message_bot failed: {res.get('error')}"
            return f"{res['bot']} replied:\n{res.get('reply', '')}"
        if name == "handoff_to_bot":
            res = self.handoff_to_bot(bot_id, str(args.get("bot") or ""), str(args.get("task") or ""),
                                      str(args.get("context") or ""))
            if not res.get("ok"):
                return f"handoff_to_bot failed: {res.get('error')}"
            return f"{res['bot']} took the task and reports:\n{res.get('reply', '')}"
        if name == "run_subagent":
            res = self.start_run(bot_id, str(args.get("goal") or ""), str(args.get("name") or ""))
            if not res.get("ok"):
                return f"run_subagent failed: {res.get('error')}"
            run = res["run"]
            return (f"Subagent run {run['id']} started in the background: {run['name']}. "
                    "Keep chatting; check it with subagent_status.")
        if name == "subagent_status":
            res = self.run_status(str(args.get("run_id") or ""))
            if not res.get("ok"):
                return str(res.get("error"))
            rows = res.get("runs") or ([res["run"]] if res.get("run") else [])
            if not rows:
                return "No subagent runs yet."
            lines = []
            for row in rows:
                line = f"- {row['id']} [{row['status']}] {row['name']} (started {row['started_at']})"
                if row.get("status") == "done" and row.get("result"):
                    line += f"\n  Result: {row['result'][:600]}"
                if row.get("status") == "failed":
                    line += f"\n  Error: {row.get('error')}"
                lines.append(line)
            return "\n".join(lines)
        if name == "spawn_bot":
            res = self.create_bot(
                str(args.get("name") or ""),
                persona=str(args.get("persona") or ""),
                template=str(args.get("template") or ""),
                model=str(args.get("model") or ""),
                parent_id=bot_id if args.get("parent") in (None, "", "me", "self") else
                str((self._resolve(str(args.get("parent"))) or {}).get("id") or ""),
            )
            if not res.get("ok"):
                return f"spawn_bot failed: {res.get('error')}"
            bot = res["bot"]
            return (f"Created {bot['name']} (id {bot['id']})"
                    + (f" from the {res['template']} template" if res.get("template") else "")
                    + ". Write its instructions with set_child_instructions.")
        if name == "set_child_instructions":
            agent = self._resolve(str(args.get("bot") or ""))
            if not agent:
                return f"No bot called {args.get('bot')}."
            mode = str(args.get("mode") or "replace").lower()
            current = str(agent.get("persona") or "")
            text = str(args.get("instructions") or "").strip()
            if not text:
                return "Instructions are empty."
            persona = (current.rstrip() + "\n\n" + text).strip() if mode == "append" else text
            res = self.push_instructions(str(agent["id"]), persona, note="Child instructions from parent bot", by="bot")
            return (f"{agent.get('name')} is on instruction version v{res['version']['v']}. "
                    "Undo is available from the bot sheet.")
        if name == "work_note":
            note = str(args.get("note") or "").strip()
            if not note:
                return "Note is empty."
            self.save_scratch(bot_id, note=note, kind="note", replace=bool(args.get("replace")))
            return "Saved to your Open Work scratchpad."
        if name == "work_read":
            work = self.scratch(bot_id)
            return str(work.get("text") or "Your scratchpad is empty.")
        return f"Unknown fleet tool: {name}"

    def tool_update_bot(self, from_id: str, args: Dict[str, Any]) -> str:
        agent = self._resolve(str(args.get("bot") or ""))
        if not agent:
            return f"No bot called {args.get('bot')}. Call list_bots to see the fleet."
        bot_id = str(agent["id"])
        changed: List[str] = []
        agents = self._agents()
        target = next((a for a in agents if a.get("id") == bot_id), None)
        if not target:
            return "That bot is not in the registry any more."
        if str(args.get("name") or "").strip():
            target["name"] = re.sub(r"\s+", " ", str(args.get("name")).strip())[:40]
            changed.append(f"name={target['name']}")
        note = str(args.get("note") or "").strip()
        persona = None
        if "persona" in args and str(args.get("persona") or "").strip():
            persona = str(args.get("persona")).strip()
            changed.append("instructions rewritten")
        elif str(args.get("persona_append") or "").strip():
            persona = (str(target.get("persona") or "").rstrip() + "\n\n" + str(args["persona_append"]).strip()).strip()
            changed.append("instructions extended")
        if changed and any(c.startswith(("name", "instructions")) for c in changed):
            self._save_agents(agents)
        if persona is not None:
            self.push_instructions(bot_id, persona, note=note or "Changed from chat", by="bot")
        settings_patch: Dict[str, Any] = {}
        for key in ("model", "thinking", "fallback_models", "enable_groups", "disable_groups"):
            if key in args:
                settings_patch[key] = args[key]
        if settings_patch:
            saved = self.save_settings(bot_id, settings_patch)
            if "model" in settings_patch:
                changed.append(f"model={saved.get('model') or 'default'}")
            if "thinking" in settings_patch:
                changed.append(f"thinking={saved.get('thinking')}")
            if "fallback_models" in settings_patch:
                changed.append("fallbacks=" + (", ".join(saved.get("fallback_models") or []) or "none"))
            if "enable_groups" in settings_patch or "disable_groups" in settings_patch:
                off = [g for g, on in (saved.get("tool_groups") or {}).items() if not on]
                changed.append("tools off=" + (", ".join(off) or "none"))
        if not changed:
            return "Nothing changed: give a name, persona, model, thinking level or tool group."
        return f"Updated {target.get('name')} ({bot_id}): " + "; ".join(changed) + "."

    def describe_bots(self) -> str:
        agents = self._agents()
        if not agents:
            return "The fleet is empty."
        lines = []
        for agent in agents:
            bot_id = str(agent.get("id"))
            s = self.settings(bot_id)
            off = [g for g, on in (s.get("tool_groups") or {}).items() if not on]
            parent = self.parent_of(bot_id)
            line = (f"- {agent.get('name')} (id {bot_id}) model={s.get('model') or 'default'} "
                    f"thinking={s.get('thinking')} instr=v{len(self.history(bot_id))}")
            if s.get("fallback_models"):
                line += f" fallbacks={','.join(s['fallback_models'])}"
            if off:
                line += f" tools_off={','.join(off)}"
            if parent:
                line += f" parent={parent}"
            lines.append(line)
        return "\n".join(lines)

    # ------------------------------------------------------------- payloads
    def bot_row(self, agent: Dict[str, Any]) -> Dict[str, Any]:
        bot_id = str(agent.get("id"))
        settings = self.settings(bot_id)
        history = self.history(bot_id)
        work = self.scratch(bot_id)
        runs = [r for r in self._runs_store() if r.get("bot") == bot_id]
        return {
            "id": bot_id,
            "name": agent.get("name"),
            "color": agent.get("color"),
            "mascot_id": agent.get("mascot_id"),
            "is_default": bool(agent.get("is_default")),
            "persona": str(agent.get("persona") or ""),
            "settings": settings,
            "instruction_version": int((history[-1] or {}).get("v", 1)) if history else 1,
            "work_updated_at": work.get("updated_at", ""),
            "parent": self.parent_of(bot_id),
            "children": self.children_of(bot_id),
            "active_runs": len([r for r in runs if r.get("status") == "running"]),
        }

    def models_payload(self) -> List[Dict[str, str]]:
        fn = self.d.get("profiles")
        rows: List[Dict[str, str]] = []
        try:
            for profile in (fn() if callable(fn) else []) or []:
                pid = str(profile.get("id") or "")
                if not pid:
                    continue
                rows.append({"id": pid, "label": f"{pid} ({profile.get('model') or profile.get('provider') or ''})"})
        except Exception:
            rows = []
        chain = self.d.get("groq_models")
        try:
            for model in (chain() if callable(chain) else []) or []:
                model = str(model or "").strip()
                if not model:
                    continue
                entry = {"id": "groq:" + model, "label": "Groq \u00b7 " + model}
                if all(row["id"] != entry["id"] for row in rows):
                    rows.append(entry)
        except Exception:
            pass
        return rows

    def tool_groups_payload(self) -> List[Dict[str, Any]]:
        return [{"id": gid, "label": label, "tools": list(tools)} for gid, label, tools in TOOL_GROUPS]

    def payload_bots(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "bots": [self.bot_row(a) for a in self._agents()],
            "templates": self.template_list(),
            "tool_groups": self.tool_groups_payload(),
            "models": self.models_payload(),
            "thinking_levels": list(THINKING_LEVELS),
        }

    def payload_bot(self, bot_id: str) -> Dict[str, Any]:
        agent = self._agent(bot_id)
        if not agent:
            return {"ok": False, "error": "Bot not found"}
        out = self.payload_bots()
        out["bot"] = self.bot_row(agent)
        out["history"] = self.history(str(agent["id"]))
        out["work"] = self.scratch(str(agent["id"]))
        out["runs"] = [r for r in self._runs_store() if r.get("bot") == str(agent["id"])][-10:]
        return out

    # ------------------------------------------------------------- routing
    def handle_http(self, handler: Any, method: str, parsed: Any, qs: Dict[str, List[str]]) -> bool:
        path = str(getattr(parsed, "path", "") or "")
        if not path.startswith("/api/v2/"):
            return False
        check = getattr(handler, "_check_key", None)
        if not callable(check) or not check(qs):
            _send(handler, 403, {"ok": False, "error": "403 Forbidden"})
            return True
        body: Dict[str, Any] = {}
        if method == "POST":
            try:
                length = int(handler.headers.get("Content-Length", "0") or "0")
                raw = handler.rfile.read(min(length, 262144)).decode("utf-8", "replace")
                parsed_body = json.loads(raw or "{}")
                body = parsed_body if isinstance(parsed_body, dict) else {}
            except Exception:
                body = {}
        try:
            payload, status = self._route(method, path, qs, body)
        except Exception as exc:  # a fleet call must never take the server down
            log = self.d.get("log")
            if log:
                log.warning("fleet api error on %s: %s", path, traceback.format_exc()[:400])
            payload, status = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}, 500
        _send(handler, status, payload)
        return True

    def _route(self, method: str, path: str, qs: Dict[str, List[str]],
               body: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        parts = [p for p in path[len("/api/v2/"):].split("/") if p]
        if not parts:
            return {"ok": False, "error": "Nothing here."}, 404
        head = parts[0]
        if head == "bots" and len(parts) == 1 and method == "GET":
            return self.payload_bots(), 200
        if head == "templates":
            if method == "GET":
                return {"ok": True, "templates": self.template_list(), "tool_groups": self.tool_groups_payload()}, 200
            if method == "POST" and len(parts) >= 2:
                slug = parts[1]
                tpl = next((t for t in TEMPLATES if t["slug"] == slug), None)
                if not tpl:
                    return {"ok": False, "error": "Unknown template"}, 404
                name = str(body.get("name") or tpl["name"]).strip()
                if any(a.get("name", "").strip().lower() == name.lower() for a in self._agents()):
                    name = f"{name} {len(self._agents()) + 1}"
                res = self.create_bot(name, template=slug, model=str(body.get("model") or ""),
                                      parent_id=str(body.get("parent_id") or ""))
                if not res.get("ok"):
                    return res, 400
                payload = self.payload_bots()
                payload.update({"created": res["bot"]})
                return payload, 200
        if head == "bots" and len(parts) >= 2:
            bot_id = _clean_id(parts[1])
            rest = parts[2:]
            if not self._agent(bot_id):
                return {"ok": False, "error": "Bot not found"}, 404
            if method == "GET" and not rest:
                return self.payload_bot(bot_id), 200
            if method == "POST" and rest == ["settings"]:
                self.save_settings(bot_id, body)
                return self.payload_bot(bot_id), 200
            if method == "POST" and rest == ["instructions"]:
                persona = str(body.get("persona") or "")
                if not persona.strip():
                    return {"ok": False, "error": "Instructions are empty."}, 400
                self.push_instructions(bot_id, persona, note=str(body.get("note") or ""), by="user")
                return self.payload_bot(bot_id), 200
            if method == "POST" and rest == ["instructions", "undo"]:
                to_version = body.get("to_version")
                res = self.undo_instructions(bot_id, int(to_version) if to_version not in (None, "") else None)
                if not res.get("ok"):
                    return res, 400
                payload = self.payload_bot(bot_id)
                payload["restored_from"] = res.get("restored_from")
                return payload, 200
            if rest == ["scratch"]:
                if method == "GET":
                    return {"ok": True, "work": self.scratch(bot_id)}, 200
                if method == "POST":
                    text = body.get("text")
                    note = body.get("note")
                    self.save_scratch(bot_id, text=None if text is None else str(text),
                                      note=None if note is None else str(note),
                                      kind=str(body.get("kind") or "note"))
                    return {"ok": True, "work": self.scratch(bot_id)}, 200
            if method == "POST" and rest == ["spawn"]:
                res = self.create_bot(str(body.get("name") or ""), template=str(body.get("template") or ""),
                                      persona=str(body.get("persona") or ""), parent_id=bot_id)
                if not res.get("ok"):
                    return res, 400
                payload = self.payload_bots()
                payload.update({"created": res["bot"]})
                return payload, 200
        if head == "runs" and method == "GET":
            run_id = parts[1] if len(parts) > 1 else ""
            return self.run_status(run_id), 200
        if head == "runs" and method == "POST" and len(parts) >= 2:
            run_id = parts[1]
            with self.lock:
                record = next((r for r in self.runs if r.get("id") == run_id), None)
                if not record:
                    return {"ok": False, "error": "Run not found"}, 404
                if record.get("status") == "running":
                    record["status"] = "cancel requested"
                    record["finished_at"] = _now()
                    event = self.cancel.get(run_id)
                    if event:
                        event.set()
            self._persist_runs()
            return {"ok": True, "run": record}, 200
        return {"ok": False, "error": "Unknown fleet endpoint"}, 404


def _send(handler: Any, status: int, payload: Dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except Exception:
        pass


def configure(**deps: Any) -> Fleet:
    """Build the single Fleet instance bot.py keeps in FLEET."""
    return Fleet(deps)
