"""Small persistent state layer for Lumis AI.

The store intentionally keeps credentials out of logs and frontend payloads. It is
SQLite-backed today so a single-user Render deployment can start without another
service; the repository boundary makes a later Postgres adapter straightforward.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_DB = os.getenv("LUMIS_STATE_DB", "/opt/data/lumis.db")


class LumisStateStore:
    def __init__(self, path: str = DEFAULT_DB) -> None:
        self.path = path
        self._lock = threading.RLock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    active_agent_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT '',
                    color TEXT NOT NULL DEFAULT '#57a6ff',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    model_id TEXT NOT NULL DEFAULT '',
                    workspace_id TEXT NOT NULL DEFAULT 'personal',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS providers (
                    id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    base_url TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    priority INTEGER NOT NULL DEFAULT 100,
                    capabilities_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO workspaces(id,name,description) VALUES(?,?,?)",
                ("personal", "Personal", "Default Lumis workspace"),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except (TypeError, json.JSONDecodeError):
            return default

    def set_setting(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO settings(key,value_json,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=CURRENT_TIMESTAMP",
                (key, encoded),
            )

    def list_workspaces(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM workspaces ORDER BY name").fetchall()
        return [dict(row) for row in rows]

    def upsert_workspace(self, workspace_id: str, name: str, description: str = "") -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO workspaces(id,name,description,updated_at) VALUES(?,?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name,description=excluded.description,updated_at=CURRENT_TIMESTAMP",
                (workspace_id, name, description),
            )

    def list_agents(self, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT * FROM agents"
        params: tuple[Any, ...] = ()
        if workspace_id:
            query += " WHERE workspace_id=?"
            params = (workspace_id,)
        query += " ORDER BY pinned DESC, name COLLATE NOCASE"
        with self._lock, self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def upsert_agent(self, agent: Dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO agents(id,name,role,color,pinned,model_id,workspace_id,updated_at)
                VALUES(?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,role=excluded.role,color=excluded.color,
                pinned=excluded.pinned,model_id=excluded.model_id,workspace_id=excluded.workspace_id,
                updated_at=CURRENT_TIMESTAMP""",
                (
                    str(agent["id"]), str(agent.get("name", "Agent")), str(agent.get("role", "")),
                    str(agent.get("color", "#57a6ff")), int(bool(agent.get("pinned", False))),
                    str(agent.get("model_id", "")), str(agent.get("workspace_id", "personal")),
                ),
            )

    def list_providers(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM providers WHERE enabled=1 ORDER BY priority, id").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["capabilities"] = json.loads(item.pop("capabilities_json"))
            except (TypeError, json.JSONDecodeError):
                item["capabilities"] = {}
            result.append(item)
        return result

    def upsert_provider(self, provider: Dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO providers(id,provider,model,base_url,enabled,priority,capabilities_json,updated_at)
                VALUES(?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET provider=excluded.provider,model=excluded.model,
                base_url=excluded.base_url,enabled=excluded.enabled,priority=excluded.priority,
                capabilities_json=excluded.capabilities_json,updated_at=CURRENT_TIMESTAMP""",
                (
                    str(provider["id"]), str(provider.get("provider", "custom")), str(provider.get("model", "")),
                    str(provider.get("base_url", "")), int(bool(provider.get("enabled", True))),
                    int(provider.get("priority", 100)), json.dumps(provider.get("capabilities", {})),
                ),
            )
