"""Durable document store for the Phase 3 surfaces (approvals, vault, API keys).

Render's free plan has no disk, so anything written to SQLite inside the
container disappears on the next deploy. The store below writes to Postgres
(Neon, ``DATABASE_URL``) whenever that is reachable and falls back to a local
SQLite file so a laptop run still works.

The API is deliberately small: whole JSON documents keyed by a string. Every
surface in Phase 3 is a handful of small documents, so one upsert per write is
simpler and safer than a wide relational schema, and a partial write can never
leave a half-saved secret behind.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, Iterable, List, Optional

try:  # Postgres is optional; SQLite keeps local runs working.
    from . import db as _db
except Exception:  # pragma: no cover - import guard
    _db = None  # type: ignore[assignment]

_lock = threading.RLock()

SQLITE_PATH = os.getenv("LUMIS_STATE_DB", "/opt/data/lumis.db")


def _sqlite_conn() -> sqlite3.Connection:
    directory = os.path.dirname(SQLITE_PATH) or "."
    try:
        os.makedirs(directory, exist_ok=True)
    except Exception:
        pass
    conn = sqlite3.connect(SQLITE_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


class DocStore:
    """Key/value JSON documents: Postgres first, SQLite fallback."""

    def __init__(self, table: str = "lumis_phase3_kv"):
        self.table = table
        self._sqlite_ready = False
        self._pg_ready = False
        self.last_backend = "none"

    # -- schema ----------------------------------------------------------
    def _ensure(self) -> None:
        with _lock:
            if _db is not None and _db.configured() and not self._pg_ready:
                try:
                    with _db._connection() as conn:
                        conn.execute(
                            f"CREATE TABLE IF NOT EXISTS {self.table} ("
                            "key TEXT PRIMARY KEY, "
                            "value JSONB NOT NULL, "
                            "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
                        )
                    self._pg_ready = True
                except Exception:
                    self._pg_ready = False
            if not self._sqlite_ready:
                try:
                    with _sqlite_conn() as conn:
                        conn.execute(
                            f"CREATE TABLE IF NOT EXISTS {self.table} ("
                            "key TEXT PRIMARY KEY, "
                            "value TEXT NOT NULL, "
                            "updated_at TEXT NOT NULL)"
                        )
                        conn.commit()
                    self._sqlite_ready = True
                except Exception:
                    self._sqlite_ready = False

    # -- primitives ------------------------------------------------------
    def _pg_get(self, key: str) -> Optional[Dict[str, Any]]:
        with _db._connection() as conn:
            row = conn.execute(
                f"SELECT value FROM {self.table} WHERE key = %s", (key,)
            ).fetchone()
        if not row:
            return None
        value = row.get("value")
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return None
        return value

    def _sqlite_get(self, key: str) -> Optional[Dict[str, Any]]:
        with _sqlite_conn() as conn:
            row = conn.execute(
                f"SELECT value FROM {self.table} WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["value"])
        except Exception:
            return None

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        self._ensure()
        if self._pg_ready and _db is not None and _db.enabled():
            try:
                doc = self._pg_get(key)
                if doc is not None:
                    self.last_backend = "postgres"
                    return doc
            except Exception:
                self._pg_ready = False
        if not self._sqlite_ready:
            return None
        try:
            doc = self._sqlite_get(key)
            if doc is not None:
                self.last_backend = "sqlite"
            return doc
        except Exception:
            return None

    def _pg_put(self, key: str, doc: Dict[str, Any]) -> None:
        with _db._connection() as conn:
            conn.execute(
                f"INSERT INTO {self.table}(key, value, updated_at) VALUES(%s, %s, NOW()) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()",
                (key, json.dumps(doc, ensure_ascii=False)),
            )

    def _sqlite_put(self, key: str, doc: Dict[str, Any]) -> None:
        with _sqlite_conn() as conn:
            conn.execute(
                f"INSERT INTO {self.table}(key, value, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(doc, ensure_ascii=False), time.strftime("%Y-%m-%d %H:%M:%S")),
            )
            conn.commit()

    def put(self, key: str, doc: Dict[str, Any]) -> bool:
        self._ensure()
        ok = False
        if self._pg_ready and _db is not None and _db.enabled():
            try:
                self._pg_put(key, doc)
                self.last_backend = "postgres"
                ok = True
            except Exception:
                self._pg_ready = False
        if not ok and self._sqlite_ready:
            try:
                self._sqlite_put(key, doc)
                self.last_backend = "sqlite"
                ok = True
            except Exception:
                ok = False
        return ok

    def delete(self, key: str) -> bool:
        self._ensure()
        done = False
        if self._pg_ready and _db is not None and _db.enabled():
            try:
                with _db._connection() as conn:
                    conn.execute(f"DELETE FROM {self.table} WHERE key = %s", (key,))
                done = True
            except Exception:
                self._pg_ready = False
        if self._sqlite_ready:
            try:
                with _sqlite_conn() as conn:
                    conn.execute(f"DELETE FROM {self.table} WHERE key = ?", (key,))
                    conn.commit()
                done = True
            except Exception:
                pass
        return done

    def keys(self, prefix: str = "") -> List[str]:
        self._ensure()
        found: List[str] = []
        if self._pg_ready and _db is not None and _db.enabled():
            try:
                with _db._connection() as conn:
                    rows = conn.execute(
                        f"SELECT key FROM {self.table} WHERE key LIKE %s ORDER BY key",
                        (prefix + "%",),
                    ).fetchall()
                found = [r["key"] for r in rows]
            except Exception:
                self._pg_ready = False
        if not found and self._sqlite_ready:
            try:
                with _sqlite_conn() as conn:
                    rows = conn.execute(
                        f"SELECT key FROM {self.table} WHERE key LIKE ? ORDER BY key",
                        (prefix + "%",),
                    ).fetchall()
                found = [r["key"] for r in rows]
            except Exception:
                found = []
        return found

    def all(self, prefix: str = "") -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for key in self.keys(prefix):
            doc = self.get(key)
            if doc is not None:
                out[key] = doc
        return out

    def backend(self) -> str:
        self._ensure()
        if self._pg_ready and _db is not None and _db.enabled():
            return "postgres"
        return "sqlite" if self._sqlite_ready else "none"


def new_id(prefix: str = "") -> str:
    import secrets as _secrets

    raw = _secrets.token_hex(8)
    return f"{prefix}{raw}" if prefix else raw


def now_iso() -> str:
    from datetime import datetime, timedelta, timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist).strftime("%Y-%m-%d %H:%M IST")


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        if isinstance(value, (int, float)):
            return float(value)
        cleaned = "".join(ch for ch in str(value) if ch.isdigit() or ch in ".-")
        return float(cleaned) if cleaned else default
    except Exception:
        return default


def iter_docs(store: DocStore, prefix: str) -> Iterable[Dict[str, Any]]:
    for doc in store.all(prefix).values():
        if isinstance(doc, dict):
            yield doc
