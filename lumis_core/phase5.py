"""Phase 5 - Rakazo-style studio for Luffy.

Seven features, all durable through the same Postgres `app_kv` table the rest of
Lumis uses (with a local JSON file as the offline fallback):

  * pages        - bot-built shareable HTML pages, public at /p/<slug>
  * collections  - structured tables (fields + rows) with a mobile table view
  * artifacts    - versioned documents: every save is a new version, restore any
  * board        - task board / tickets with comments
  * notifications- per-bot alert feed the app shows as OS notifications
  * export       - one zip of everything the user owns
  * computer     - Steel cloud computer live view + takeover

bot.py only imports this module and calls `handle_get` / `handle_post` plus the
few `tool_*` helpers; all logic lives here so the shared files stay additive.
"""
from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

try:  # Postgres state is optional; the module must import on a bare box too
    from lumis_core import db as _db
except Exception:  # pragma: no cover - depends on the image
    _db = None

PHASE5_VERSION = "p5.1"
IST = timezone(timedelta(hours=5, minutes=30))
LOCK = threading.RLock()

STORE_PATH = os.getenv("P5_STORE_PATH", "/opt/data/phase5.json")
MAX_PAGE_BYTES = 240_000
MAX_ARTIFACT_BYTES = 120_000
MAX_ROWS = 2000
MAX_TICKETS = 500
MAX_NOTIFS = 200

BOARD_COLUMNS = ["todo", "doing", "review", "done"]


def now_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")


def _stamp() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def slugify(value: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return (slug[:48] or fallback)


# ---------------------------------------------------------------------------
# Storage: Postgres app_kv first, local JSON file when the database is away
# ---------------------------------------------------------------------------
_mem: Dict[str, Any] = {}
_mem_loaded = False


def _local_path() -> str:
    path = STORE_PATH
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    except Exception:
        path = "/tmp/phase5.json"
    return path


def _load_local() -> Dict[str, Any]:
    global _mem, _mem_loaded
    if _mem_loaded:
        return _mem
    try:
        with open(_local_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
            _mem = data if isinstance(data, dict) else {}
    except Exception:
        _mem = {}
    _mem_loaded = True
    return _mem


def _save_local() -> None:
    try:
        tmp = _local_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_mem, fh)
        os.replace(tmp, _local_path())
    except Exception:
        pass


def store_mode() -> str:
    return "postgres" if (_db is not None and _db.enabled()) else "local"


def kv_get(key: str, default: Any = None) -> Any:
    with LOCK:
        if _db is not None and _db.enabled():
            value = _db.kv_get("p5:" + key, None)
            if value is not None:
                return value
        return _load_local().get(key, default)


def kv_set(key: str, value: Any) -> None:
    with LOCK:
        _load_local()[key] = value
        _save_local()
        if _db is not None and _db.enabled():
            _db.kv_set("p5:" + key, value)


# ---------------------------------------------------------------------------
# Pages - bot-built shareable HTML
# ---------------------------------------------------------------------------
PAGE_SHELL = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title}</title>
<meta name="theme-color" content="#121214">
<meta property="og:title" content="{title}">
<style>
:root{{--bg:#121214;--card:#1d1d20;--line:#2c2c32;--text:#f4f4f6;--muted:#9e9ea8;--accent:#f59e0b}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Inter","Segoe UI",Roboto,sans-serif;font-size:16px;line-height:1.55;-webkit-font-smoothing:antialiased}}
.wrap{{max-width:760px;margin:0 auto;padding:22px 18px 64px}}
h1,h2,h3{{font-weight:700;letter-spacing:-.01em;margin:0 0 10px}}
h1{{font-size:26px}} h2{{font-size:20px;margin-top:26px}} h3{{font-size:17px;margin-top:20px}}
p,ul,ol{{margin:0 0 14px}} a{{color:var(--accent)}}
table{{width:100%;border-collapse:collapse;margin:0 0 16px;font-size:14px}}
th,td{{border-bottom:1px solid var(--line);padding:9px 8px;text-align:left;vertical-align:top}}
th{{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin:14px 0}}
code{{background:#26262b;border-radius:6px;padding:2px 5px;font-size:13px}}
pre{{background:#17171a;border:1px solid var(--line);border-radius:12px;padding:14px;overflow:auto;font-size:13px}}
blockquote{{margin:0 0 14px;padding:10px 14px;border-left:3px solid var(--accent);background:#1a1a1e;border-radius:0 10px 10px 0;color:var(--muted)}}
img{{max-width:100%;border-radius:12px}}
.foot{{margin-top:38px;padding-top:16px;border-top:1px solid var(--line);color:var(--muted);font-size:12px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}}
.pill{{display:inline-block;background:#3b2b10;color:#fcd34d;border-radius:999px;padding:3px 10px;font-size:12px;font-weight:600}}
</style></head>
<body><div class="wrap">
{body}
<div class="foot"><span>Built by Luffy</span><span>Updated {updated}</span></div>
</div></body></html>"""


def _pages() -> Dict[str, Any]:
    data = kv_get("pages", {})
    return data if isinstance(data, dict) else {}


def _save_pages(pages: Dict[str, Any]) -> None:
    kv_set("pages", pages)


def list_pages() -> List[Dict[str, Any]]:
    pages = _pages()
    items = []
    for slug, page in pages.items():
        if not isinstance(page, dict):
            continue
        items.append({
            "slug": slug,
            "title": page.get("title", slug),
            "published": bool(page.get("published", True)),
            "views": int(page.get("views", 0) or 0),
            "bytes": len(str(page.get("body", ""))),
            "created_at": page.get("created_at", ""),
            "updated_at": page.get("updated_at", ""),
            "author": page.get("author", "Luffy"),
        })
    items.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
    return items


def get_page(slug: str) -> Optional[Dict[str, Any]]:
    page = _pages().get(slugify(slug))
    return page if isinstance(page, dict) else None


def save_page(title: str, body: str, slug: str = "", author: str = "Luffy") -> Dict[str, Any]:
    title = (title or "Untitled page").strip()[:120]
    body = str(body or "")[:MAX_PAGE_BYTES]
    with LOCK:
        pages = _pages()
        slug = slugify(slug or title, "page")
        existing = pages.get(slug) if isinstance(pages.get(slug), dict) else {}
        record = {
            "slug": slug,
            "title": title,
            "body": body,
            "author": (author or "Luffy")[:40],
            "published": True,
            "views": int(existing.get("views", 0) or 0),
            "created_at": existing.get("created_at") or _stamp(),
            "updated_at": _stamp(),
            "revisions": (existing.get("revisions") or [])[-9:] + [{"ts": _stamp(), "bytes": len(body)}],
        }
        pages[slug] = record
        _save_pages(pages)
    return record


def delete_page(slug: str) -> bool:
    with LOCK:
        pages = _pages()
        if slugify(slug) not in pages:
            return False
        pages.pop(slugify(slug), None)
        _save_pages(pages)
    return True


def render_page(slug: str, count_view: bool = True) -> Optional[str]:
    slug = slugify(slug)
    with LOCK:
        pages = _pages()
        page = pages.get(slug)
        if not isinstance(page, dict) or not page.get("published", True):
            return None
        if count_view:
            page["views"] = int(page.get("views", 0) or 0) + 1
            pages[slug] = page
            _save_pages(pages)
    body = str(page.get("body", ""))
    title = html.escape(str(page.get("title", slug)))
    if "<html" in body.lower():
        return body
    return PAGE_SHELL.format(title=title, body=body, updated=html.escape(page.get("updated_at", "")))


# ---------------------------------------------------------------------------
# Collections - structured tables
# ---------------------------------------------------------------------------
def _collections() -> Dict[str, Any]:
    data = kv_get("collections", {})
    return data if isinstance(data, dict) else {}


def _save_collections(items: Dict[str, Any]) -> None:
    kv_set("collections", items)


def _parse_fields(fields: Any) -> List[Dict[str, str]]:
    parsed: List[Dict[str, str]] = []
    if isinstance(fields, str):
        for part in fields.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" in part:
                key, kind = part.split(":", 1)
            else:
                key, kind = part, "text"
            parsed.append({"key": slugify(key, "field").replace("-", "_")[:32], "label": key.strip()[:48], "type": kind.strip().lower()[:16] or "text"})
    elif isinstance(fields, list):
        for item in fields:
            if isinstance(item, dict):
                key = str(item.get("key") or item.get("label") or "field")
                parsed.append({
                    "key": slugify(key, "field").replace("-", "_")[:32],
                    "label": str(item.get("label") or key)[:48],
                    "type": str(item.get("type") or "text")[:16],
                })
            elif str(item).strip():
                parsed.append({"key": slugify(str(item)).replace("-", "_")[:32], "label": str(item).strip()[:48], "type": "text"})
    if not parsed:
        parsed = [{"key": "name", "label": "Name", "type": "text"}]
    return parsed[:14]


def list_collections() -> List[Dict[str, Any]]:
    items = []
    for cid, coll in _collections().items():
        if not isinstance(coll, dict):
            continue
        rows = kv_get("rows:" + cid, [])
        items.append({
            "id": cid,
            "name": coll.get("name", cid),
            "fields": coll.get("fields", []),
            "rows": len(rows) if isinstance(rows, list) else 0,
            "created_at": coll.get("created_at", ""),
            "updated_at": coll.get("updated_at", ""),
        })
    items.sort(key=lambda c: c.get("updated_at", ""), reverse=True)
    return items


def create_collection(name: str, fields: Any) -> Dict[str, Any]:
    with LOCK:
        items = _collections()
        cid = slugify(name, "table")
        base, n = cid, 2
        while cid in items:
            cid = f"{base}-{n}"
            n += 1
        record = {
            "id": cid,
            "name": (name or "Untitled table").strip()[:80],
            "fields": _parse_fields(fields),
            "created_at": _stamp(),
            "updated_at": _stamp(),
        }
        items[cid] = record
        _save_collections(items)
        kv_set("rows:" + cid, [])
    return record


def delete_collection(cid: str) -> bool:
    with LOCK:
        items = _collections()
        if cid not in items:
            return False
        items.pop(cid, None)
        _save_collections(items)
        kv_set("rows:" + cid, [])
    return True


def collection_rows(cid: str) -> List[Dict[str, Any]]:
    rows = kv_get("rows:" + cid, [])
    return rows if isinstance(rows, list) else []


def add_row(cid: str, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    coll = _collections().get(cid)
    if not isinstance(coll, dict):
        return None
    clean: Dict[str, str] = {}
    for field in coll.get("fields", []):
        key = field.get("key", "")
        if not key:
            continue
        clean[key] = str(values.get(key, ""))[:2000]
    with LOCK:
        rows = collection_rows(cid)
        if len(rows) >= MAX_ROWS:
            rows = rows[-MAX_ROWS:]
        row = {"id": uuid.uuid4().hex[:10], "values": clean, "created_at": _stamp(), "by": str(values.get("by") or "Luffy")[:40]}
        rows.append(row)
        kv_set("rows:" + cid, rows)
        items = _collections()
        if isinstance(items.get(cid), dict):
            items[cid]["updated_at"] = _stamp()
            _save_collections(items)
    return row


def delete_row(cid: str, row_id: str) -> bool:
    with LOCK:
        rows = collection_rows(cid)
        keep = [r for r in rows if str(r.get("id")) != str(row_id)]
        if len(keep) == len(rows):
            return False
        kv_set("rows:" + cid, keep)
    return True


# ---------------------------------------------------------------------------
# Artifacts - versioned documents
# ---------------------------------------------------------------------------
def _artifacts() -> Dict[str, Any]:
    data = kv_get("artifacts", {})
    return data if isinstance(data, dict) else {}


def _save_artifacts(items: Dict[str, Any]) -> None:
    kv_set("artifacts", items)


def _artifact_summary(aid: str, art: Dict[str, Any]) -> Dict[str, Any]:
    versions = art.get("versions") or []
    latest = versions[-1] if versions else {}
    return {
        "id": aid,
        "name": art.get("name", aid),
        "kind": art.get("kind", "doc"),
        "versions": len(versions),
        "latest_version": latest.get("v", 0),
        "latest_note": latest.get("note", ""),
        "bytes": len(str(latest.get("content", ""))),
        "created_at": art.get("created_at", ""),
        "updated_at": latest.get("created_at", art.get("updated_at", "")),
    }


def list_artifacts() -> List[Dict[str, Any]]:
    items = [_artifact_summary(aid, art) for aid, art in _artifacts().items() if isinstance(art, dict)]
    items.sort(key=lambda a: a.get("updated_at", ""), reverse=True)
    return items


def get_artifact(aid: str) -> Optional[Dict[str, Any]]:
    art = _artifacts().get(slugify(aid, "artifact"))
    if not isinstance(art, dict):
        return None
    out = dict(art)
    out["id"] = slugify(aid, "artifact")
    out["versions"] = [
        {k: v for k, v in version.items() if k != "content"} | {"bytes": len(str(version.get("content", "")))}
        for version in art.get("versions", [])
    ]
    return out


def save_artifact(name: str, content: str, note: str = "", kind: str = "doc", aid: str = "") -> Dict[str, Any]:
    content = str(content or "")[:MAX_ARTIFACT_BYTES]
    with LOCK:
        items = _artifacts()
        aid = slugify(aid or name, "artifact")
        art = items.get(aid) if isinstance(items.get(aid), dict) else None
        if art is None:
            art = {"id": aid, "name": (name or "Untitled").strip()[:90], "kind": kind or "doc", "created_at": _stamp(), "versions": []}
        version_no = len(art.get("versions") or []) + 1
        art.setdefault("versions", []).append({
            "v": version_no,
            "content": content,
            "note": str(note or "")[:200],
            "created_at": _stamp(),
        })
        art["versions"] = art["versions"][-30:]
        art["updated_at"] = _stamp()
        items[aid] = art
        _save_artifacts(items)
    return _artifact_summary(aid, art)


def artifact_version(aid: str, version_no: int) -> Optional[Dict[str, Any]]:
    art = _artifacts().get(slugify(aid, "artifact"))
    if not isinstance(art, dict):
        return None
    for version in art.get("versions", []):
        if int(version.get("v", 0)) == int(version_no):
            return version
    return None


def restore_artifact(aid: str, version_no: int) -> Optional[Dict[str, Any]]:
    version = artifact_version(aid, version_no)
    if not version:
        return None
    art = _artifacts().get(slugify(aid, "artifact")) or {}
    return save_artifact(art.get("name", aid), version.get("content", ""), f"restored from v{version_no}", art.get("kind", "doc"), aid)


def delete_artifact(aid: str) -> bool:
    with LOCK:
        items = _artifacts()
        if slugify(aid, "artifact") not in items:
            return False
        items.pop(slugify(aid, "artifact"), None)
        _save_artifacts(items)
    return True


# ---------------------------------------------------------------------------
# Board - task board / tickets
# ---------------------------------------------------------------------------
def _board() -> Dict[str, Any]:
    data = kv_get("board", {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("tickets", [])
    data.setdefault("columns", list(BOARD_COLUMNS))
    return data


def board_view() -> Dict[str, Any]:
    board = _board()
    tickets = [t for t in board.get("tickets", []) if isinstance(t, dict)]
    columns = []
    for column in board.get("columns", BOARD_COLUMNS):
        columns.append({
            "key": column,
            "tickets": [t for t in tickets if t.get("column") == column],
            "count": len([t for t in tickets if t.get("column") == column]),
        })
    return {"columns": columns, "count": len(tickets), "updated_at": board.get("updated_at", "")}


def create_ticket(title: str, detail: str = "", column: str = "todo", bot: str = "Luffy", priority: str = "normal") -> Dict[str, Any]:
    title = (title or "Untitled ticket").strip()[:140]
    column = column if column in BOARD_COLUMNS else "todo"
    with LOCK:
        board = _board()
        tickets = board.get("tickets", [])
        if len(tickets) >= MAX_TICKETS:
            tickets = tickets[-MAX_TICKETS:]
        ticket = {
            "id": "T" + uuid.uuid4().hex[:6].upper(),
            "title": title,
            "detail": str(detail or "")[:2000],
            "column": column,
            "bot": (bot or "Luffy")[:40],
            "priority": priority if priority in ("low", "normal", "high") else "normal",
            "comments": [],
            "created_at": _stamp(),
            "updated_at": _stamp(),
        }
        tickets.append(ticket)
        board["tickets"] = tickets
        board["updated_at"] = _stamp()
        kv_set("board", board)
    return ticket


def move_ticket(ticket_id: str, column: str, comment: str = "", bot: str = "Luffy") -> Optional[Dict[str, Any]]:
    if column not in BOARD_COLUMNS:
        return None
    with LOCK:
        board = _board()
        for ticket in board.get("tickets", []):
            if str(ticket.get("id")) != str(ticket_id):
                continue
            ticket["column"] = column
            ticket["updated_at"] = _stamp()
            if comment:
                ticket.setdefault("comments", []).append({"ts": _stamp(), "bot": bot, "text": str(comment)[:800]})
            board["updated_at"] = _stamp()
            kv_set("board", board)
            return ticket
    return None


def comment_ticket(ticket_id: str, comment: str, bot: str = "Luffy") -> Optional[Dict[str, Any]]:
    with LOCK:
        board = _board()
        for ticket in board.get("tickets", []):
            if str(ticket.get("id")) != str(ticket_id):
                continue
            ticket.setdefault("comments", []).append({"ts": _stamp(), "bot": bot, "text": str(comment)[:800]})
            ticket["updated_at"] = _stamp()
            board["updated_at"] = _stamp()
            kv_set("board", board)
            return ticket
    return None


def delete_ticket(ticket_id: str) -> bool:
    with LOCK:
        board = _board()
        tickets = board.get("tickets", [])
        keep = [t for t in tickets if str(t.get("id")) != str(ticket_id)]
        if len(keep) == len(tickets):
            return False
        board["tickets"] = keep
        board["updated_at"] = _stamp()
        kv_set("board", board)
    return True


# ---------------------------------------------------------------------------
# Per-bot notifications
# ---------------------------------------------------------------------------
def _notifs() -> Dict[str, Any]:
    data = kv_get("notifications", {})
    return data if isinstance(data, dict) else {}


def push_notification(bot: str, title: str, body: str = "", level: str = "info") -> Dict[str, Any]:
    bot = (bot or "Luffy").strip()[:40] or "Luffy"
    record = {
        "id": "N" + uuid.uuid4().hex[:8],
        "bot": bot,
        "title": (title or "Update").strip()[:140],
        "body": str(body or "")[:600],
        "level": level if level in ("info", "success", "warn", "error") else "info",
        "read": False,
        "ts": _stamp(),
    }
    with LOCK:
        feed = _notifs()
        items = feed.get(bot) if isinstance(feed.get(bot), list) else []
        items.append(record)
        feed[bot] = items[-MAX_NOTIFS:]
        kv_set("notifications", feed)
    return record


def notifications(bot: str = "") -> Dict[str, Any]:
    feed = _notifs()
    bots: List[Dict[str, Any]] = []
    for name, items in feed.items():
        if not isinstance(items, list):
            continue
        unread = len([n for n in items if not n.get("read")])
        bots.append({"bot": name, "unread": unread, "total": len(items), "items": list(reversed(items[-60:]))})
    bots.sort(key=lambda b: b["unread"], reverse=True)
    selected = [b for b in bots if b["bot"] == bot] if bot else bots
    return {"bots": selected, "unread_total": sum(b["unread"] for b in bots), "bots_total": len(bots)}


def mark_read(bot: str = "", notif_id: str = "") -> int:
    changed = 0
    with LOCK:
        feed = _notifs()
        for name, items in feed.items():
            if not isinstance(items, list):
                continue
            if bot and name != bot:
                continue
            for item in items:
                if notif_id and str(item.get("id")) != str(notif_id):
                    continue
                if not item.get("read"):
                    item["read"] = True
                    changed += 1
        kv_set("notifications", feed)
    return changed


# ---------------------------------------------------------------------------
# Full data export (zip)
# ---------------------------------------------------------------------------
EXPORT_PROVIDER = None
SECRET_READER = None


def set_export_provider(fn) -> None:
    """bot.py hands in a callable returning agents/messages/settings for export."""
    global EXPORT_PROVIDER
    EXPORT_PROVIDER = fn


def set_secret_reader(fn) -> None:
    """bot.py hands in the vault reader so Steel's key never lives in this file."""
    global SECRET_READER
    SECRET_READER = fn


def _extra_export() -> Dict[str, Any]:
    if EXPORT_PROVIDER is not None:
        try:
            data = EXPORT_PROVIDER()
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    out: Dict[str, Any] = {}
    if _db is not None and _db.enabled():
        try:
            out["agents"] = _db.list_agents() or []
            out["messages"] = _db.recent_messages(600) or []
        except Exception:
            pass
    return out


def build_export() -> bytes:
    buffer = io.BytesIO()
    exported_at = _stamp()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        pages = _pages()
        zf.writestr("pages.json", json.dumps(list_pages(), indent=2))
        for slug, page in pages.items():
            if isinstance(page, dict):
                zf.writestr(f"pages/{slug}.html", render_page(slug, count_view=False) or "")

        collections = _collections()
        zf.writestr("collections.json", json.dumps(
            [dict(c, rows=collection_rows(cid)) for cid, c in collections.items() if isinstance(c, dict)], indent=2))
        for cid, coll in collections.items():
            if not isinstance(coll, dict):
                continue
            fields = [f.get("key", "") for f in coll.get("fields", [])]
            lines = [",".join(fields)]
            for row in collection_rows(cid):
                values = row.get("values", {})
                lines.append(",".join(json.dumps(str(values.get(f, "")), ensure_ascii=False) for f in fields))
            zf.writestr(f"collections/{cid}.csv", "\n".join(lines))

        artifacts = _artifacts()
        zf.writestr("artifacts.json", json.dumps(
            [_artifact_summary(aid, a) for aid, a in artifacts.items() if isinstance(a, dict)], indent=2))
        for aid, art in artifacts.items():
            if not isinstance(art, dict):
                continue
            for version in art.get("versions", []):
                zf.writestr(f"artifacts/{aid}/v{version.get('v', 0)}.md", str(version.get("content", "")))

        zf.writestr("board.json", json.dumps(board_view(), indent=2))
        zf.writestr("notifications.json", json.dumps(_notifs(), indent=2))
        extra = _extra_export()
        for key, value in extra.items():
            zf.writestr(f"app/{slugify(str(key), 'data')}.json", json.dumps(value, indent=2, default=str))
        zf.writestr("README.txt", (
            "Luffy data export\n"
            f"Exported: {exported_at}\n"
            f"Phase: {PHASE5_VERSION} | store: {store_mode()}\n\n"
            "pages/        shareable HTML pages (one file each)\n"
            "collections/  tables as CSV plus collections.json with field types\n"
            "artifacts/    every saved version of every artifact\n"
            "board.json    task board tickets and comments\n"
            "notifications.json  per-bot alert feed\n"
            "app/          agents, chat history and settings\n"
        ))
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Cloud computer - Steel live view + takeover
# ---------------------------------------------------------------------------
STEEL_API_BASE = (os.getenv("STEEL_API_BASE") or "https://api.steel.dev").rstrip("/")
COMPUTER_SESSION_KEY = "computer"


def _run(coro: Any) -> Any:
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    box: Dict[str, Any] = {}

    def worker() -> None:
        try:
            box["value"] = asyncio.run(coro)
        except Exception as exc:  # pragma: no cover - threaded path
            box["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(90)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _steel_key() -> str:
    if SECRET_READER is not None:
        try:
            key = SECRET_READER("STEEL_API_KEY")
            if key:
                return str(key).strip()
        except Exception:
            pass
    return (os.getenv("STEEL_API_KEY") or "").strip()


def _steel(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 40) -> Dict[str, Any]:
    import urllib.error
    import urllib.request

    key = _steel_key()
    if not key:
        return {"ok": False, "error": "Steel API key missing. Add STEEL_API_KEY in the vault or Render env."}
    url = f"{STEEL_API_BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("steel-api-key", key)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return {"ok": True, "data": json.loads(raw) if raw.strip() else {}}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        return {"ok": False, "error": f"Steel {method} {path} -> {exc.code}: {detail}"}
    except Exception as exc:
        return {"ok": False, "error": f"Steel {method} {path} failed: {exc}"}


def computer_status() -> Dict[str, Any]:
    session = kv_get(COMPUTER_SESSION_KEY, {})
    if not isinstance(session, dict) or not session.get("id"):
        return {"ok": True, "live": False, "session": None}
    created = session.get("created_at_epoch", 0)
    age = int(time.time() - float(created or 0))
    return {
        "ok": True,
        "live": age < int(session.get("timeout_s", 900)),
        "age_seconds": age,
        "session": {
            "id": session.get("id"),
            "url": session.get("url", ""),
            "viewer_url": session.get("viewer_url", ""),
            # Steel's debugUrl is the embeddable live view: it renders in a frame
            # and accepts clicks and typing, which is what "take over" needs.
            "frame_url": session.get("debug_url") or session.get("viewer_url", ""),
            "navigate_ok": session.get("navigate_ok"),
            "navigate_error": session.get("navigate_error", ""),
            "started_at": session.get("started_at", ""),
            "timeout_s": session.get("timeout_s", 900),
        },
    }


def computer_start(url: str = "https://example.com", timeout_s: int = 900) -> Dict[str, Any]:
    url = (url or "").strip() or "https://example.com"
    if not re.match(r"^https?://", url):
        url = "https://" + url
    timeout_s = max(120, min(900, int(timeout_s or 900)))
    payload = {
        "timeout": timeout_s * 1000,
        # Headful: Steel only serves the embedded live view (debugUrl) for a
        # headful session, and the live view is what "take over" drives.
        "headless": False,
        "blockAds": True,
        "inactivityTimeout": timeout_s * 1000,
        # Portrait phone window: the live view frame is 9:14, so a portrait
        # browser fills it instead of sitting letterboxed in black bars.
        "dimensions": {"width": 390, "height": 844},
    }
    created = _steel("POST", "/v1/sessions", payload, timeout=60)
    if not created.get("ok"):
        return {"ok": False, "error": created.get("error", "Steel session create failed")}
    data = created.get("data") or {}
    session_id = data.get("id") or ""
    if not session_id:
        return {"ok": False, "error": "Steel returned no session id"}
    record = {
        "id": session_id,
        "url": url,
        "viewer_url": data.get("sessionViewerUrl") or data.get("session_viewer_url") or "",
        "debug_url": data.get("debugUrl") or data.get("debug_url") or "",
        "ws_url": data.get("websocketUrl") or data.get("websocket_url") or "",
        "started_at": now_ist(),
        "created_at_epoch": time.time(),
        "timeout_s": timeout_s,
    }
    # Steel ignores a URL on create, so the first navigation goes through the
    # Commands API (plain HTTP: no Playwright driver involved).
    nav = _steel("POST", f"/v1/sessions/{session_id}/commands", {"commands": [{"command": "navigate", "url": url}]}, timeout=60)
    record["navigate_ok"] = bool(nav.get("ok"))
    if not nav.get("ok"):
        record["navigate_error"] = str(nav.get("error", ""))[:200]
    else:
        results = (nav.get("data") or {}).get("results") or []
        if results and isinstance(results[0], dict) and results[0].get("error"):
            record["navigate_ok"] = False
            record["navigate_error"] = str(results[0].get("error"))[:200]
    kv_set(COMPUTER_SESSION_KEY, record)
    return {"ok": True, "session": record}


async def _shot_async(ws_url: str, goto_url: str = "") -> Dict[str, Any]:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(ws_url)
        try:
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = context.pages[0] if context.pages else await context.new_page()
            if goto_url:
                await page.goto(goto_url, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(1500)
            shot = await page.screenshot(type="jpeg", quality=62)
            return {
                "ok": True,
                "url": page.url,
                "title": await page.title(),
                "image": "data:image/jpeg;base64," + base64.b64encode(shot).decode("utf-8"),
            }
        finally:
            try:
                await browser.close()
            except Exception:
                pass


def computer_shot(goto_url: str = "") -> Dict[str, Any]:
    session = kv_get(COMPUTER_SESSION_KEY, {})
    if not isinstance(session, dict) or not session.get("ws_url"):
        return {"ok": False, "error": "No live cloud computer. Start one first."}
    try:
        frame = _run(_shot_async(session["ws_url"], goto_url))
        frame["viewer_url"] = session.get("viewer_url", "")
        return frame
    except Exception as exc:
        # CDP frame grabs can fail (Steel closes the driver socket). The session
        # itself is still alive, so hand the caller its viewer so the app can
        # stream the browser directly instead of a still frame.
        return {
            "ok": False,
            "error": f"Frame grab failed: {str(exc)[:160]}",
            "viewer_url": session.get("viewer_url", ""),
            "frame_url": session.get("debug_url") or session.get("viewer_url", ""),
            "session_url": session.get("url", ""),
        }


def computer_goto(url: str) -> Dict[str, Any]:
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    result = computer_shot(goto_url=url)
    session = kv_get(COMPUTER_SESSION_KEY, {})
    if isinstance(session, dict) and session.get("id") and result.get("ok"):
        session["url"] = url
        kv_set(COMPUTER_SESSION_KEY, session)
    return result


def computer_stop() -> Dict[str, Any]:
    session = kv_get(COMPUTER_SESSION_KEY, {})
    session_id = session.get("id") if isinstance(session, dict) else ""
    if not session_id:
        return {"ok": True, "stopped": False}
    released = _steel("POST", f"/v1/sessions/{session_id}/release", {}, timeout=30)
    kv_set(COMPUTER_SESSION_KEY, {})
    return {"ok": bool(released.get("ok")), "stopped": True, "error": released.get("error", "")}


# ---------------------------------------------------------------------------
# Chat tool helpers (bot.py delegates its new tool calls here)
# ---------------------------------------------------------------------------
def tool_page(title: str, body: str, slug: str = "") -> str:
    page = save_page(title, body, slug)
    base = (os.getenv("PUBLIC_BASE_URL") or "https://luffy-hermes.onrender.com").rstrip("/")
    return f"Page '{page['title']}' saved. Share: {base}/p/{page['slug']}"


def tool_ticket(title: str, detail: str = "", column: str = "todo", bot: str = "Luffy") -> str:
    ticket = create_ticket(title, detail, column, bot)
    return f"Ticket {ticket['id']} '{ticket['title']}' is in {ticket['column']}."


def tool_notify(bot: str, title: str, body: str = "") -> str:
    record = push_notification(bot, title, body)
    return f"Notified {record['bot']}: {record['title']}"


def tool_collection(name: str, fields: str = "", row: str = "") -> str:
    existing = next((c for c in list_collections() if c["name"].lower() == (name or "").lower()), None)
    coll = existing or create_collection(name, fields)
    if row:
        try:
            values = json.loads(row) if str(row).strip().startswith("{") else {"name": row}
        except Exception:
            values = {"name": row}
        add_row(coll["id"], values)
    return f"Table '{coll['name']}' ({coll['id']}) has {len(collection_rows(coll['id']))} rows."


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------
STUDIO_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lumis_ui", "studio.html")

SW_JS = """self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({type:'window'}).then(list => {
    for (const c of list) { if (c.url.indexOf('/app/studio') !== -1) return c.focus(); }
    return self.clients.openWindow('/app/studio');
  }));
});
"""


def _send(handler: Any, status: int, body: bytes, content_type: str = "application/json; charset=utf-8", extra: Optional[Dict[str, str]] = None) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Cache-Control", "no-store")
    for key, value in (extra or {}).items():
        handler.send_header(key, value)
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except Exception:
        pass


def _json(handler: Any, payload: Any, status: int = 200) -> None:
    _send(handler, status, json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))


def _authorized(handler: Any, qs: Dict[str, List[str]]) -> bool:
    checker = getattr(handler, "_check_key", None)
    if checker is None:
        return False
    try:
        return bool(checker(qs))
    except Exception:
        return False


def _read_body(handler: Any) -> Dict[str, Any]:
    try:
        length = int(handler.headers.get("Content-Length", "0") or "0")
        raw = handler.rfile.read(min(length, 2_000_000)).decode("utf-8", errors="replace")
        body = json.loads(raw or "{}")
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}


def _studio_html(key: str) -> str:
    try:
        with open(STUDIO_PATH, "r", encoding="utf-8") as fh:
            markup = fh.read()
    except Exception as exc:
        return f"<!DOCTYPE html><html><body style='background:#121214;color:#f4f4f6;font-family:sans-serif;padding:24px'><h1>Studio unavailable</h1><p>{html.escape(str(exc))}</p></body></html>"
    return markup.replace("__LUFFY_KEY__", json.dumps(key or ""))


def overview() -> Dict[str, Any]:
    pages = list_pages()
    collections = list_collections()
    artifacts = list_artifacts()
    board = board_view()
    alerts = notifications()
    computer = computer_status()
    return {
        "ok": True,
        "version": PHASE5_VERSION,
        "store": store_mode(),
        "pages": {"count": len(pages), "views": sum(p["views"] for p in pages)},
        "collections": {"count": len(collections), "rows": sum(c["rows"] for c in collections)},
        "artifacts": {"count": len(artifacts), "versions": sum(a["versions"] for a in artifacts)},
        "board": {"count": board["count"], "columns": [{"key": c["key"], "count": c["count"]} for c in board["columns"]]},
        "notifications": {"unread": alerts["unread_total"], "bots": alerts["bots_total"]},
        "computer": {"live": computer.get("live", False), "url": (computer.get("session") or {}).get("url", "")},
    }


def handle_get(handler: Any, parsed: Any, qs: Dict[str, List[str]]) -> bool:
    path = parsed.path.rstrip("/") or "/"

    if path == "/p5/sw.js":
        _send(handler, 200, SW_JS.encode("utf-8"), "application/javascript; charset=utf-8")
        return True

    if path.startswith("/p/"):
        slug = path[len("/p/"):].split("/")[0]
        markup = render_page(slug)
        if markup is None:
            _send(handler, 404, b"<h1 style='font-family:sans-serif'>Page not found</h1>", "text/html; charset=utf-8")
        else:
            _send(handler, 200, markup.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path in ("/app/studio", "/app/studio/index.html"):
        if not _authorized(handler, qs):
            _send(handler, 403, b"403 Forbidden", "text/plain; charset=utf-8")
            return True
        key = (qs.get("key") or [""])[0] or handler.headers.get("X-Luffy-Key", "")
        _send(handler, 200, _studio_html(key).encode("utf-8"), "text/html; charset=utf-8")
        return True

    if not path.startswith("/api/p5/"):
        return False

    if not _authorized(handler, qs):
        _json(handler, {"ok": False, "error": "403 Forbidden"}, 403)
        return True

    try:
        if path == "/api/p5/overview":
            _json(handler, overview())
            return True
        if path == "/api/p5/pages":
            _json(handler, {"ok": True, "pages": list_pages(), "base": ""})
            return True
        if path.startswith("/api/p5/pages/"):
            slug = path[len("/api/p5/pages/"):]
            page = get_page(slug)
            if not page:
                _json(handler, {"ok": False, "error": "Page not found"}, 404)
            else:
                _json(handler, {"ok": True, "page": page})
            return True
        if path == "/api/p5/collections":
            _json(handler, {"ok": True, "collections": list_collections()})
            return True
        if path.startswith("/api/p5/collections/"):
            cid = path[len("/api/p5/collections/"):]
            coll = next((c for c in list_collections() if c["id"] == cid), None)
            if not coll:
                _json(handler, {"ok": False, "error": "Table not found"}, 404)
            else:
                _json(handler, {"ok": True, "collection": coll, "rows": collection_rows(cid)})
            return True
        if path == "/api/p5/artifacts":
            _json(handler, {"ok": True, "artifacts": list_artifacts()})
            return True
        if path.startswith("/api/p5/artifacts/"):
            aid = path[len("/api/p5/artifacts/"):]
            art = get_artifact(aid)
            if not art:
                _json(handler, {"ok": False, "error": "Artifact not found"}, 404)
            else:
                version_no = (qs.get("version") or [""])[0]
                payload = {"ok": True, "artifact": art}
                if version_no.isdigit():
                    payload["version"] = artifact_version(aid, int(version_no))
                _json(handler, payload)
            return True
        if path == "/api/p5/board":
            _json(handler, {"ok": True, "board": board_view()})
            return True
        if path == "/api/p5/notifications":
            bot = (qs.get("bot") or [""])[0]
            _json(handler, dict(notifications(bot), ok=True))
            return True
        if path == "/api/p5/export.zip":
            blob = build_export()
            name = f"luffy-export-{datetime.now(IST).strftime('%Y%m%d-%H%M')}.zip"
            _send(handler, 200, blob, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
            return True
        if path == "/api/p5/computer":
            _json(handler, computer_status())
            return True
        if path == "/api/p5/computer/shot":
            _json(handler, computer_shot())
            return True
    except Exception as exc:  # pragma: no cover - defensive
        _json(handler, {"ok": False, "error": str(exc)[:300]}, 500)
        return True

    _json(handler, {"ok": False, "error": "Unknown studio endpoint"}, 404)
    return True


def handle_post(handler: Any, parsed: Any, qs: Dict[str, List[str]]) -> bool:
    path = parsed.path.rstrip("/") or "/"
    if not path.startswith("/api/p5/"):
        return False
    if not _authorized(handler, qs):
        _json(handler, {"ok": False, "error": "403 Forbidden"}, 403)
        return True
    body = _read_body(handler)
    try:
        if path == "/api/p5/pages":
            page = save_page(str(body.get("title", "")), str(body.get("body", "")), str(body.get("slug", "")))
            _json(handler, {"ok": True, "page": page, "url": "/p/" + page["slug"]})
            return True
        if path == "/api/p5/pages/delete":
            _json(handler, {"ok": delete_page(str(body.get("slug", "")))})
            return True
        if path == "/api/p5/collections":
            coll = create_collection(str(body.get("name", "")), body.get("fields") or "")
            _json(handler, {"ok": True, "collection": coll})
            return True
        if path == "/api/p5/collections/delete":
            _json(handler, {"ok": delete_collection(str(body.get("id", "")))})
            return True
        if path == "/api/p5/collections/row":
            row = add_row(str(body.get("id", "")), body.get("values") or {})
            _json(handler, {"ok": bool(row), "row": row}, 200 if row else 404)
            return True
        if path == "/api/p5/collections/row/delete":
            _json(handler, {"ok": delete_row(str(body.get("id", "")), str(body.get("row_id", "")))})
            return True
        if path == "/api/p5/artifacts":
            art = save_artifact(str(body.get("name", "")), str(body.get("content", "")), str(body.get("note", "")), str(body.get("kind", "doc")), str(body.get("id", "")))
            _json(handler, {"ok": True, "artifact": art})
            return True
        if path == "/api/p5/artifacts/restore":
            art = restore_artifact(str(body.get("id", "")), int(body.get("version", 0) or 0))
            _json(handler, {"ok": bool(art), "artifact": art}, 200 if art else 404)
            return True
        if path == "/api/p5/artifacts/delete":
            _json(handler, {"ok": delete_artifact(str(body.get("id", "")))})
            return True
        if path == "/api/p5/board/ticket":
            ticket = create_ticket(str(body.get("title", "")), str(body.get("detail", "")), str(body.get("column", "todo")), str(body.get("bot", "Luffy")), str(body.get("priority", "normal")))
            _json(handler, {"ok": True, "ticket": ticket})
            return True
        if path == "/api/p5/board/move":
            ticket = move_ticket(str(body.get("id", "")), str(body.get("column", "")), str(body.get("comment", "")), str(body.get("bot", "Luffy")))
            _json(handler, {"ok": bool(ticket), "ticket": ticket}, 200 if ticket else 404)
            return True
        if path == "/api/p5/board/comment":
            ticket = comment_ticket(str(body.get("id", "")), str(body.get("comment", "")), str(body.get("bot", "Luffy")))
            _json(handler, {"ok": bool(ticket), "ticket": ticket}, 200 if ticket else 404)
            return True
        if path == "/api/p5/board/delete":
            _json(handler, {"ok": delete_ticket(str(body.get("id", "")))})
            return True
        if path == "/api/p5/notify":
            record = push_notification(str(body.get("bot", "Luffy")), str(body.get("title", "")), str(body.get("body", "")), str(body.get("level", "info")))
            _json(handler, {"ok": True, "notification": record})
            return True
        if path == "/api/p5/notifications/read":
            changed = mark_read(str(body.get("bot", "")), str(body.get("id", "")))
            _json(handler, {"ok": True, "changed": changed})
            return True
        if path == "/api/p5/computer/start":
            _json(handler, computer_start(str(body.get("url", "")), int(body.get("timeout_s", 900) or 900)))
            return True
        if path == "/api/p5/computer/goto":
            _json(handler, computer_goto(str(body.get("url", ""))))
            return True
        if path == "/api/p5/computer/stop":
            _json(handler, computer_stop())
            return True
    except Exception as exc:  # pragma: no cover - defensive
        _json(handler, {"ok": False, "error": str(exc)[:300]}, 500)
        return True

    _json(handler, {"ok": False, "error": "Unknown studio endpoint"}, 404)
    return True
