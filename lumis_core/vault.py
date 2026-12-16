import os
import json
import base64
import hashlib
import sqlite3
from typing import Optional, Dict, Any
from cryptography.fernet import Fernet


def _derive_fernet_key(master_secret: str) -> bytes:
    digest = hashlib.sha256(master_secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


class LumisVault:
    """
    Zero-redeploy encrypted credential store backed by SQLite.
    Falls back to environment variables if a secret is not overridden in UI.
    """

    def __init__(self, db_path: Optional[str] = None, master_key: Optional[str] = None):
        self.db_path = db_path or os.getenv("LUMIS_STATE_DB", "/opt/data/lumis.db")
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        raw_secret = master_key or os.getenv("DASHBOARD_KEY") or "lumis-default-vault-secret"
        self.cipher = Fernet(_derive_fernet_key(raw_secret))
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS lumis_vault (
                    key_name TEXT PRIMARY KEY,
                    category TEXT NOT NULL DEFAULT 'model',
                    encrypted_value TEXT NOT NULL,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()

    def set_secret(
        self,
        key_name: str,
        plain_value: str,
        category: str = "model",
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        token = self.cipher.encrypt(plain_value.strip().encode("utf-8")).decode("utf-8")
        meta_str = json.dumps(meta or {})
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO lumis_vault (key_name, category, encrypted_value, meta_json, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key_name) DO UPDATE SET
                    category = excluded.category,
                    encrypted_value = excluded.encrypted_value,
                    meta_json = excluded.meta_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (key_name, category, token, meta_str),
            )
            conn.commit()

    def get_secret(self, key_name: str, env_fallback: Optional[str] = None) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT encrypted_value FROM lumis_vault WHERE key_name = ?",
                (key_name,),
            ).fetchone()
        if row:
            try:
                return self.cipher.decrypt(row["encrypted_value"].encode("utf-8")).decode("utf-8")
            except Exception:
                return None
        fallback_env = env_fallback or key_name
        return os.getenv(fallback_env)

    def delete_secret(self, key_name: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM lumis_vault WHERE key_name = ?", (key_name,))
            conn.commit()

    def list_masked(self) -> list[Dict[str, Any]]:
        """Safe for browser UI: returns masked previews and metadata, never plaintext."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT key_name, category, encrypted_value, meta_json, updated_at FROM lumis_vault ORDER BY updated_at DESC"
            ).fetchall()
        items = []
        for r in rows:
            masked = "••••••••"
            try:
                plain = self.cipher.decrypt(r["encrypted_value"].encode("utf-8")).decode("utf-8")
                if len(plain) > 8:
                    masked = f"{plain[:4]}••••{plain[-4:]}"
            except Exception:
                masked = "invalid-key"
            items.append(
                {
                    "key_name": r["key_name"],
                    "category": r["category"],
                    "masked_value": masked,
                    "meta": json.loads(r["meta_json"] or "{}"),
                    "updated_at": r["updated_at"],
                }
            )
        return items
