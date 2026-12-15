import json
import os
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED = {
    x.strip()
    for x in os.environ.get("TELEGRAM_ALLOWED_USERS", "").split(",")
    if x.strip()
}
NVIDIA_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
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

SYSTEM_PROMPT = (
    "You are Luffy, a sharp, helpful personal AI assistant. "
    "Reply in clear Hinglish (Roman script) when the user speaks Hindi/Hinglish, "
    "and keep answers direct and practical."
)

USER_MODE = {}
CUSTOM_CFG = {}
HISTORY = {}
START_TIME = time.time()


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
    print(f"Health server running on port {PORT}", flush=True)


def http_post(url, payload, headers=None, timeout=60):
    hdrs = {"Content-Type": "application/json", "User-Agent": "LuffyAgent/1.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def tg_call(method, payload, timeout=45):
    return http_post(
        f"https://api.telegram.org/bot{TG_TOKEN}/{method}", payload, timeout=timeout
    )


def send_text(chat_id, text):
    for i in range(0, len(text), 4000):
        tg_call("sendMessage", {"chat_id": chat_id, "text": text[i : i + 4000]})


def call_llm(provider_name, messages):
    cfg = CUSTOM_CFG.get(provider_name) if provider_name == "custom" else PROVIDERS.get(provider_name)
    if not cfg or not cfg.get("url"):
        raise RuntimeError(f"{provider_name} configured nahi hai")
    headers = {}
    if cfg.get("key"):
        headers["Authorization"] = f"Bearer {cfg['key']}"
    data = http_post(
        cfg["url"],
        {"model": cfg["model"], "messages": messages, "max_tokens": 1024},
        headers=headers,
        timeout=60,
    )
    content = data["choices"][0]["message"].get("content") or ""
    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    return cleaned or content.strip()


def ask_ai(chat_id, user_text):
    mode = USER_MODE.get(chat_id, "nvidia")
    hist = HISTORY.setdefault(chat_id, [])
    hist.append({"role": "user", "content": user_text})
    if len(hist) > 12:
        hist[:] = hist[-12:]
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + hist

    order = [mode] + [p for p in ("nvidia", "groq") if p != mode]
    errors = []
    for p in order:
        if p != "custom" and not PROVIDERS[p]["key"]:
            continue
        try:
            reply = call_llm(p, messages)
            hist.append({"role": "assistant", "content": reply})
            return reply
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
        send_text(chat_id, "Luffy Agent live hai bhai! Kuch bhi puch, ya /status /mode /clear use kar.")
        return
    if text == "/clear":
        HISTORY[chat_id] = []
        send_text(chat_id, "Chat memory clear kar di!")
        return
    if text == "/status":
        mins = int((time.time() - START_TIME) // 60)
        mode = USER_MODE.get(chat_id, "nvidia")
        send_text(
            chat_id,
            f"Status: LIVE\nUptime: {mins} min\nActive mode: {mode}\n"
            f"NVIDIA key: {'OK' if NVIDIA_KEY else 'MISSING'}\n"
            f"Groq key: {'OK' if GROQ_KEY else 'MISSING'}",
        )
        return
    if text.startswith("/mode"):
        parts = text.split()
        if len(parts) >= 2 and parts[1] in ("nvidia", "groq"):
            USER_MODE[chat_id] = parts[1]
            send_text(chat_id, f"Mode set: {parts[1]}")
        elif len(parts) >= 4 and parts[1] == "custom":
            CUSTOM_CFG["custom"] = {"url": parts[2], "model": parts[3], "key": parts[4] if len(parts) > 4 else ""}
            USER_MODE[chat_id] = "custom"
            send_text(chat_id, f"Custom Colab/Kaggle mode set: {parts[3]}")
        else:
            send_text(chat_id, "Use: /mode nvidia | /mode groq | /mode custom <url> <model>")
        return

    try:
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass
    reply = ask_ai(chat_id, text)
    send_text(chat_id, reply)


def main():
    if not TG_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN missing!")
    if not ALLOWED:
        raise RuntimeError("TELEGRAM_ALLOWED_USERS missing! Refusing to run an unrestricted bot.")
    start_health_server()
    offset = 0
    print("Luffy Telegram bot polling started...", flush=True)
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
