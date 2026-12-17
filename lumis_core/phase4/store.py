"""Durable storage for Phase 4 state.

Every Phase 4 collection (memory, routines, run history, connector permissions,
MCP servers, skills) is a single JSON document behind a key. Postgres through
lumis_core.db is the primary store because Render's free plan has no disk; when
the database is missing or down, the same document is kept in a local JSON file
so the container keeps working until the next restart.

Writes go through one process-wide lock plus a read-modify-write helper, so a
routine tick and a dashboard click cannot clobber each other's edits.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

try:  # the durable store is optional so a bare box still runs
    from .. import db as _db
except Exception:  # pragma: no cover - depends on the import layout
    _db = None

log = logging.getLogger("luffy.p4.store")

IST = timezone(timedelta(hours=5, minutes=30))
STATE_DIR = os.getenv("LUFFY_P4_DIR", "/tmp/luffy_phase4")

_lock = threading.RLock()
_cache: Dict[str, Any] = {}


def now_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")


def today_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def iso_now() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def _local_path(key: str) -> str:
    safe = re.sub(r"[^a-z0-9_.-]", "_", key.lower())[:120]
    return os.path.join(STATE_DIR, safe + ".json")


def _local_read(key: str, default: Any) -> Any:
    if key in _cache:
        return _cache[key]
    try:
        with open(_local_path(key), "r", encoding="utf-8") as fh:
            value = json.load(fh)
        _cache[key] = value
        return value
    except Exception:
        return default


def _local_write(key: str, value: Any) -> None:
    _cache[key] = value
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = _local_path(key) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False)
        os.replace(tmp, _local_path(key))
    except Exception as exc:
        log.warning("phase4 local write %s failed: %s", key, str(exc)[:160])


def db_ready() -> bool:
    return bool(_db is not None and _db.enabled())


def get(key: str, default: Any = None) -> Any:
    """Read one document: Postgres first, local JSON file as the fallback."""
    if db_ready():
        marker = {"__missing__": True}
        try:
            value = _db.kv_get(key, marker)
            if isinstance(value, dict) and value.get("__missing__") is True:
                value = None
            if value is not None:
                _cache[key] = value
                return value
        except Exception as exc:
            log.warning("phase4 kv_get %s failed: %s", key, str(exc)[:160])
    return _local_read(key, default)


def put(key: str, value: Any) -> bool:
    """Write one document to both stores; either one landing is enough."""
    ok = False
    if db_ready():
        try:
            ok = bool(_db.kv_set(key, value))
        except Exception as exc:
            log.warning("phase4 kv_set %s failed: %s", key, str(exc)[:160])
    _local_write(key, value)
    return ok


def update(key: str, default: Any, mutate: Callable[[Any], Any]) -> Any:
    """Atomic read-modify-write of one document under the module lock."""
    with _lock:
        current = get(key, default)
        if not isinstance(current, type(default)) and default is not None:
            current = default
        result = mutate(current)
        put(key, result)
        return result


def stats() -> Dict[str, Any]:
    return {
        "store": "postgres" if db_ready() else "local",
        "local_dir": STATE_DIR,
        "cached_keys": len(_cache),
    }
