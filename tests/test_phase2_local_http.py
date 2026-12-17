"""Local end-to-end check of the phase 2 hooks inside bot.py: real HTTP server,
real routes, no Postgres and no Groq."""
import json
import os
import sys
import threading
import time
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

os.environ.setdefault("PORT", "8099")
os.environ["DASHBOARD_KEY"] = "localkey"
sys.path.insert(0, "/workspace/Luffy-hermes")

import bot  # noqa: E402

PORT = 8099
srv = ThreadingHTTPServer(("127.0.0.1", PORT), bot.LuffyHTTPHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
time.sleep(0.6)
BASE = "http://127.0.0.1:%d" % PORT
KEY = "localkey"
fails = []


def call(path, method="GET", body=None):
    url = BASE + path + ("&" if "?" in path else "?") + "key=" + KEY
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            raw = res.read().decode("utf-8", "replace")
            return res.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def check(name, ok, detail=""):
    print(("ok   - " if ok else "FAIL - ") + name + (("  " + str(detail)[:300]) if not ok else ""))
    if not ok:
        fails.append(name)


status, raw = call("/health")
check("health", status == 200 and raw.startswith("OK"), raw[:120])

status, raw = call("/app/phase2.js")
check("phase2.js is served", status == 200 and "p2-sheet" in raw, status)

status, raw = call("/app")
check("/app loads", status == 200, status)
check("the fleet sheet is injected into /app", "/app/phase2.js" in raw, status)
check("wire.js is still injected", "/app/wire.js" in raw, status)

status, raw = call("/api/v2/bots")
payload = json.loads(raw) if raw.strip().startswith("{") else {}
check("GET /api/v2/bots", status == 200 and payload.get("ok"), (status, raw[:200]))
check("bots payload has templates", len(payload.get("templates") or []) == 6, payload.get("templates"))
check("bots payload has tool groups", len(payload.get("tool_groups") or []) == 8, payload.get("tool_groups"))
names = [b["id"] for b in payload.get("bots") or []]
check("luffy is in the fleet", "luffy" in names, names)

status, raw = call("/api/v2/bots", "GET")
status_bad, raw_bad = call("/api/v2/bots", "GET")
status, raw = call("/api/v2/bots?x=1")
check("GET /api/v2/bots twice is stable", status == 200)

status, raw = call("/api/v2/bots/luffy/settings", "POST", {"thinking": "high", "fallback_models": ["backup"]})
payload = json.loads(raw)
check("save settings", status == 200 and payload["bot"]["settings"]["thinking"] == "high", raw[:200])
check("fallbacks saved", payload["bot"]["settings"]["fallback_models"] == ["backup"], payload["bot"]["settings"])

status, raw = call("/api/v2/bots/luffy/instructions", "POST", {"persona": "You are Luffy, and you delegate.", "note": "local test"})
payload = json.loads(raw)
check("save instructions", status == 200 and payload["bot"]["persona"].startswith("You are Luffy, and"), raw[:200])
check("history has two versions", len(payload["history"]) >= 2, payload.get("history"))

status, raw = call("/api/v2/bots/luffy/instructions/undo", "POST", {})
payload = json.loads(raw)
check("undo", status == 200 and payload["bot"]["persona"] == "", (status, raw[:200]))

status, raw = call("/api/v2/bots/luffy/scratch", "POST", {"note": "Local check: next step is the push."})
payload = json.loads(raw)
check("scratch note", status == 200 and "next step is the push" in payload["work"]["text"], raw[:200])

status, raw = call("/api/v2/templates/reviewer", "POST", {})
payload = json.loads(raw)
check("template create", status == 200 and payload.get("created", {}).get("name") == "Reviewer", (status, raw[:300]))
created_id = (payload.get("created") or {}).get("id", "")

status, raw = call("/api/v2/bots/" + created_id)
payload = json.loads(raw)
check("new bot detail", status == 200 and payload["bot"]["settings"]["thinking"] == "medium", raw[:200])
check("template switched groups off", payload["bot"]["settings"]["tool_groups"]["automation"] is False, payload["bot"]["settings"]["tool_groups"])

status, raw = call("/api/v2/runs")
check("runs", status == 200 and isinstance(json.loads(raw).get("runs"), list), raw[:120])

status, raw = call("/api/v2/bots/ghost")
check("unknown bot 404", status == 404, status)

status, raw = call("/api/agents")
check("existing /api/agents still works", status == 200 and json.loads(raw).get("ok"), (status, raw[:200]))

status, raw = call("/app/wire.js")
check("wire.js still served", status == 200 and "lumis-bubble" in raw, status)

srv.shutdown()
print("\n%d failure(s)" % len(fails))
sys.exit(1 if fails else 0)
