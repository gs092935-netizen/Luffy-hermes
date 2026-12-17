"""Personal API keys and the OpenAI-compatible ``/api/v1`` surface.

A key looks like ``lfy_sk_<32 hex>``. Only its SHA-256 hash is stored, so a
database leak cannot be replayed; the plaintext is shown once, at creation, and
never again. Keys are scoped (``chat`` today) and carry a last-used stamp.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
from typing import Any, Dict, List, Optional

from .phase3_db import DocStore, new_id, now_iso

KEY_PREFIX = "apikey:"
TOKEN_PREFIX = "lfy_sk_"


def _hash(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _mask(token_prefix: str, last4: str) -> str:
    return f"{token_prefix}••••••••{last4}"


class ApiKeyStore:
    def __init__(self, store: Optional[DocStore] = None, table: str = "lumis_api_keys"):
        self.store = store or DocStore(table)
        self._lock = threading.RLock()

    def create(self, name: str, scopes: Optional[List[str]] = None) -> Dict[str, Any]:
        token = TOKEN_PREFIX + secrets.token_hex(16)
        doc = {
            "id": new_id("ak"),
            "name": (name or "Key").strip()[:60],
            "hash": _hash(token),
            "prefix": token[:12],
            "last4": token[-4:],
            "scopes": [str(s)[:20] for s in (scopes or ["chat"])],
            "created_at": now_iso(),
            "last_used_at": "",
            "requests": 0,
            "revoked_at": "",
        }
        with self._lock:
            self.store.put(KEY_PREFIX + doc["id"], doc)
        public = self._public(doc)
        public["key"] = token  # shown once
        return public

    @staticmethod
    def _public(doc: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": doc.get("id"),
            "name": doc.get("name"),
            "masked": _mask(str(doc.get("prefix") or TOKEN_PREFIX), str(doc.get("last4") or "····")),
            "scopes": doc.get("scopes") or ["chat"],
            "created_at": doc.get("created_at"),
            "last_used_at": doc.get("last_used_at") or "",
            "requests": int(doc.get("requests") or 0),
            "revoked": bool(doc.get("revoked_at")),
        }

    def list_keys(self) -> List[Dict[str, Any]]:
        rows = [self._public(d) for d in self.store.all(KEY_PREFIX).values() if isinstance(d, dict)]
        rows.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return rows

    def revoke(self, key_id: str) -> Dict[str, Any]:
        clean = re.sub(r"[^a-zA-Z0-9]", "", str(key_id or ""))[:40]
        doc = self.store.get(KEY_PREFIX + clean)
        if not doc:
            return {"ok": False, "error": "key not found"}
        if not doc.get("revoked_at"):
            doc["revoked_at"] = now_iso()
            self.store.put(KEY_PREFIX + clean, doc)
        return {"ok": True, "key": self._public(doc)}

    def verify(self, token: str, scope: str = "chat") -> Optional[Dict[str, Any]]:
        token = str(token or "").strip()
        if not token.startswith(TOKEN_PREFIX):
            return None
        wanted = _hash(token)
        for doc in self.store.all(KEY_PREFIX).values():
            if not isinstance(doc, dict) or doc.get("revoked_at"):
                continue
            if str(doc.get("hash") or "") != wanted:
                continue
            if scope and scope not in (doc.get("scopes") or []):
                return None
            doc["requests"] = int(doc.get("requests") or 0) + 1
            doc["last_used_at"] = now_iso()
            self.store.put(KEY_PREFIX + str(doc.get("id")), doc)
            return self._public(doc)
        return None
