"""Phase 2 fleet layer tests: settings, tool toggles, instruction undo, scratch,
templates, bot-to-bot tools, background runs and the HTTP router.

Runs without Postgres, Groq or the rest of bot.py: the fleet layer only talks to
the app through the dependencies handed to configure().
"""
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lumis_core import fleet as fleet_mod  # noqa: E402


class FakeStore(object):
    def __init__(self):
        self.kv = {}
        self.messages = []

    def kv_get(self, key, default=None):
        return self.kv.get(key, default)

    def kv_set(self, key, value):
        self.kv[key] = json.loads(json.dumps(value))
        return True

    def add_message(self, agent_id, role, content):
        self.messages.append({"agent_id": agent_id, "role": role, "content": content})
        return True


class FakeAgents(object):
    def __init__(self):
        self.agents = [
            {"id": "luffy", "name": "Luffy", "persona": "You are Luffy.", "model": "", "color": "#4F7BFF",
             "mascot_id": "mascot-01", "created_at": "2026-12-17 00:58 IST", "is_default": True},
            {"id": "scout", "name": "Scout", "persona": "You scout.", "model": "", "color": "#8B5CF6",
             "mascot_id": "mascot-07", "created_at": "2026-12-17 09:58 IST", "is_default": False},
        ]

    def list(self):
        return [dict(a) for a in self.agents]

    def save(self, agents):
        self.agents = [dict(a) for a in agents]
        return True


def build():
    store = FakeStore()
    agents = FakeAgents()
    calls = []

    def run_turn(chat_id, text, max_turns=2, agent_persona="", agent_name="", model_override="", agent_id=""):
        calls.append({"chat_id": chat_id, "text": text, "agent_id": agent_id, "max_turns": max_turns,
                      "model_override": model_override})
        return "%s here: done with %s" % (agent_name or agent_id or "bot", text[:30])

    fleet = fleet_mod.configure(
        kv_get=store.kv_get,
        kv_set=store.kv_set,
        list_agents=agents.list,
        save_agents=agents.save,
        chat_key=lambda bot_id: "chat-" + bot_id,
        bot_for_chat=lambda chat_id: chat_id.split(":")[-1] if ":" in chat_id else chat_id,
        run_turn=run_turn,
        add_message=store.add_message,
        profiles=lambda: [
            {"id": "groq-fast", "provider": "groq", "model": "llama-3.3-70b-versatile"},
            {"id": "backup", "provider": "groq", "model": "openai/gpt-oss-20b"},
        ],
        mascots=lambda: [{"id": "mascot-01"}, {"id": "mascot-02"}],
        palette=["#4F7BFF", "#8B5CF6", "#F59E0B"],
    )
    return fleet, store, agents, calls


def check(name, condition, detail=""):
    if not condition:
        raise AssertionError("%s failed %s" % (name, detail))
    print("ok - %s" % name)


def test_settings():
    fleet, store, agents, _ = build()
    defaults = fleet.settings("scout")
    check("default thinking is medium", defaults["thinking"] == "medium")
    check("every tool group starts on", all(defaults["tool_groups"].values()))

    saved = fleet.save_settings("scout", {"model": "groq-fast", "thinking": "high",
                                          "fallback_models": ["backup", "backup", "groq-fast"]})
    check("model saved", saved["model"] == "groq-fast")
    check("thinking saved", saved["thinking"] == "high")
    check("duplicate fallbacks dropped and primary excluded", saved["fallback_models"] == ["backup"])
    check("settings persist through kv", fleet.settings("scout")["thinking"] == "high")

    fleet.save_settings("scout", {"thinking": "banana"})
    check("bad thinking level ignored", fleet.settings("scout")["thinking"] == "high")
    fleet.save_settings("scout", {"model": "default"})
    check("model 'default' clears the override", fleet.settings("scout")["model"] == "")

    snap = {}
    fleet.save_settings("scout", {"model": "groq-fast", "fallback_models": ["backup"], "thinking": "low"})
    fleet.apply_to_snapshot(snap, "scout")
    check("snapshot gets the bot model", snap["preferred_profile"] == "groq-fast")
    check("snapshot gets the fallbacks", snap["model_fallbacks"] == ["backup"])
    check("snapshot gets the thinking level", snap["fleet_thinking"] == "low")
    check("thinking level sets the token budget", fleet.max_tokens("scout") == fleet_mod.THINKING_TOKENS["low"])


def test_tool_toggles():
    fleet, _, _, _ = build()
    tools = fleet_mod.TOOL_SPECS + [
        {"type": "function", "function": {"name": "web_search"}},
        {"type": "function", "function": {"name": "daytona_exec"}},
        {"type": "function", "function": {"name": "composio_execute"}},
        {"type": "function", "function": {"name": "totally_new_tool"}},
    ]
    names = lambda rows: sorted(t["function"]["name"] for t in rows)
    full = names(fleet.filter_tools(tools, "scout"))
    check("everything is on by default", "web_search" in full and "daytona_exec" in full)

    fleet.save_settings("scout", {"disable_groups": ["computer", "apps"]})
    kept = names(fleet.filter_tools(tools, "scout"))
    check("cloud computer tools are gone", "daytona_exec" not in kept)
    check("connected app tools are gone", "composio_execute" not in kept)
    check("research tools stay", "web_search" in kept)
    check("ungrouped new tools never vanish", "totally_new_tool" in kept)

    fleet.save_settings("scout", {"disabled_tools": ["web_search"]})
    kept = names(fleet.filter_tools(tools, "scout"))
    check("a single tool can be switched off", "web_search" not in kept)

    fleet.save_settings("scout", {"enable_groups": ["computer", "apps"], "disabled_tools": []})
    check("groups switch back on", "daytona_exec" in names(fleet.filter_tools(tools, "scout")))

    every = {gid: False for gid, _label, _tools in fleet_mod.TOOL_GROUPS}
    fleet.save_settings("scout", {"tool_groups": every})
    left = names(fleet.filter_tools(tools, "scout"))
    check("switching every group off leaves only ungrouped tools", left == ["totally_new_tool"], left)


def test_instructions():
    fleet, _, agents, _ = build()
    history = fleet.history("scout")
    check("history starts with the current instructions", history[0]["persona"] == "You scout.")
    first = fleet.push_instructions("scout", "You scout, and you always cite sources.", note="tighten")
    check("new version is v2", first["version"]["v"] == 2)
    check("registry persona updated", next(a for a in agents.list() if a["id"] == "scout")["persona"].startswith("You scout, and"))
    fleet.push_instructions("scout", "Third version.", note="rewrite")
    check("three versions kept", len(fleet.history("scout")) == 3)

    undo = fleet.undo_instructions("scout")
    check("undo restores the previous text", next(a for a in agents.list() if a["id"] == "scout")["persona"].startswith("You scout, and"))
    check("undo is itself a version", fleet.history("scout")[-1]["v"] == 4)
    check("undo reports where it came from", undo["restored_from"] == 2)

    back = fleet.undo_instructions("scout", to_version=1)
    check("undo to an explicit version works", next(a for a in agents.list() if a["id"] == "scout")["persona"] == "You scout.")
    check("undo keeps history", back["restored_from"] == 1)

    fresh, _, _, _ = build()
    res = fresh.undo_instructions("scout")
    check("nothing to undo is a clean error", res["ok"] is False)


def test_scratch():
    fleet, _, _, _ = build()
    fleet.save_scratch("scout", text="Line one")
    fleet.save_scratch("scout", note="Found 3 leads")
    work = fleet.scratch("scout")
    check("note appended to the scratchpad", "Found 3 leads" in work["text"])
    check("earlier text kept", "Line one" in work["text"])
    check("log records the note", work["log"][-1]["kind"] == "note")
    prompt = fleet.prepend_system("BASE PROMPT", "scout")
    check("scratchpad reaches the prompt", "OPEN WORK" in prompt and "Found 3 leads" in prompt)
    check("prompt ends with the original prompt", prompt.endswith("BASE PROMPT"))
    fleet.save_settings("scout", {"thinking": "high"})
    check("thinking level reaches the prompt", "Reasoning level: high" in fleet.prepend_system("BASE", "scout"))
    fleet.save_settings("scout", {"thinking": "off"})
    check("thinking off adds no directive", "THINKING LEVEL" not in fleet.prepend_system("BASE", "scout"))


def test_templates_and_spawn():
    fleet, _, agents, _ = build()
    res = fleet.create_bot("Researcher Two", template="researcher")
    check("template bot created", res["ok"] and res["bot"]["name"] == "Researcher Two")
    settings = fleet.settings(res["bot"]["id"])
    check("template sets the thinking level", settings["thinking"] == "high")
    check("template leaves other groups off", settings["tool_groups"]["automation"] is False)
    check("fleet group always on", settings["tool_groups"]["fleet"] is True)

    child = fleet.create_bot("Helper", template="coder", parent_id="scout")
    check("parent recorded", fleet.parent_of(child["bot"]["id"]) == "scout")
    check("child listed under parent", child["bot"]["id"] in fleet.children_of("scout"))

    dupe = fleet.create_bot("Helper", template="coder")
    check("duplicate names get a suffix", dupe["bot"]["id"].startswith("helper-"))

    listed = fleet.describe_bots()
    check("list_bots names every bot", "Luffy" in listed and "Researcher Two" in listed)


def test_bot_to_bot():
    fleet, store, _, calls = build()
    res = fleet.run_tool("message_bot", {"bot": "Scout", "message": "Status?"}, "chat:luffy")
    check("message_bot answers", "Scout replied" in res, res)
    check("the target bot ran the turn", calls[-1]["agent_id"] == "scout")
    card = store.messages[-1]
    check("a card was written to the sender chat", card["role"].startswith("handoff:Luffy"))
    check("card names the target", "Scout" in card["role"])

    res = fleet.run_tool("handoff_to_bot", {"bot": "scout", "task": "Find 5 leads", "context": "Jaipur gyms"}, "chat:luffy")
    check("handoff answers", "took the task" in res, res)
    check("handoff landed in Open Work", "Find 5 leads" in fleet.scratch("scout")["text"])

    res = fleet.run_tool("message_bot", {"bot": "Nobody", "message": "hi"}, "chat:luffy")
    check("unknown bot is a clean error", "No bot called Nobody" in res)
    res = fleet.run_tool("message_bot", {"bot": "luffy", "message": "hi"}, "chat:luffy")
    check("a bot cannot message itself", "That is you" in res)

    res = fleet.run_tool("update_bot", {"bot": "Scout", "thinking": "high", "note": "needs depth"}, "chat:luffy")
    check("update_bot from chat works", "thinking=high" in res, res)
    check("update_bot versioned the instructions", fleet.history("scout")[0]["v"] == 1)
    res = fleet.run_tool("update_bot", {"bot": "Scout", "persona_append": "Always cite sources."}, "chat:luffy")
    check("persona_append extends instructions", "Always cite sources." in fleet.history("scout")[-1]["persona"])
    res = fleet.run_tool("spawn_bot", {"name": "Watcher", "template": "ops"}, "chat:luffy")
    check("spawn_bot from chat works", "Created Watcher" in res, res)
    res = fleet.run_tool("set_child_instructions", {"bot": "Watcher", "instructions": "Watch prices daily."}, "chat:luffy")
    check("set_child_instructions works", "version v" in res, res)
    res = fleet.run_tool("work_note", {"note": "Next: check the sheet"}, "chat:luffy")
    check("work_note writes", "Saved" in res)
    check("work_read returns it", "Next: check the sheet" in fleet.run_tool("work_read", {}, "chat:luffy"))


def test_background_runs():
    fleet, _, _, calls = build()
    res = fleet.run_tool("run_subagent", {"goal": "Sweep 20 pages", "name": "sweep"}, "chat:luffy")
    check("run_subagent starts", "started in the background" in res, res)
    run_id = res.split("run ")[1].split(" ")[0]
    for _ in range(60):
        status = fleet.run_status(run_id)
        if status["run"]["status"] != "running":
            break
        time.sleep(0.05)
    check("run finishes", fleet.run_status(run_id)["run"]["status"] == "done")
    check("run keeps the result", "done with" in fleet.run_status(run_id)["run"]["result"])
    check("run used the sub chat", calls[-1]["chat_id"].startswith("sub-"))
    status = fleet.run_tool("subagent_status", {}, "chat:luffy")
    check("subagent_status lists it", run_id in status and "done" in status)


def test_http_router():
    fleet, store, _, _ = build()

    class FakeHandler(object):
        def __init__(self, path, body=None):
            self.path = path
            self.headers = {"Content-Length": str(len(json.dumps(body or {})))}
            self.rfile = io.BytesIO(json.dumps(body or {}).encode("utf-8"))
            self.wfile = io.BytesIO()
            self.status = 0
            self.sent_headers = []

        def _check_key(self, qs):
            return qs.get("key", [""])[0] == "secret"

        def send_response(self, code):
            self.status = code

        def send_header(self, key, value):
            self.sent_headers.append((key, value))

        def end_headers(self):
            pass

    import urllib.parse

    def call(method, path, body=None, key="secret"):
        parsed = urllib.parse.urlparse(path + "?key=" + key)
        qs = urllib.parse.parse_qs(parsed.query)
        handler = FakeHandler(path, body)
        handled = fleet.handle_http(handler, method, parsed, qs)
        payload = json.loads(handler.wfile.getvalue().decode("utf-8") or "{}")
        return handled, handler.status, payload

    handled, status, payload = call("GET", "/api/v2/bots")
    check("bots list answers", handled and status == 200 and len(payload["bots"]) == 2)
    check("bots list carries templates", len(payload["templates"]) == 6)
    check("bots list carries the tool groups", len(payload["tool_groups"]) == len(fleet_mod.TOOL_GROUPS))
    check("bots list carries the models", payload["models"][0]["id"] == "groq-fast")

    handled, status, payload = call("GET", "/api/v2/bots", key="wrong")
    check("wrong key is refused", handled and status == 403)

    handled, status, payload = call("POST", "/api/v2/bots/scout/settings", {"thinking": "high"})
    check("settings save over http", status == 200 and payload["bot"]["settings"]["thinking"] == "high")

    handled, status, payload = call("POST", "/api/v2/bots/scout/instructions", {"persona": "New rules", "note": "test"})
    check("instructions save over http", status == 200 and payload["bot"]["persona"] == "New rules")

    handled, status, payload = call("POST", "/api/v2/bots/scout/instructions/undo", {})
    check("undo over http", status == 200 and payload["bot"]["persona"] == "You scout.")

    handled, status, payload = call("POST", "/api/v2/bots/scout/scratch", {"text": "draft"})
    check("scratch save over http", status == 200 and payload["work"]["text"] == "draft")

    handled, status, payload = call("POST", "/api/v2/templates/reviewer", {})
    check("template create over http", status == 200 and payload["created"]["name"] == "Reviewer")

    handled, status, payload = call("GET", "/api/v2/runs")
    check("runs list answers", status == 200 and isinstance(payload["runs"], list))

    handled, status, payload = call("GET", "/api/v2/bots/ghost")
    check("unknown bot is a 404", status == 404)

    handled, status, payload = call("GET", "/api/messages")
    check("other paths are not swallowed", handled is False)


if __name__ == "__main__":
    test_settings()
    test_tool_toggles()
    test_instructions()
    test_scratch()
    test_templates_and_spawn()
    test_bot_to_bot()
    test_background_runs()
    test_http_router()
    print("\nall phase 2 fleet tests passed")
