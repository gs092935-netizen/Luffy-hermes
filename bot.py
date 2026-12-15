import asyncio
import base64
import concurrent.futures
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

import edge_tts
from daytona import Daytona, DaytonaConfig

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED = {x.strip() for x in os.environ.get("TELEGRAM_ALLOWED_USERS", "").split(",") if x.strip()}
NVIDIA_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DAYTONA_KEY = os.environ.get("DAYTONA_API_KEY", "").strip()
COMPOSIO_KEY = os.environ.get("COMPOSIO_API_KEY", "").strip()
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
    "research": "Deep web & social researcher. Cross-verify facts and cite URLs.",
    "outreach": "High-converting cold email & DM specialist. Natural human copy, zero AI buzzwords.",
    "coding": "Senior engineer. Plan via task_plan/findings/progress, test & verify on Daytona.",
    "chief_of_staff": "Executive operator: triage inbox, manage schedule/sheets, prepare drafts for approval.",
}

DEFAULT_SKILLS = {
    "humanizer": "Strip all AI tells: NO em-dashes, NO 'delve/tapestry/leverage/holistic', NO fluff intros/outros. Write like a sharp human.",
    "outreach": "1) Hook with a specific observation about the prospect. 2) State concrete value in 1 line. 3) Low-friction CTA. Keep under 90 words.",
    "planning_with_files": "Break big tasks into: 1. task_plan.md (steps), 2. findings.md (facts/errors), 3. progress.md (status). Update after each step.",
    "research": "Use web_search + fetch_url (or browse_playwright if 403/JS). Cross-check at least 2 sources before concluding.",
}

CUSTOM_SYSTEM_PROMPT = (
    "You are Luffy, a sharp, unfiltered, action-oriented AI assistant. "
    "NEVER ask unnecessary clarifying questions back. Give the complete, direct, smart answer immediately "
    "in crisp Hinglish (Roman script) when the user speaks Hindi/Hinglish. No filler or AI fluff."
)

TOOLS = [
    {"type": "function", "function": {"name": "run_shell", "description": "Run bash command on Daytona Linux cloud computer (RTK log-filtered).", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "run_python", "description": "Run Python code on Daytona cloud computer.", "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}},
    {"type": "function", "function": {"name": "web_search", "description": "Search the web (DuckDuckGo) for live info, Reddit, GitHub, news.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "fetch_url", "description": "Defut clean web reader: strips ads/nav/footer and returns clean article text.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "browse_playwright", "description": "Open any URL in real headless Chrome on Daytona (bypasses JS/403), extract text, and send screenshot proof to Telegram.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "wait_sec": {"type": "integer"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "composio_action", "description": "Execute a Composio app action (e.g. GMAIL_FETCH_EMAILS, GMAIL_CREATE_EMAIL_DRAFT, GOOGLECALENDAR_FIND_EVENT, GOOGLESHEETS_BATCH_GET). Never send emails without user approval.", "parameters": {"type": "object", "properties": {"action_name": {"type": "string"}, "input_json": {"type": "string", "description": "JSON string of action parameters"}}, "required": ["action_name", "input_json"]}}},
    {"type": "function", "function": {"name": "send_telegram_file", "description": "Send a text/md/csv/html/py file directly to the user on Telegram.", "parameters": {"type": "object", "properties": {"filename": {"type": "string"}, "content": {"type": "string"}, "caption": {"type": "string"}}, "required": ["filename", "content"]}}},
    {"type": "function", "function": {"name": "save_memory", "description": "Save an important enduring fact about user/workflow to MEMORY.md.", "parameters": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]}}},
    {"type": "function", "function": {"name": "save_skill", "description": "Save a reusable SOP skill to brain/skills/.", "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "instructions": {"type": "string"}}, "required": ["name", "instructions"]}}},
    {"type": "function", "function": {"name": "search_sessions", "description": "Search past conversation transcripts in brain/sessions.jsonl by keyword.", "parameters": {"type": "object", "properties": {"keyword": {"type": "string"}}, "required": ["keyword"]}}},
    {"type": "function", "function": {"name": "run_parallel_team", "description": "Run multiple specialist subagents in parallel (e.g. Researcher + Critic + Builder) and return all outputs.", "parameters": {"type": "object", "properties": {"tasks": {"type": "array", "items": {"type": "object", "properties": {"role": {"type": "string"}, "task": {"type": "string"}}, "required": ["role", "task"]}}}, "required": ["tasks"]}}},
]

USER_MODE = {}
USER_PROFILE = {}
CAVEMAN_MODE = {}
VOICE_OUT_MODE = {}
CUSTOM_CFG = {"custom": {"url": CUSTOM_URL, "model": CUSTOM_MODEL, "key": ""}} if CUSTOM_URL and CUSTOM_MODEL else {}
HISTORY = {}
TURN_COUNT = {}
START_TIME = time.time()

BRAIN = {
    "SOUL.md": "# Luffy Soul\n- Mission: 24x7 autonomous AI operator for Vikram.\n- Style: Direct, practical, zero fluff, verify before claiming done.\n",
    "USER.md": "# User Profile\n- Name: Vikram Chouhan\n- Role: Remote short-form video editor & AI automation builder\n- Language: Crisp Hinglish (Roman script)\n- Device: Android mobile-first\n",
    "MEMORY.md": "# Persistent Memory\n",
    "crons.json": "[]",
    "sessions.jsonl": "",
}
PROFILE_MEM = {}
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
    hdrs = {"User-Agent": "Mozilla/5.0 (compatible; LuffyAgent/4.0)"}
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
    try:
        raw = http_req(
            f"https://api.github.com/repos/{GH_REPO}/contents/{path}",
            headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"},
        )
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
            body = {"message": msg, "content": base64.b64encode(text_content.encode("utf-8")).decode("utf-8")}
            if sha:
                body["sha"] = sha
            http_req(
                f"https://api.github.com/repos/{GH_REPO}/contents/{path}",
                data=json.dumps(body).encode("utf-8"),
                headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
                method="PUT",
            )
        except Exception as e:
            print(f"GH sync error ({path}): {e}", flush=True)
    threading.Thread(target=_push, daemon=True).start()


def load_brain():
    if not GH_TOKEN:
        SKILLS.update(DEFAULT_SKILLS)
        return
    for fname in ("SOUL.md", "USER.md", "MEMORY.md", "crons.json", "sessions.jsonl"):
        txt, _ = gh_get(f"brain/{fname}")
        if txt is not None:
            BRAIN[fname] = txt
        elif fname == "SOUL.md":
            gh_put("brain/SOUL.md", BRAIN["SOUL.md"], "Init SOUL.md")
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
    for k, v in DEFAULT_SKILLS.items():
        if k not in SKILLS:
            SKILLS[k] = v
            gh_put(f"brain/skills/{k}.md", v, f"Seed skill {k}")
    for p in PROFILES:
        ptxt, _ = gh_get(f"brain/profiles/{p}.md")
        if ptxt:
            PROFILE_MEM[p] = ptxt
    print(f"Brain loaded. Skills: {list(SKILLS.keys())}", flush=True)


def log_session(chat_id, role, text):
    entry = json.dumps({"ts": datetime.now(IST).strftime("%Y-%m-%d %H:%M"), "chat": chat_id, "role": role, "text": text[:500]})
    BRAIN["sessions.jsonl"] = (BRAIN["sessions.jsonl"] + "\n" + entry).strip()[-50000:]
    gh_put("brain/sessions.jsonl", BRAIN["sessions.jsonl"], "Log session")


# --- Daytona Sandbox + RTK Filter + Playwright ---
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


def rtk_trim(text):
    lines = [ln for ln in text.splitlines() if not re.search(r"(Downloading|Installing|Collecting|Requirement already satisfied|\d+%\|)", ln)]
    out = "\n".join(lines).strip()
    return (out[:3500] if len(out) <= 3500 else out[:1200] + "\n...[RTK trimmed]...\n" + out[-2000:]) or "(no output)"


def exec_daytona(kind, content):
    sb = get_sandbox()
    res = sb.process.exec(content) if kind == "shell" else sb.process.code_run(content)
    return rtk_trim(getattr(res, "result", None) or str(res) or "")


def tool_playwright(chat_id, url, wait_sec=3):
    script = f"""
import base64, subprocess, sys
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "playwright"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--no-sandbox"])
    page = b.new_page(viewport={{"width": 1280, "height": 800}})
    page.goto({json.dumps(url)}, timeout=45000, wait_until="domcontentloaded")
    page.wait_for_timeout({int(wait_sec) * 1000})
    txt = page.inner_text("body")[:3000]
    page.screenshot(path="/tmp/shot.png")
    b.close()
with open("/tmp/shot.png", "rb") as f:
    b64 = base64.b64encode(f.read()).decode()
print("TEXT_START\\n" + txt + "\\nTEXT_END")
print("IMG_B64_START\\n" + b64 + "\\nIMG_B64_END")
"""
    sb = get_sandbox()
    res = sb.process.code_run(script)
    raw = getattr(res, "result", None) or str(res)
    img_m = re.search(r"IMG_B64_START\n(.*?)\nIMG_B64_END", raw, flags=re.S)
    if img_m:
        try:
            send_media(chat_id, "photo", "screenshot.png", base64.b64decode(img_m.group(1).strip()), caption=f"📸 {url}")
        except Exception as e:
            print(f"Photo send err: {e}", flush=True)
    txt_m = re.search(r"TEXT_START\n(.*?)\nTEXT_END", raw, flags=re.S)
    return (txt_m.group(1).strip() if txt_m else raw[:2500])


# --- Defut Clean Web Reader & Search ---
def clean_html_text(raw_html):
    txt = re.sub(r"(?is)<(script|style|nav|footer|header|aside|noscript).*?>.*?</\1>", " ", raw_html)
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return txt.strip()[:4000]


def tool_web_search(query):
    raw = http_req("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query), timeout=20).decode("utf-8", errors="ignore")
    results = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', raw, flags=re.S)
    snippets = re.findall(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', raw, flags=re.S)
    out = []
    for i, (href, title) in enumerate(results[:6]):
        out.append(f"{i+1}. {clean_html_text(title)}\n   URL: {href}\n   {clean_html_text(snippets[i]) if i < len(snippets) else ''}")
    return "\n".join(out) or "No results found."


def tool_fetch_url(url):
    return clean_html_text(http_req(url, timeout=25).decode("utf-8", errors="ignore")) or "Empty page."


# --- Composio Business Apps ---
def tool_composio(action_name, input_json):
    if not COMPOSIO_KEY:
        return "COMPOSIO_API_KEY Render me set nahi hai. composio.dev se free key le kar add karo."
    params = json.loads(input_json) if isinstance(input_json, str) and input_json.strip() else {}
    res = http_post(
        f"https://backend.composio.dev/api/v2/actions/{action_name}/execute",
        {"input": params},
        headers={"x-api-key": COMPOSIO_KEY},
        timeout=45,
    )
    return json.dumps(res)[:3500]


# --- Telegram Helpers & Voice ---
def tg_call(method, payload, timeout=45):
    return http_post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", payload, timeout=timeout)


def send_text(chat_id, text):
    for i in range(0, len(text), 4000):
        tg_call("sendMessage", {"chat_id": chat_id, "text": text[i : i + 4000]})


def send_media(chat_id, kind, filename, content_bytes, caption=""):
    method = {"document": "sendDocument", "photo": "sendPhoto", "voice": "sendVoice"}[kind]
    boundary = uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode()]
    if caption:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption[:900]}\r\n".encode())
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{kind}\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
        + content_bytes
        + f"\r\n--{boundary}--\r\n".encode()
    )
    http_req(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST", timeout=45)


def transcribe_voice(file_id):
    if not GROQ_KEY:
        return None
    fpath = tg_call("getFile", {"file_id": file_id})["result"]["file_path"]
    audio = http_req(f"https://api.telegram.org/file/bot{TG_TOKEN}/{fpath}", timeout=30)
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-large-v3-turbo\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.ogg\"\r\nContent-Type: audio/ogg\r\n\r\n".encode()
        + audio
        + f"\r\n--{boundary}--\r\n".encode()
    )
    raw = http_req("https://api.groq.com/openai/v1/audio/transcriptions", data=body, headers={"Authorization": f"Bearer {GROQ_KEY}", "Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST", timeout=45)
    return json.loads(raw.decode("utf-8")).get("text", "").strip()


def send_voice_reply(chat_id, text):
    async def _gen():
        comm = edge_tts.Communicate(text[:1000], "en-IN-PrabhatNeural")
        await comm.save("/tmp/reply.mp3")
    asyncio.run(_gen())
    with open("/tmp/reply.mp3", "rb") as f:
        send_media(chat_id, "voice", "reply.mp3", f.read())


# --- AI Engine & Auto-Memory ---
def build_system_prompt(chat_id, mode):
    if mode == "custom":
        return CUSTOM_SYSTEM_PROMPT
    prof = USER_PROFILE.get(chat_id, "default")
    caveman = "CAVEMAN MODE ON: Reply in ultra-compressed bullet fragments (65% fewer words, zero filler)." if CAVEMAN_MODE.get(chat_id) else ""
    skills_list = ", ".join(SKILLS.keys()) if SKILLS else "none"
    return (
        f"You are Luffy Beast v4 (7-Level Autonomous Agent). Profile: {prof} ({PROFILES.get(prof, '')}).\n"
        f"{caveman}\n"
        "Rules: Be direct, zero AI fluff/em-dashes, NEVER ask needless questions. Reply in crisp Hinglish (Roman script) for Hindi/Hinglish. "
        "Always verify outputs via Daytona/Playwright before claiming done. Ask approval before external sends.\n"
        f"Skills: {skills_list}\n\n"
        f"{BRAIN['SOUL.md']}\n{BRAIN['USER.md']}\n{PROFILE_MEM.get(prof, '')}\n{BRAIN['MEMORY.md'][-1500:]}"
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
    return http_post(cfg["url"], body, headers=headers, timeout=90)["choices"][0]["message"]


def auto_extract_memory(recent_msgs):
    if not GROQ_KEY:
        return
    def _run():
        try:
            prompt = "Extract at most 1 new enduring user preference/fact (or 'NONE') from this chat. Output 1 short bullet line only:\n" + json.dumps(recent_msgs[-4:])
            m = call_llm("groq", [{"role": "user", "content": prompt}], use_tools=False)
            fact = clean_reply(m.get("content") or "")
            if fact and "NONE" not in fact.upper() and fact not in BRAIN["MEMORY.md"]:
                BRAIN["MEMORY.md"] += f"- {fact.lstrip('- ')}\n"
                gh_put("brain/MEMORY.md", BRAIN["MEMORY.md"], "Auto-memory update")
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def run_tool(chat_id, fn, args):
    if fn == "run_shell":
        return exec_daytona("shell", args.get("command", ""))
    if fn == "run_python":
        return exec_daytona("python", args.get("code", ""))
    if fn == "web_search":
        return tool_web_search(args.get("query", ""))
    if fn == "fetch_url":
        return tool_fetch_url(args.get("url", ""))
    if fn == "browse_playwright":
        return tool_playwright(chat_id, args["url"], args.get("wait_sec", 3))
    if fn == "composio_action":
        return tool_composio(args["action_name"], args.get("input_json", "{}"))
    if fn == "send_telegram_file":
        send_media(chat_id, "document", args["filename"], args["content"].encode("utf-8"), args.get("caption", ""))
        return f"Sent file {args['filename']} to Telegram."
    if fn == "save_memory":
        prof = USER_PROFILE.get(chat_id, "default")
        fact = f"- {args['fact'].strip()}\n"
        if prof != "default":
            PROFILE_MEM[prof] = PROFILE_MEM.get(prof, "") + fact
            gh_put(f"brain/profiles/{prof}.md", PROFILE_MEM[prof], f"Update {prof} memory")
        else:
            BRAIN["MEMORY.md"] += fact
            gh_put("brain/MEMORY.md", BRAIN["MEMORY.md"], "Add memory")
        return "Memory saved."
    if fn == "save_skill":
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", args["name"].lower())
        SKILLS[name] = args["instructions"]
        gh_put(f"brain/skills/{name}.md", args["instructions"], f"Save skill {name}")
        return f"Skill '{name}' saved."
    if fn == "search_sessions":
        kw = args.get("keyword", "").lower()
        hits = [ln for ln in BRAIN["sessions.jsonl"].splitlines() if kw in ln.lower()]
        return "\n".join(hits[-10:]) or "No past sessions matched."
    if fn == "run_parallel_team":
        def _worker(t):
            for p in ("groq", "nvidia"):
                if PROVIDERS[p]["key"]:
                    try:
                        m = call_llm(p, [{"role": "system", "content": f"Specialist Subagent ({t['role']}). Be factual & concise."}, {"role": "user", "content": t["task"]}], use_tools=False)
                        return f"[{t['role']}]:\n{clean_reply(m.get('content') or '')}"
                    except Exception:
                        pass
            return f"[{t['role']}]: failed"
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            return "\n\n".join(ex.map(_worker, args.get("tasks", [])[:3]))[:3500]
    return f"Unknown tool: {fn}"


def ask_ai(chat_id, user_text, max_turns=8):
    mode = USER_MODE.get(chat_id, "nvidia")
    hist = HISTORY.setdefault(chat_id, [])
    matched_skills = [f"\n[SKILL {k}]:\n{v}" for k, v in SKILLS.items() if k in user_text.lower()]
    hist.append({"role": "user", "content": user_text + "".join(matched_skills)})
    if len(hist) > 12:
        hist[:] = hist[-12:]
    log_session(chat_id, "user", user_text)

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
                    log_session(chat_id, "assistant", reply)
                    TURN_COUNT[chat_id] = TURN_COUNT.get(chat_id, 0) + 1
                    if TURN_COUNT[chat_id] % 4 == 0:
                        auto_extract_memory(hist)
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


def background_loop():
    while True:
        time.sleep(60)
        if ACTIVE_SANDBOX is not None and (time.time() - LAST_SANDBOX_USE) > IDLE_SECONDS:
            destroy_sandbox()
        try:
            now_ist = datetime.now(IST)
            hhmm, today = now_ist.strftime("%H:%M"), now_ist.strftime("%Y-%m-%d")
            for c in json.loads(BRAIN.get("crons.json") or "[]"):
                if c["time"] == hhmm and CRON_LAST_RUN.get(c["id"]) != today:
                    CRON_LAST_RUN[c["id"]] = today
                    out = ask_ai(c["chat_id"], f"[SCHEDULED CRON]: {c['prompt']}", max_turns=5)
                    send_text(c["chat_id"], f"⏰ Scheduled Task:\n{out}")
        except Exception as e:
            print(f"Cron error: {e}", flush=True)


def handle_message(msg):
    chat_id = str(msg["chat"]["id"])
    user_id = str(msg.get("from", {}).get("id", ""))
    if user_id not in ALLOWED and chat_id not in ALLOWED:
        return

    is_voice = "voice" in msg or "audio" in msg
    text = (msg.get("text") or "").strip()
    if not text and is_voice:
        text = transcribe_voice((msg.get("voice") or msg.get("audio"))["file_id"]) or ""
        if text:
            send_text(chat_id, f"🎤 Sun liya: {text}")
    if not text:
        return

    if text == "/start":
        send_text(chat_id, "Luffy Beast v4 (100% Edition) live!\n/censored | /uncensored1 | /goal | /remember | /recall | /memory | /skill | /skills | /cron | /profile | /caveman | /voice | /sh | /py | /box stop | /status | /clear")
        return
    if text == "/clear":
        HISTORY[chat_id] = []
        send_text(chat_id, "Chat memory clear!")
        return
    if text == "/box stop":
        send_text(chat_id, "Daytona sandbox band!" if destroy_sandbox() else "Sandbox idle hai.")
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
            send_text(chat_id, "CUSTOM_API_URL set nahi hai.")
        return
    if text.startswith("/caveman"):
        CAVEMAN_MODE[chat_id] = not CAVEMAN_MODE.get(chat_id, False)
        send_text(chat_id, f"Caveman mode: {'ON (65% fewer tokens)' if CAVEMAN_MODE[chat_id] else 'OFF'}")
        return
    if text.startswith("/voice"):
        VOICE_OUT_MODE[chat_id] = "on" in text.lower() or not VOICE_OUT_MODE.get(chat_id, False)
        send_text(chat_id, f"Voice Reply: {'ON' if VOICE_OUT_MODE[chat_id] else 'OFF'}")
        return
    if text == "/status":
        mins = int((time.time() - START_TIME) // 60)
        send_text(
            chat_id,
            f"Status: LIVE (Beast v4 100%)\nUptime: {mins}m | Mode: {USER_MODE.get(chat_id, 'nvidia')} | Profile: {USER_PROFILE.get(chat_id, 'default')}\n"
            f"NVIDIA: {'OK' if NVIDIA_KEY else 'NO'} | Groq: {'OK' if GROQ_KEY else 'NO'} | Daytona: {'OK' if DAYTONA_KEY else 'NO'}\n"
            f"GitHub Brain: {'OK' if GH_TOKEN else 'NO'} | Composio: {'OK' if COMPOSIO_KEY else 'NO'}\n"
            f"Sandbox: {'ACTIVE' if ACTIVE_SANDBOX else 'IDLE'} | Skills: {len(SKILLS)}",
        )
        return
    if text.startswith("/remember "):
        BRAIN["MEMORY.md"] += f"- {text[10:].strip()}\n"
        gh_put("brain/MEMORY.md", BRAIN["MEMORY.md"], "Remember fact")
        send_text(chat_id, "Memory saved!")
        return
    if text.startswith("/recall "):
        kw = text[8:].strip().lower()
        hits = [ln for ln in BRAIN["sessions.jsonl"].splitlines() if kw in ln.lower()]
        send_text(chat_id, "\n".join(hits[-8:]) or "Koi purani chat match nahi mili.")
        return
    if text == "/memory":
        send_text(chat_id, f"{BRAIN['SOUL.md']}\n{BRAIN['USER.md']}\n{BRAIN['MEMORY.md']}"[-3800:])
        return
    if text == "/skills":
        send_text(chat_id, "Skills:\n" + "\n".join(f"- {k}" for k in SKILLS))
        return
    if text.startswith("/skill ") and "|" in text[7:]:
        name, sop = text[7:].split("|", 1)
        k = re.sub(r"[^a-zA-Z0-9_-]", "_", name.strip().lower())
        SKILLS[k] = sop.strip()
        gh_put(f"brain/skills/{k}.md", sop.strip(), f"Add skill {k}")
        send_text(chat_id, f"Skill '{k}' saved!")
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
                gh_put("brain/crons.json", BRAIN["crons.json"], "Del cron")
                send_text(chat_id, "Cron deleted.")
        return
    if text.startswith("/goal "):
        send_text(chat_id, "🎯 Goal start (Planning-with-Files + Parallel Subagents)...")
        gp = (
            f"GOAL: {text[6:].strip()}\n"
            "Use planning_with_files (task_plan, findings, progress). Use run_parallel_team, web_search, fetch_url, "
            "browse_playwright (with screenshot proof), or Daytona tools. Save final deliverable or send via send_telegram_file."
        )
        send_text(chat_id, ask_ai(chat_id, gp, max_turns=8))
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
        return

    try:
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass
    reply = ask_ai(chat_id, text)
    send_text(chat_id, reply)
    if VOICE_OUT_MODE.get(chat_id) or is_voice:
        try:
            send_voice_reply(chat_id, reply)
        except Exception as e:
            print(f"TTS err: {e}", flush=True)


def main():
    if not TG_TOKEN or not ALLOWED:
        raise RuntimeError("TELEGRAM_BOT_TOKEN ya TELEGRAM_ALLOWED_USERS missing!")
    load_brain()
    start_health_server()
    threading.Thread(target=background_loop, daemon=True).start()
    offset = 0
    print("Luffy Beast v4 (100% Edition) started...", flush=True)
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
