"""Durable Postgres state for Luffy (Neon free tier).

Render's free plan has no persistent disk: everything written inside the
container is gone after a restart or a redeploy. Chat history, custom agents and
app settings therefore live in an external Postgres database reached through
the DATABASE_URL environment variable.

Every helper here is best-effort on purpose. When DATABASE_URL is missing, when
psycopg is not installed, or when the database cannot be reached, the helpers
return None/False quickly and the caller keeps using the old GitHub-brain /
SQLite storage. Nothing raises, and nothing holds a request thread longer than
CONNECT_TIMEOUT plus STATEMENT_TIMEOUT_MS.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

log = logging.getLogger("luffy.db")

DEFAULT_AGENT_ID = "luffy"
CONNECT_TIMEOUT = 8
STATEMENT_TIMEOUT_MS = 8000
RETRY_COOLDOWN = 30.0
IST = timezone(timedelta(hours=5, minutes=30))

try:  # psycopg 3 is optional so local runs without it keep working
    import psycopg
    from psycopg.rows import dict_row
except Exception as _import_error:  # pragma: no cover - depends on the image
    psycopg = None
    dict_row = None
    _IMPORT_ERROR = str(_import_error)
else:
    _IMPORT_ERROR = ""

_lock = threading.RLock()
_broken_until = 0.0
_last_error = ""

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS agents (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        persona TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        mascot TEXT NOT NULL DEFAULT '',
        color TEXT NOT NULL DEFAULT '',
        is_default BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id SERIAL PRIMARY KEY,
        agent_id TEXT REFERENCES agents(id) ON DELETE CASCADE,
        role TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '',
        meta JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS messages_agent_created_idx ON messages (agent_id, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS app_kv (
        key TEXT PRIMARY KEY,
        value JSONB,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
)


# ---------------------------------------------------------------------------
# Connection plumbing
# ---------------------------------------------------------------------------
def _dsn() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if not raw:
        return ""
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if "sslmode=" not in raw and "localhost" not in raw and "127.0.0.1" not in raw:
        raw += ("&" if "?" in raw else "?") + "sslmode=require"
    return raw


def configured() -> bool:
    """DATABASE_URL present and the driver importable."""
    return bool(psycopg is not None and _dsn())


def enabled() -> bool:
    """True while callers should read/write Postgres instead of local storage."""
    if not configured():
        return False
    with _lock:
        return time.time() >= _broken_until


def status() -> str:
    return "postgres" if enabled() else "local"


def last_error() -> str:
    return _last_error


_HOSTADDR: Dict[str, str] = {}


def _ipv4_hostaddr() -> str:
    """Resolve the database host to an IPv4 address.

    Render's free instances have no IPv6 egress while Neon's hostname answers
    with AAAA records first, so libpq reports "Network is unreachable". Pinning
    hostaddr to the IPv4 address keeps TLS/SNI on the real hostname while the
    socket goes over IPv4.
    """
    import socket
    from urllib.parse import urlparse

    host = urlparse(_dsn()).hostname or ""
    if not host:
        return ""
    if host in _HOSTADDR:
        return _HOSTADDR[host]
    addr = ""
    try:
        infos = socket.getaddrinfo(host, 5432, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            addr = infos[0][4][0]
    except Exception:
        addr = ""
    _HOSTADDR[host] = addr
    return addr


def _connect_kwargs() -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "connect_timeout": CONNECT_TIMEOUT,
        "row_factory": dict_row,
    }
    addr = _ipv4_hostaddr()
    if addr:
        kwargs["hostaddr"] = addr
    return kwargs


def _server_options() -> str:
    """statement_timeout for every session, keeping any options already in the URL."""
    from urllib.parse import parse_qs, urlparse

    existing = (parse_qs(urlparse(_dsn()).query).get("options") or [""])[0].strip()
    timeout = "-c statement_timeout=%d" % STATEMENT_TIMEOUT_MS
    return (existing + " " + timeout).strip() if existing else timeout


@contextmanager
def _connection():
    conn = psycopg.connect(_dsn(), **_connect_kwargs())
    try:
        try:
            # Neon's pooler rejects statement_timeout as a startup option, so set
            # it per session instead (a plain statement the pooler accepts).
            conn.execute("SET statement_timeout = %d" % STATEMENT_TIMEOUT_MS)
        except Exception:
            pass
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _guard(label: str, default: Any, fn, *args, **kwargs) -> Any:
    """Run a database call, degrading to `default` instead of raising."""
    global _broken_until, _last_error
    if not configured():
        return default
    with _lock:
        if time.time() < _broken_until:
            return default
    try:
        result = fn(*args, **kwargs)
        with _lock:
            _broken_until = 0.0
            _last_error = ""
        return result
    except Exception as exc:  # pragma: no cover - network/driver dependent
        with _lock:
            _broken_until = time.time() + RETRY_COOLDOWN
            _last_error = str(exc)[:200]
        log.warning("Postgres %s failed, local fallback for %ss: %s", label, int(RETRY_COOLDOWN), _last_error)
        return default


def _ist_str(value: Any) -> str:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M IST")
    return str(value or "")[:32]


def _agent_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id") or "",
        "name": row.get("name") or "",
        "persona": row.get("persona") or "",
        "model": row.get("model") or "",
        "mascot_id": row.get("mascot") or "",
        "color": row.get("color") or "",
        "created_at": _ist_str(row.get("created_at")),
        "is_default": bool(row.get("is_default")),
    }


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
def _probe() -> bool:
    with _connection() as conn:
        conn.execute("SELECT 1").fetchone()
    return True


def probe() -> bool:
    """Live connectivity check (cached by the failure cooldown)."""
    return bool(_guard("probe", False, _probe))


def init() -> bool:
    """Create the tables and seed the default Luffy agent on first boot."""
    if not configured():
        log.info("DATABASE_URL not set - keeping local / GitHub-brain storage")
        return False

    def _do() -> bool:
        with _connection() as conn:
            for statement in SCHEMA_STATEMENTS:
                conn.execute(statement)
            row = conn.execute("SELECT count(*) AS n FROM agents").fetchone()
            if not row or int(row["n"]) == 0:
                conn.execute(
                    "INSERT INTO agents(id,name,persona,model,mascot,color,is_default) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                    (DEFAULT_AGENT_ID, "Luffy", "", "", "mascot-01", "#4F7BFF", True),
                )
        return True

    ok = bool(_guard("init", False, _do))
    log.info("Postgres durable state: %s%s", "ready" if ok else "unavailable", "" if ok else " (" + _last_error + ")")
    return ok


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------
def list_agents() -> Optional[List[Dict[str, Any]]]:
    def _do() -> List[Dict[str, Any]]:
        with _connection() as conn:
            rows = conn.execute(
                "SELECT id,name,persona,model,mascot,color,is_default,created_at FROM agents "
                "ORDER BY is_default DESC, created_at ASC, id ASC"
            ).fetchall()
        return [_agent_row(row) for row in rows]

    return _guard("list_agents", None, _do)


def save_agents(agents: List[Dict[str, Any]]) -> bool:
    """Upsert the whole registry and drop rows that are no longer present."""
    def _do() -> bool:
        keep = [str(a.get("id") or "") for a in agents if a.get("id")]
        with _connection() as conn:
            for agent in agents:
                agent_id = str(agent.get("id") or "").strip()
                if not agent_id:
                    continue
                conn.execute(
                    """
                    INSERT INTO agents(id,name,persona,model,mascot,color,is_default)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (id) DO UPDATE SET
                        name=excluded.name,
                        persona=excluded.persona,
                        model=excluded.model,
                        mascot=excluded.mascot,
                        color=excluded.color,
                        is_default=excluded.is_default
                    """,
                    (
                        agent_id,
                        str(agent.get("name") or "")[:60],
                        str(agent.get("persona") or "")[:800],
                        str(agent.get("model") or "")[:120],
                        str(agent.get("mascot_id") or agent.get("mascot") or "")[:32],
                        str(agent.get("color") or "")[:16],
                        bool(agent.get("is_default")),
                    ),
                )
            if keep:
                conn.execute("DELETE FROM agents WHERE id <> ALL(%s)", (keep,))
            else:
                conn.execute("DELETE FROM agents WHERE id <> %s", (DEFAULT_AGENT_ID,))
        return True

    return bool(_guard("save_agents", False, _do))


def delete_agent(agent_id: str) -> bool:
    def _do() -> bool:
        with _connection() as conn:
            conn.execute("DELETE FROM agents WHERE id=%s AND id <> %s", (agent_id, DEFAULT_AGENT_ID))
        return True

    return bool(_guard("delete_agent", False, _do))


# ---------------------------------------------------------------------------
# Chat history
# ---------------------------------------------------------------------------
def add_message(agent_id: str, role: str, content: str, meta: Optional[Dict[str, Any]] = None) -> bool:
    agent_id = str(agent_id or DEFAULT_AGENT_ID)[:32]
    role = str(role or "")[:20]
    content = str(content or "")
    if not content.strip():
        return False

    def _do() -> bool:
        with _connection() as conn:
            conn.execute(
                "INSERT INTO agents(id,name) VALUES(%s,%s) ON CONFLICT (id) DO NOTHING",
                (agent_id, agent_id),
            )
            conn.execute(
                "INSERT INTO messages(agent_id,role,content,meta) VALUES(%s,%s,%s,%s)",
                (agent_id, role, content[:8000], json.dumps(meta or {})),
            )
        return True

    return bool(_guard("add_message", False, _do))


def delete_messages(agent_id: str) -> int:
    """Wipe one agent's chat history, so /clear is not undone by the next turn."""
    agent_id = str(agent_id or DEFAULT_AGENT_ID)[:32]

    def _do() -> int:
        with _connection() as conn:
            cur = conn.execute("DELETE FROM messages WHERE agent_id=%s", (agent_id,))
            return int(cur.rowcount or 0)

    return _guard("delete_messages", 0, _do)


def prune_messages(agent_id: str, keep: int = 2000) -> int:
    """Keep the newest `keep` rows per agent so the table cannot grow forever."""
    agent_id = str(agent_id or DEFAULT_AGENT_ID)[:32]

    def _do() -> int:
        with _connection() as conn:
            cur = conn.execute(
                "DELETE FROM messages WHERE agent_id=%s AND id NOT IN ("
                "SELECT id FROM messages WHERE agent_id=%s ORDER BY created_at DESC, id DESC LIMIT %s)",
                (agent_id, agent_id, int(keep)),
            )
            return int(cur.rowcount or 0)

    return _guard("prune_messages", 0, _do)


def activity() -> Optional[Dict[str, Dict[str, Any]]]:
    """Per-agent message count plus the newest message, straight from the table."""
    def _do() -> Dict[str, Dict[str, Any]]:
        with _connection() as conn:
            counts = conn.execute(
                "SELECT agent_id, count(*) AS n FROM messages GROUP BY agent_id"
            ).fetchall()
            latest = conn.execute(
                "SELECT DISTINCT ON (agent_id) agent_id, role, content, created_at FROM messages "
                "ORDER BY agent_id, created_at DESC, id DESC"
            ).fetchall()
        stats: Dict[str, Dict[str, Any]] = {}
        for row in counts:
            stats[str(row["agent_id"])] = {"count": int(row["n"]), "last_text": "", "last_ts": "", "last_role": ""}
        for row in latest:
            item = stats.setdefault(
                str(row["agent_id"]), {"count": 0, "last_text": "", "last_ts": "", "last_role": ""}
            )
            item["last_text"] = str(row["content"] or "").strip()[:140]
            item["last_ts"] = _ist_str(row["created_at"])
            item["last_role"] = str(row["role"] or "")
        return stats

    return _guard("activity", None, _do)


def messages_for_agent(agent_id: str, limit: int = 60) -> Optional[List[Dict[str, str]]]:
    """Oldest-first turns for one agent, so the model can be given real history."""
    agent_id = str(agent_id or DEFAULT_AGENT_ID)[:32]

    def _do() -> List[Dict[str, str]]:
        with _connection() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE agent_id=%s AND role IN ('user','assistant') "
                "ORDER BY created_at DESC, id DESC LIMIT %s",
                (agent_id, int(limit)),
            ).fetchall()
        return [{"role": str(r["role"]), "content": str(r["content"] or "")} for r in reversed(rows)]

    return _guard("messages_for_agent", None, _do)


def recent_messages(limit: int = 600) -> Optional[List[Dict[str, Any]]]:
    """Newest chat messages across all agents, oldest first, for the Library view."""
    def _do() -> List[Dict[str, Any]]:
        with _connection() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages "
                "WHERE role IN ('user','assistant') ORDER BY created_at DESC, id DESC LIMIT %s",
                (int(limit),),
            ).fetchall()
        return [
            {"role": row["role"], "content": row["content"], "ts": _ist_str(row["created_at"])}
            for row in reversed(rows)
        ]

    return _guard("recent_messages", None, _do)


# ---------------------------------------------------------------------------
# Key/value app state
# ---------------------------------------------------------------------------
def kv_get(key: str, default: Any = None) -> Any:
    def _do() -> Any:
        with _connection() as conn:
            row = conn.execute("SELECT value FROM app_kv WHERE key=%s", (key,)).fetchone()
        if not row:
            return default
        value = row.get("value")
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return value
        return value

    return _guard("kv_get", default, _do)


def kv_set(key: str, value: Any) -> bool:
    def _do() -> bool:
        with _connection() as conn:
            conn.execute(
                "INSERT INTO app_kv(key,value,updated_at) VALUES(%s,%s,NOW()) "
                "ON CONFLICT (key) DO UPDATE SET value=excluded.value, updated_at=NOW()",
                (key, json.dumps(value)),
            )
        return True

    return bool(_guard("kv_set", False, _do))


def incr_counter(key: str, by: int = 1) -> Optional[int]:
    """Atomic integer counter in app_kv, so concurrent turns cannot lose increments."""
    def _do() -> int:
        with _connection() as conn:
            row = conn.execute(
                "INSERT INTO app_kv(key,value,updated_at) VALUES(%s, to_jsonb(%s::int), NOW()) "
                "ON CONFLICT (key) DO UPDATE SET "
                "value = to_jsonb(((app_kv.value #>> '{}')::int + %s)), updated_at = NOW() "
                "RETURNING (value #>> '{}')::int AS n",
                (key, int(by), int(by)),
            ).fetchone()
        return int(row["n"]) if row else int(by)

    return _guard("incr_counter", None, _do)


def kv_items(prefix: str = "") -> Optional[Dict[str, Any]]:
    """All key/value pairs under a prefix (prefix stripped), for settings screens."""
    def _do() -> Dict[str, Any]:
        with _connection() as conn:
            rows = conn.execute("SELECT key, value FROM app_kv WHERE key LIKE %s", (prefix + "%",)).fetchall()
        out: Dict[str, Any] = {}
        for row in rows:
            key = str(row.get("key") or "")
            value = row.get("value")
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except Exception:
                    pass
            out[key[len(prefix):] if prefix and key.startswith(prefix) else key] = value
        return out

    return _guard("kv_items", None, _do)


def agent_messages(agent_id: str, limit: int = 60) -> Optional[List[Dict[str, Any]]]:
    """Newest messages for one agent, oldest first, for the chat screen."""
    def _do() -> List[Dict[str, Any]]:
        with _connection() as conn:
            rows = conn.execute(
                "SELECT role, content, meta, created_at FROM messages WHERE agent_id=%s "
                "ORDER BY created_at DESC, id DESC LIMIT %s",
                (str(agent_id or DEFAULT_AGENT_ID)[:32], int(limit)),
            ).fetchall()
        out = []
        for row in reversed(rows):
            meta = row["meta"] if "meta" in row.keys() else None
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta or "{}")
                except Exception:
                    meta = {}
            out.append(
                {
                    "role": row["role"],
                    "content": row["content"],
                    "ts": _ist_str(row["created_at"]),
                    "meta": meta or {},
                }
            )
        return out

    return _guard("agent_messages", None, _do)
