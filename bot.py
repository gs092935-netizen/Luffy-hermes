import base64
import html as html_lib
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

from daytona import Daytona, DaytonaConfig

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED = {x.strip() for x in os.environ.get("TELEGRAM_ALLOWED_USERS", "").split(",") if x.strip()}
NVIDIA_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DAYTONA_KEY = os.environ.get("DAYTONA_API_KEY", "").strip()
CUSTOM_URL = os.environ.get("CUSTOM_API_URL", "").strip()
CUSTOM_MODEL = os.environ.get("CUSTOM_MODEL", "").strip()
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GH_REPO = os.environ.get("GITHUB_REPO", "gs092935-netizen/Luffy-hermes").strip()
PORT = int(os.environ.get("PORT", "10000"))
IST = timezone(timedelta(hours=5, minutes=30))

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

PROFILES = {
    "default": "General 24x7 personal AI operator.",
    "research": "Deep web researcher. Always verify facts across sources and cite URLs.",
    "outreach": "High-converting cold outreach & copywriter. Write natural human copy, zero AI buzzwords.",
    "coding": "Senior software engineer. Plan with task_plan/findings/progress, test code on Daytona before replying.",
}

CUSTOM_SYSTEM_PROMPT = (
    "You are Luffy, a sharp, unfiltered, action-oriented AI assistant. "
    "NEVER ask unnecessary clarifying questions back. Give the complete, direct, smart answer immediately "
    "in crisp Hinglish (Roman script) when the user speaks Hindi/Hinglish. No filler or AI fluff."
)

TOOLS = [
    {"type": "function", "function": {"name": "run_shell", "description": "Run bash command on Daytona Linux cloud computer.", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "run_python", "description": "Run Python code on Daytona cloud computer.", "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}},
    {"type": "function", "function": {"name": "web_search", "description": "Search the web (DuckDuckGo) for live info, Reddit, GitHub, news.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "fetch_url", "description": "Read clean main text of any webpage (ads/nav stripped).", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "send_telegram_file", "description": "Send a text/md/csv/html/py file directly to the user on Telegram.", "parameters": {"type": "object", "properties": {"filename": {"type": "string"}, "content": {"type": "string"}, "caption": {"type": "string"}}, "required": ["filename", "content"]}}},
    {"type": "function", "function": {"name": "save_memory", "description": "Save an important enduring fact about the user or workflow to persistent MEMORY.md.", "parameters": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]}}},
    {"type": "function", "function": {"name": "save_skill", "description": "Save a reusable step-by-step SOP skill to brain/skills/.", "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "instructions": {"type": "string"}}, "required": ["name", "instructions"]}}},
    {"type": "function", "function": {"name": "spawn_subagent", "description": "Delegate a focused subtask to a specialist subagent (researcher/critic/writer) and get its verified output.", "parameters": {"type": "object", "properties": {"role": {"type": "string"}, "task": {"type": "string"}}, "required": ["role", "task"]}}},
]

USER_MODE = {}
USER_PROFILE = {}
CUSTOM_CFG = {"custom": {"url": CUSTOM_URL, "model": CUSTOM_MODEL, "key": ""}} if CUSTOM_URL and CUSTOM_MODEL else {}
HISTORY = {}
START_TIME = time.time()

BRAIN = {
    "USER.md": "# User Profile\n- Name: Vikram\n- Language: Crisp Hinglish (Roman script)\n- Device: Mobile-first (Android)\n",
    "MEMORY.md": "# Persistent Memory\n",
    "crons.json": "[]",
}
SKILLS = {}
CRON_LAST_RUN = {}

SANDBOX_LOCK = threading.Lock()
DAYTONA_CLIENT = None
ACTIVE_SANDBOX = None
LAST_SANDBOX_USE = 0
IDLE_SECONDS = 600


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


def http_req(url, data=None, headers=None, method="GET", timeout=60):
    hdrs = {"User-Agent": "Mozilla/5.0 (compatible; LuffyAgent/3.0)"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_post(url, payload, headers=None, timeout=60):
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    raw = http_req(url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST", timeout=timeout)
    return json.loads(raw.decode("utf-8"))


# --- GitHub Second Brain Sync ---
def gh_get(path):
    if not GH_TOKEN:
        return None, None
    url = f"https://api.github.com/repos/{GH_REPO}/contents/{path}"
    try:
        raw = http_req(url, headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"})
        data = json.loads(raw.decode("utf-8"))
        return base64.b64decode(data["content"]).decode("utf-8"), data["sha"]
    except Exception:
        return None, None


def gh_put(path, text_content, msg="Luffy brain sync"):
    if not GH_TOKEN:
        return
    def _push():
        try:
            _, sha = gh_get(path)
            url = f"https://api.github.com/repos/{GH_REPO}/contents/{path}"
            body = {"message": msg, "content": base64.b64encode(text_content.encode("utf-8")).decode("utf-8")}
            if sha:
                body["sha"] = sha
            http_req(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
                method="PUT",
            )
        except Exception as e:
            print(f"GH sync error ({path}): {e}", flush=True)
    threading.Thread(target=_push, daemon=True).start()


def load_brain():
    if not GH_TOKEN:
        return
    for fname in ("USER.md", "MEMORY.md", "crons.json"):
        txt, _ = gh_get(f"brain/{fname}")
        if txt is not None:
            BRAIN[fname] = txt
    try:
        raw = http_req(
            f"https://api.github.com/repos/{GH_REPO}/contents/brain/skills",
            headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"},
        )
        for item in json.loads(raw.decode("utf-8")):
            if item["name"].endswith(".md"):
                stxt, _ = gh_get(f"brain/skills/{item['name']}")
                if stxt:
                    SKILLS[item["name"][:-3]] = stxt
    except Exception:
        pass
    print(f"Brain loaded. Skills: {list(SKILLS.keys())}", flush=True)


# --- Daytona Sandbox ---
def get_sandbox():
    global DAYTONA_CLIENT, ACTIVE_SANDBOX, LAST_SANDBOX_USE
    if not DAYTONA_KEY:
        raise RuntimeError("DAYTONA_API_KEY missing!")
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


def exec_daytona(kind, content):
    sb = get_sandbox()
    res = sb.process.exec(content) if kind == "shell" else sb.process.code_run(content)
    out = getattr(res, "result", None) or str(res) or "(no output)"
    return out[:3500]


# --- Defut Clean Web Reader & Search ---
def clean_html_text(raw_html):
    txt = re.sub(r"(?is)<(script|style|nav|footer|header|aside|noscript).*?>.*?</\1>", " ", raw_html)
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return txt.strip()[:4000]


def tool_web_search(query):
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
    raw = http_req(url, timeout=20).decode("utf-8", errors="ignore")
    results = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', raw, flags=re.S)
    snippets = re.findall(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', raw, flags=re.S)
    out = []
    for i, (href, title) in enumerate(results[:6]):
        t = clean_html_text(title)
        s = clean_html_text(snippets[i]) if i < len(snippets) else ""
        out.append(f"{i+1}. {t}\n   URL: {href}\n   {s}")
    return "\n".join(out) or "No results found."


def tool_fetch_url(url):
    raw = http_req(url, timeout=25).decode("utf-8", errors="ignore")
    return clean_html_text(raw) or "Empty page."


# --- Telegram Helpers ---
def tg_call(method, payload, timeout=45):
    return http_post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", payload, timeout=timeout)


def send_text(chat_id, text):
    for i in range(0, len(text), 4000):
        tg_call("sendMessage", {"chat_id": chat_id, "text": text[i : i + 4000]})


def send_document(chat_id, filename, content_bytes, caption=""):
    boundary = uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode(),
    ]
    if caption:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:900]}\r\n".encode())
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
        + content_bytes
        + f"\r\n--{boundary}--\r\n".encode()
    )
    body = b"".join(parts)
    http_req(
        f"https://api.telegram.org/bot{TG_TOKEN}/sendDocument",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
        timeout=45,
    )


def transcribe_voice(file_id):
    if not GROQ_KEY:
        return None
    info = tg_call("getFile", {"file_id": file_id})
    fpath = info["result"]["file_path"]
    audio = http_req(f"https://api.telegram.org/file/bot{TG_TOKEN}/{fpath}", timeout=30)
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-large-v3-turbo\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.ogg\"\r\nContent-Type: audio/ogg\r\n\r\n".encode()
        + audio
        + f"\r\n--{boundary}--\r\n".encode()
    )
    raw = http_req(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        data=body,
        headers={"Authorization": f"Bearer {GROQ_KEY}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
        timeout=45,
    )
    return json.loads(raw.decode("utf-8")).get("text", "").strip()


# --- AI Engine ---
def build_system_prompt(chat_id, mode):
    if mode == "custom":
        return CUSTOM_SYSTEM_PROMPT
    prof = USER_PROFILE.get(chat_id, "default")
    skills_list = ", ".join(SKILLS.keys()) if SKILLS else "none"
    return (
        f"You are Luffy, a 24x7 Level-7 Beast AI Agent. Active profile: {prof} ({PROFILES.get(prof, '')}).\n"
        "Rules: Be direct, compressed (no filler/recap), human-sounding (no em-dashes), and NEVER ask needless questions. "
        "Reply in crisp Hinglish (Roman script) when user speaks Hindi/Hinglish. "
        "Before external irreversible actions (sending emails/DMs/purchases), prepare drafts and ask approval.\n"
        f"Available SOP skills: {skills_list}\n\n"
        f"{BRAIN['USER.md']}\n{BRAIN['MEMORY.md'][-1500:]}"
    )


def clean_reply(content):
    if "</think>" in content:
        content = content.split("</think>", 1)[-1]
    return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip() or "(empty reply)"


def call_llm(provider_name, messages, use_tools=True):
    cfg = CUSTOM_CFG.get("custom") if provider_name == "custom" else PROVIDERS.get(provider_name)
    if not cfg or not cfg.get("url"):
        raise RuntimeError(f"{provider_name} configured nahi hai")
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    body = {"model": cfg["model"], "messages": messages, "max_tokens": 4096}
    if use_tools and provider_name != "custom":
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"
    data = http_post(cfg["url"], body, headers=headers, timeout=90)
    return data["choices"][0]["message"]


def run_tool(chat_id, fn, args):
    if fn == "run_shell":
        return exec_daytona("shell", args.get("command", ""))
    if fn == "run_python":
        return exec_daytona("python", args.get("code", ""))
    if fn == "web_search":
        return tool_web_search(args.get("query", ""))
    if fn == "fetch_url":
        return tool_fetch_url(args.get("url", ""))
    if fn == "send_telegram_file":
        send_document(chat_id, args["filename"], args["content"].encode("utf-8"), args.get("caption", ""))
        return f"Sent file {args['filename']} to Telegram."
    if fn == "save_memory":
        fact = f"- {args['fact'].strip()}\n"
        BRAIN["MEMORY.md"] += fact
        gh_put("brain/MEMORY.md", BRAIN["MEMORY.md"], "Add memory")
        return "Saved to MEMORY.md."
    if fn == "save_skill":
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", args["name"].lower())
        SKILLS[name] = args["instructions"]
        gh_put(f"brain/skills/{name}.md", args["instructions"], f"Save skill {name}")
        return f"Skill '{name}' saved."
    if fn == "spawn_subagent":
        sub_msgs = [
            {"role": "system", "content": f"You are a specialist subagent ({args['role']}). Be thorough, factual, and concise."},
            {"role": "user", "content": args["task"]},
        ]
        for p in ("groq", "nvidia"):
            if PROVIDERS[p]["key"]:
                try:
                    m = call_llm(p, sub_msgs, use_tools=False)
                    return clean_reply(m.get("content") or "")[:3000]
                except Exception:
                    pass
        return "Subagent failed."
    return f"Unknown tool: {fn}"


def ask_ai(chat_id, user_text, max_turns=6):
    mode = USER_MODE.get(chat_id, "nvidia")
    hist = HISTORY.setdefault(chat_id, [])
    matched_skills = [f"\n[SKILL {k}]:\n{v}" for k, v in SKILLS.items() if k in user_text.lower()]
    prompt_text = user_text + ("".join(matched_skills) if matched_skills else "")

    hist.append({"role": "user", "content": prompt_text})
    if len(hist) > 12:
        hist[:] = hist[-12:]

    order = ["custom"] if mode == "custom" else [mode] + [p for p in ("nvidia", "groq") if p != mode]
    errors = []

    for p in order:
        if p != "custom" and not PROVIDERS[p]["key"]:
            continue
        try:
            messages = [{"role": "system", "content": build_system_prompt(chat_id, mode)}] + hist
            for _ in range(max_turns):
                msg = call_llm(p, messages, use_tools=(mode != "custom"))
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    reply = clean_reply(msg.get("content") or "")
                    hist.append({"role": "assistant", "content": reply})
                    return reply
                messages.append(msg)
                for tc in tool_calls:
                    fn = tc["function"]["name"]
                    args = json.loads(tc["function"].get("arguments") or "{}")
                    try:
                        out = run_tool(chat_id, fn, args)
                    except Exception as e:
                        out = f"Tool error: {e}"
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
            return "Hard-stop: max tool turns reached."
        except Exception as e:
            errors.append(f"{p}: {e}")
    return "API error:\n" + "\n".join(errors)


# --- Background Watchers (Sandbox Idle + Cron Jobs) ---
def background_loop():
    while True:
        time.sleep(60)
        if ACTIVE_SANDBOX is not None and (time.time() - LAST_SANDBOX_USE) > IDLE_SECONDS:
            destroy_sandbox()
        try:
            now_ist = datetime.now(IST)
            hhmm = now_ist.strftime("%H:%M")
            today = now_ist.strftime("%Y-%m-%d")
            crons = json.loads(BRAIN.get("crons.json") or "[]")
            for c in crons:
                cid = c["id"]
                if c["time"] == hhmm and CRON_LAST_RUN.get(cid) != today:
                    CRON_LAST_RUN[cid] = today
                    out = ask_ai(c["chat_id"], f"[SCHEDULED CRON TASK]: {c['prompt']}", max_turns=4)
                    send_text(c["chat_id"], f"⏰ Scheduled Task:\n{out}")
        except Exception as e:
            print(f"Cron error: {e}", flush=True)


def handle_message(msg):
    chat_id = str(msg["chat"]["id"])
    user_id = str(msg.get("from", {}).get("id", ""))
    if user_id not in ALLOWED and chat_id not in ALLOWED:
        return

    text = (msg.get("text") or "").strip()
    if not text and ("voice" in msg or "audio" in msg):
        fid = (msg.get("voice") or msg.get("audio"))["file_id"]
        text = transcribe_voice(fid) or ""
        if text:
            send_text(chat_id, f"🎤 Sun liya: {text}")
    if not text:
        return

    if text == "/start":
        send_text(chat_id, "Luffy Beast v3 live!\nCommands: /censored | /uncensored1 | /goal | /remember | /memory | /skill | /skills | /cron | /profile | /sh | /py | /box stop | /status | /clear")
        return
    if text == "/clear":
        HISTORY[chat_id] = []
        send_text(chat_id, "Chat memory clear!")
        return
    if text == "/box stop":
        send_text(chat_id, "Daytona sandbox band!" if destroy_sandbox() else "Sandbox pehle se idle hai.")
        return
    if text == "/censored":
        USER_MODE[chat_id] = "nvidia"
        send_text(chat_id, "Censored mode ON (NVIDIA + Groq + Beast Tools)")
        return
    if text in ("/uncensored1", "/uncensored"):
        if CUSTOM_CFG.get("custom", {}).get("url"):
            USER_MODE[chat_id] = "custom"
            send_text(chat_id, f"Uncensored 1 ON: {CUSTOM_CFG['custom']['model']}")
        else:
            send_text(chat_id, "CUSTOM_API_URL set nahi hai. /mode custom <url> <model> bhej.")
        return
    if text == "/status":
        mins = int((time.time() - START_TIME) // 60)
        send_text(
            chat_id,
            f"Status: LIVE (Beast v3)\nUptime: {mins}m | Mode: {USER_MODE.get(chat_id, 'nvidia')} | Profile: {USER_PROFILE.get(chat_id, 'default')}\n"
            f"NVIDIA: {'OK' if NVIDIA_KEY else 'NO'} | Groq: {'OK' if GROQ_KEY else 'NO'} | Daytona: {'OK' if DAYTONA_KEY else 'NO'} | GitHub Brain: {'OK' if GH_TOKEN else 'NO'}\n"
            f"Sandbox: {'ACTIVE' if ACTIVE_SANDBOX else 'IDLE'} | Skills: {len(SKILLS)}",
        )
        return
    if text.startswith("/remember "):
        fact = f"- {text[10:].strip()}\n"
        BRAIN["MEMORY.md"] += fact
        gh_put("brain/MEMORY.md", BRAIN["MEMORY.md"], "Remember fact")
        send_text(chat_id, "Memory me save kar liya!")
        return
    if text == "/memory":
        send_text(chat_id, f"{BRAIN['USER.md']}\n{BRAIN['MEMORY.md']}"[-3800:])
        return
    if text == "/skills":
        send_text(chat_id, "Saved Skills:\n" + ("\n".join(f"- {k}" for k in SKILLS) or "None yet. Use /skill <name> | <SOP>"))
        return
    if text.startswith("/skill "):
        if "|" in text[7:]:
            name, sop = text[7:].split("|", 1)
            k = re.sub(r"[^a-zA-Z0-9_-]", "_", name.strip().lower())
            SKILLS[k] = sop.strip()
            gh_put(f"brain/skills/{k}.md", sop.strip(), f"Add skill {k}")
            send_text(chat_id, f"Skill '{k}' saved!")
        else:
            send_text(chat_id, "Format: /skill <name> | <step-by-step instructions>")
        return
    if text.startswith("/profile "):
        p = text[9:].strip().lower()
        if p in PROFILES:
            USER_PROFILE[chat_id] = p
            send_text(chat_id, f"Profile set: {p}")
        else:
            send_text(chat_id, f"Available: {', '.join(PROFILES.keys())}")
        return
    if text.startswith("/cron "):
        crons = json.loads(BRAIN.get("crons.json") or "[]")
        parts = text.split(maxsplit=3)
        if parts[1] == "list":
            send_text(chat_id, "\n".join(f"{i+1}. [{c['time']} IST] {c['prompt']}" for i, c in enumerate(crons)) or "No crons.")
        elif parts[1] == "add" and len(parts) == 4:
            crons.append({"id": uuid.uuid4().hex[:6], "time": parts[2], "prompt": parts[3], "chat_id": chat_id})
            BRAIN["crons.json"] = json.dumps(crons, indent=2)
            gh_put("brain/crons.json", BRAIN["crons.json"], "Add cron")
            send_text(chat_id, f"Cron added at {parts[2]} IST!")
        elif parts[1] == "del" and len(parts) >= 3:
            idx = int(parts[2]) - 1
            if 0 <= idx < len(crons):
                crons.pop(idx)
                BRAIN["crons.json"] = json.dumps(crons, indent=2)
                gh_put("brain/crons.json", BRAIN["crons.json"], "Delete cron")
                send_text(chat_id, "Cron deleted.")
        return
    if text.startswith("/goal "):
        goal = text[6:].strip()
        send_text(chat_id, "🎯 Goal start kar raha hoon (Planning + Subagents)...")
        goal_prompt = (
            f"BIG GOAL: {goal}\n"
            "First plan into steps (task_plan, findings, progress). Use web_search, fetch_url, spawn_subagent, or Daytona tools to execute and verify. "
            "Deliver the final complete output (or send a file via send_telegram_file)."
        )
        send_text(chat_id, ask_ai(chat_id, goal_prompt, max_turns=6))
        return
    if text.startswith("/sh "):
        send_text(chat_id, exec_daytona("shell", text[4:].strip()))
        return
    if text.startswith("/py "):
        send_text(chat_id, exec_daytona("python", text[4:].strip()))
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
            send_text(chat_id, "Use: /censored | /uncensored1 | /mode nvidia | /mode groq | /mode custom <url> <model>")
        return

    try:
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass
    send_text(chat_id, ask_ai(chat_id, text))


def main():
    if not TG_TOKEN or not ALLOWED:
        raise RuntimeError("TELEGRAM_BOT_TOKEN ya TELEGRAM_ALLOWED_USERS missing!")
    load_brain()
    start_health_server()
    threading.Thread(target=background_loop, daemon=True).start()
    offset = 0
    print("Luffy Beast v3 started...", flush=True)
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
