"""Prove the phase 2 hooks reach the real model call: tool filtering, the Open
Work scratchpad and the thinking budget, plus fleet tool dispatch through
execute_tool. The LLM is stubbed, so this needs no network."""
import os
import sys

os.environ.setdefault("PORT", "8098")
os.environ["DASHBOARD_KEY"] = "localkey"
sys.path.insert(0, "/workspace/Luffy-hermes")

import bot  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   - " if ok else "FAIL - ") + name + (("  " + str(detail)[:400]) if not ok else ""))
    if not ok:
        fails.append(name)


seen = {}


def fake_call_llm(messages, mode="censored", tools=None, chat_state=None, max_tokens=6144):
    seen["tools"] = [t["function"]["name"] for t in (tools or [])]
    seen["system"] = messages[0]["content"] if messages else ""
    seen["max_tokens"] = max_tokens
    seen["chat_state"] = dict(chat_state or {})
    return {"content": "stub reply", "tool_calls": []}


bot.call_llm = fake_call_llm

FLEET = bot.FLEET
check("FLEET is configured", FLEET is not None)

FLEET.save_settings("luffy", {"thinking": "high", "disable_groups": ["computer"], "model": "", "fallback_models": []})
FLEET.save_scratch("luffy", text="OPEN WORK LINE: waiting on the GitHub token.")

reply = bot.run_agent_turn("7802477160", "hello there", max_turns=1, agent_id="luffy")
check("turn ran", "stub reply" in reply, reply)
check("cloud computer tools are filtered out of the model call", "daytona_exec" not in seen["tools"], seen["tools"])
check("research tools still reach the model", "web_search" in seen["tools"], seen["tools"])
check("fleet tools reach the model", "update_bot" in seen["tools"], seen["tools"])
check("Open Work reaches the system prompt", "OPEN WORK LINE" in seen["system"], seen["system"][:300])
check("thinking level reaches the system prompt", "Reasoning level: high" in seen["system"], seen["system"][:300])
check("thinking level sets the token budget", seen["max_tokens"] == 9000, seen["max_tokens"])
check("snapshot carries the fallback list", isinstance(seen["chat_state"].get("model_fallbacks"), list), seen["chat_state"])

# Thinking off => default-ish budget and no directive
FLEET.save_settings("luffy", {"thinking": "off"})
bot.run_agent_turn("7802477160", "again", max_turns=1, agent_id="luffy")
check("thinking off drops the directive", "THINKING LEVEL" not in seen["system"], seen["system"][:200])
check("thinking off lowers the budget", seen["max_tokens"] == bot.FLEET.max_tokens("luffy"), seen["max_tokens"])

# The fleet tools answer through the real execute_tool dispatch
out = bot.execute_tool("list_bots", {}, "7802477160", "which bots do I have")
check("execute_tool routes list_bots", "Luffy" in out and "thinking=" in out, out[:300])

out = bot.execute_tool("work_read", {}, "7802477160", "read my notes")
check("execute_tool routes work_read", "OPEN WORK LINE" in out, out[:200])

out = bot.execute_tool("update_bot", {"bot": "Luffy", "thinking": "medium", "note": "local hook check"}, "7802477160")
check("execute_tool routes update_bot", "Updated Luffy" in out and "thinking=medium" in out, out[:300])

out = bot.execute_tool("message_bot", {"bot": "Ghost", "message": "hi"}, "7802477160")
check("unknown bot error is readable", "No bot called Ghost" in out, out[:200])

# Unknown tools still behave like before
out = bot.execute_tool("no_such_tool", {}, "7802477160")
check("unknown tool still returns the old message", "Unknown tool" in out, out[:200])

print("\n%d failure(s)" % len(fails))
sys.exit(1 if fails else 0)
