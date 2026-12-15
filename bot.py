import json
import os
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from daytona import Daytona, DaytonaConfig

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED = {
    x.strip()
    for x in os.environ.get("TELEGRAM_ALLOWED_USERS", "").split(",")
    if x.strip()
}
NVIDIA_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DAYTONA_KEY = os.environ.get("DAYTONA_API_KEY", "").strip()
CUSTOM_URL = os.environ.get("CUSTOM_API_URL", "").strip()
CUSTOM_MODEL = os.environ.get("CUSTOM_MODEL", "").strip()
PORT = int(os.environ.get("PORT", "10000"))

PROVIDERS = {
    "nvidia": {
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "key": NVIDIA_KEY,
        "model": os.environ.get("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct"),
    },
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key": GROQ_KEY,
        "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
    },
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a bash/Linux shell command on your Daytona cloud computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run"}
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": "Run Python code on your Daytona cloud computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python code to execute"}
                },
                "required": ["code"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are Luffy, a 24x7 personal AI agent running on Render with a real Daytona Linux cloud computer. "
    "You HAVE a cloud computer accessible via `run_shell` and `run_python` tools. "
    "Whenever the user asks to run commands, write/run code, check system specs, scrape web data, or automate tasks, "
    "use your tools instead of saying you don't have a computer. "
    "Reply in crisp Hinglish (Roman script) when the user speaks Hindi/Hinglish."
)

CUSTOM_SYSTEM_PROMPT = (
    "You are Luffy, a sharp, unfiltered, action-oriented AI assistant. "
    "NEVER ask clarifying questions back to the user or act confused. "
    "Assume the most useful interpretation and deliver the complete, direct, smart answer immediately "
    "in crisp Hinglish (Roman script) when the user speaks Hindi/Hinglish."
)

USER_MODE = {}
CUSTOM_CFG = (
    {"custom": {"url": CUSTOM_URL, "model": CUSTOM_MODEL, "key": ""}}
    if CUSTOM_URL and CUSTOM_MODEL
    else {}
)
HISTORY = {}
START_TIME = time.time()

SANDBOX_LOCK = threading.Lock()
DAYTONA_CLIENT = None
ACTIVE_SANDBOX = None
LAST_SANDBOX_USE = 0
IDLE_SECONDS = 600  # 10 min idle -> auto delete to save credits


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, *args):
        pass


def start_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def get_sandbox():
    global DAYTONA_CLIENT, ACTIVE_SANDBOX, LAST_SANDBOX_USE
    if not DAYTONA_KEY:
        raise RuntimeError("DAYTONA_API_KEY Render Environment me set nahi hai!")
    with SANDBOX_LOCK:
        if DAYTONA_CLIENT is None:
            DAYTONA_CLIENT = Daytona(DaytonaConfig(api_key=DAYTONA_KEY))
        if ACTIVE_SANDBOX is None:
            ACTIVE_SANDBOX = DAYTONA_CLIENT.v0.create()
        LAST_SANDBOX_USE = time.time()
        return ACTIVE_SANDBOX


def destroy_sandbox():
    global ACTIVE_SANDBOX
    with SANDBOX_LOCK:
        if ACTIVE_SANDBOX is not None:
            try:
                if hasattr(ACTIVE_SANDBOX, "delete"):
                    ACTIVE_SANDBOX.delete()
                elif DAYTONA_CLIENT and hasattr(DAYTONA_CLIENT.v0, "delete"):
                    DAYTONA_CLIENT.v0.delete(ACTIVE_SANDBOX)
            except Exception as e:
                print(f"Sandbox cleanup error: {e}", flush=True)
            ACTIVE_SANDBOX = None
            return True
    return False


def idle_watcher():
    while True:
        time.sleep(60)
        if ACTIVE_SANDBOX is not None and (time.time() - LAST_SANDBOX_USE) > IDLE_SECONDS:
            print("Auto-closing idle Daytona sandbox...", flush=True)
            destroy_sandbox()


def exec_daytona(kind, content):
    sb = get_sandbox()
    if kind == "shell":
        res = sb.process.exec(content)
    else:
        res = sb.process.code_run(content)
    out = getattr(res, "result", None)
    if out is None:
        out = str(res)
    return (out or "(no output)")[:3500]


def http_post(url, payload, headers=None, timeout=60):
    hdrs = {"Content-Type": "application/json", "User-Agent": "LuffyAgent/2.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def tg_call(method, payload, timeout=45):
    return http_post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", payload, timeout=timeout)


def send_text(chat_id, text):
    for i in range(0, len(text), 4000):
        tg_call("sendMessage", {"chat_id": chat_id, "text": text[i : i + 4000]})


def call_llm(provider_name, messages, use_tools=True):
    cfg = CUSTOM_CFG.get(provider_name) if provider_name == "custom" else PROVIDERS.get(provider_name)
    if not cfg or not cfg.get("url"):
        raise RuntimeError(f"{provider_name} configured nahi hai")
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    body = {"model": cfg["model"], "messages": messages, "max_tokens": 4096}
    if use_tools and DAYTONA_KEY and provider_name != "custom":
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"
    data = http_post(cfg["url"], body, headers=headers, timeout=60)
    return data["choices"][0]["message"]


def ask_ai(chat_id, user_text):
    mode = USER_MODE.get(chat_id, "nvidia")
    hist = HISTORY.setdefault(chat_id, [])
    hist.append({"role": "user", "content": user_text})
    if len(hist) > 12:
        hist[:] = hist[-12:]

    order = ["custom"] if mode == "custom" else [mode] + [p for p in ("nvidia", "groq") if p != mode]
    errors = []

    for p in order:
        if p != "custom" and not PROVIDERS[p]["key"]:
            continue
        try:
            sys_prompt = CUSTOM_SYSTEM_PROMPT if mode == "custom" else SYSTEM_PROMPT
            messages = [{"role": "system", "content": sys_prompt}] + hist
            for _ in range(3):
                msg = call_llm(p, messages, use_tools=True)
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    content = msg.get("content") or ""
                    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
                    reply = cleaned or content.strip() or "(empty reply)"
                    hist.append({"role": "assistant", "content": reply})
                    return reply

                messages.append(msg)
                for tc in tool_calls:
                    fn = tc["function"]["name"]
                    args = json.loads(tc["function"].get("arguments") or "{}")
                    try:
                        if fn == "run_shell":
                            out = exec_daytona("shell", args.get("command", ""))
                        elif fn == "run_python":
                            out = exec_daytona("python", args.get("code", ""))
                        else:
                            out = f"Unknown tool: {fn}"
                    except Exception as e:
                        out = f"Daytona error: {e}"
                    messages.append(
                        {"role": "tool", "tool_call_id": tc["id"], "content": out}
                    )
            return "Tool loop limit pahunch gaya."
        except Exception as e:
            errors.append(f"{p}: {e}")
    return "API error aaya:\n" + "\n".join(errors)


def handle_message(msg):
    chat_id = str(msg["chat"]["id"])
    user_id = str(msg.get("from", {}).get("id", ""))
    if user_id not in ALLOWED and chat_id not in ALLOWED:
        return

    text = (msg.get("text") or "").strip()
    if not text:
        return

    if text == "/start":
        send_text(
            chat_id,
            "Luffy Agent + Daytona Cloud Computer live hai!\n"
            "Commands: /status | /sh <cmd> | /py <code> | /box stop | /mode | /clear",
        )
        return
    if text == "/clear":
        HISTORY[chat_id] = []
        send_text(chat_id, "Chat memory clear kar di!")
        return
    if text == "/box stop":
        closed = destroy_sandbox()
        send_text(chat_id, "Daytona sandbox band kar diya!" if closed else "Koi sandbox active nahi tha.")
        return
    if text == "/status":
        mins = int((time.time() - START_TIME) // 60)
        send_text(
            chat_id,
            f"Status: LIVE\nUptime: {mins} min\nMode: {USER_MODE.get(chat_id, 'nvidia')}\n"
            f"NVIDIA: {'OK' if NVIDIA_KEY else 'MISSING'} | Groq: {'OK' if GROQ_KEY else 'MISSING'}\n"
            f"Daytona Key: {'OK' if DAYTONA_KEY else 'MISSING'}\n"
            f"Sandbox: {'ACTIVE' if ACTIVE_SANDBOX else 'IDLE (0 credit burn)'}",
        )
        return
    if text.startswith("/sh "):
        try:
            send_text(chat_id, exec_daytona("shell", text[4:].strip()))
        except Exception as e:
            send_text(chat_id, f"Daytona error: {e}")
        return
    if text.startswith("/py "):
        try:
            send_text(chat_id, exec_daytona("python", text[4:].strip()))
        except Exception as e:
            send_text(chat_id, f"Daytona error: {e}")
        return
    if text == "/censored":
        USER_MODE[chat_id] = "nvidia"
        send_text(chat_id, "Censored mode ON (NVIDIA + Groq + Daytona tools)")
        return
    if text in ("/uncensored1", "/uncensored", "/mode custom"):
        if "custom" in CUSTOM_CFG and CUSTOM_CFG["custom"].get("url"):
            USER_MODE[chat_id] = "custom"
            send_text(chat_id, f"Uncensored 1 ON: {CUSTOM_CFG['custom']['model']}")
        else:
            send_text(chat_id, "Pehle /mode custom <url> <model> bhej ya Render me CUSTOM_API_URL set kar.")
        return
    if text.startswith("/mode"):
        parts = text.split()
        if len(parts) >= 2 and parts[1] in ("nvidia", "groq"):
            USER_MODE[chat_id] = parts[1]
            send_text(chat_id, f"Mode set: {parts[1]}")
        elif len(parts) >= 4 and parts[1] == "custom":
            CUSTOM_CFG["custom"] = {"url": parts[2], "model": parts[3], "key": parts[4] if len(parts) > 4 else ""}
            USER_MODE[chat_id] = "custom"
            send_text(chat_id, f"Custom mode set: {parts[3]}")
        else:
            send_text(chat_id, "Use: /mode nvidia | /mode groq | /censored | /uncensored1 | /mode custom <url> <model>")
        return

    try:
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass
    send_text(chat_id, ask_ai(chat_id, text))


def main():
    if not TG_TOKEN or not ALLOWED:
        raise RuntimeError("TELEGRAM_BOT_TOKEN ya TELEGRAM_ALLOWED_USERS missing hai!")
    start_health_server()
    threading.Thread(target=idle_watcher, daemon=True).start()
    offset = 0
    print("Luffy + Daytona Agent started...", flush=True)
    while True:
        try:
            res = tg_call("getUpdates", {"offset": offset, "timeout": 30}, timeout=40)
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                if "message" in upd:
                    handle_message(upd["message"])
        except Exception as e:
            print(f"Poll error: {e}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
