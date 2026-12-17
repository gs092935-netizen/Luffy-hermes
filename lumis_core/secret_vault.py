"""Encrypted secret vault: API keys, website logins, command credentials, cards,
contacts and one-time-password seeds.

Design rules that the rest of the app relies on:

* Everything is encrypted at rest with Fernet, keyed from ``DASHBOARD_KEY``, and
  the ciphertext lives in the durable document store (Postgres on Render).
* Nothing in this module ever returns a plaintext secret to the browser or to a
  model. Reads return masked previews only; :meth:`SecretVault.use` is the one
  server-side door for an authorised bot.
* Entries keep the old ``LumisVault`` method names so existing callers
  (``_vault_secret``, the provider router, the cloud browser) keep working
  unchanged while the data becomes durable and richer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken

from .phase3_db import DocStore, new_id, now_iso, to_float

ENTRY_PREFIX = "sec:"
REQUEST_PREFIX = "reqsec:"

KINDS: Dict[str, Dict[str, Any]] = {
    "api_key": {
        "label": "API key",
        "fields": ["value"],
        "secret": ["value"],
        "hint": "Any service token the bots call (Groq, OpenAI, Steel, Neon...).",
    },
    "login": {
        "label": "Website login",
        "fields": ["username", "password", "url", "totp"],
        "secret": ["password", "totp"],
        "hint": "A site the bots sign in to. The password stays server-side.",
    },
    "command": {
        "label": "Command credential",
        "fields": ["value", "env"],
        "secret": ["value"],
        "hint": "Injected as an environment variable into shell / Python runs.",
    },
    "card": {
        "label": "Card",
        "fields": ["name", "number", "exp", "cvv"],
        "secret": ["number", "cvv"],
        "hint": "Payment card. Only the last four digits are ever shown.",
    },
    "contact": {
        "label": "Contact",
        "fields": ["name", "email", "phone", "address"],
        "secret": [],
        "hint": "Address-book details a bot may need to fill a form.",
    },
    "otp": {
        "label": "One-time password",
        "fields": ["issuer", "account", "secret"],
        "secret": ["secret"],
        "hint": "TOTP seed. Codes are generated here, the seed is never shown.",
    },
}

MASK = "••••••••"


def _fernet() -> Fernet:
    raw = os.getenv("DASHBOARD_KEY") or os.getenv("LUMIS_VAULT_SECRET") or "lumis-default-vault-secret"
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _mask_value(field: str, value: str) -> str:
    value = str(value or "")
    if not value:
        return ""
    if field in ("password", "cvv", "secret", "totp"):
        return MASK
    if field == "value":
        if len(value) <= 8:
            return MASK
        return f"{value[:4]}••••{value[-4:]}"
    if field == "number":
        digits = re.sub(r"\D", "", value)
        return f"•••• {digits[-4:]}" if len(digits) >= 4 else MASK
    if field == "email":
        if "@" in value:
            local, _, domain = value.partition("@")
            return f"{local[:1]}•••@{domain}"
        return MASK
    if field == "phone":
        digits = re.sub(r"\D", "", value)
        return f"••••{digits[-4:]}" if len(digits) >= 4 else MASK
    return value[:80]


def totp_code(secret: str, digits: int = 6, period: int = 30, at: Optional[float] = None) -> str:
    """RFC 6238 TOTP from a base32 seed (pure stdlib)."""
    cleaned = re.sub(r"[^A-Z2-7]", "", (secret or "").upper())
    if not cleaned:
        return ""
    pad = (-len(cleaned)) % 8
    key = base64.b32decode(cleaned + "=" * pad, casefold=True)
    counter = int((at if at is not None else time.time()) // period)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10 ** digits)).zfill(digits)


class SecretVault:
    """Durable, encrypted, per-bot-scoped secret store."""

    def __init__(self, store: Optional[DocStore] = None, table: str = "lumis_secrets"):
        self.store = store or DocStore(table)
        self.cipher = _fernet()
        self._lock = threading.RLock()

    # -- crypto ----------------------------------------------------------
    def _enc(self, value: str) -> str:
        return self.cipher.encrypt(str(value).encode("utf-8")).decode("utf-8")

    def _dec(self, token: str) -> str:
        try:
            return self.cipher.decrypt(str(token).encode("utf-8")).decode("utf-8")
        except (InvalidToken, Exception):
            return ""

    # -- entries ---------------------------------------------------------
    def _entries(self) -> List[Dict[str, Any]]:
        rows = [doc for doc in self.store.all(ENTRY_PREFIX).values() if isinstance(doc, dict)]
        rows.sort(key=lambda d: str(d.get("name") or "").lower())
        return rows

    def find_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        wanted = (name or "").strip().lower()
        for doc in self._entries():
            if str(doc.get("name") or "").strip().lower() == wanted:
                return doc
        return None

    def get_entry(self, entry_id: str) -> Optional[Dict[str, Any]]:
        clean = re.sub(r"[^a-zA-Z0-9]", "", str(entry_id or ""))[:40]
        if not clean:
            return None
        return self.store.get(ENTRY_PREFIX + clean)

    def save_entry(
        self,
        name: str,
        kind: str,
        values: Dict[str, Any],
        allowed_bots: Optional[List[str]] = None,
        meta: Optional[Dict[str, Any]] = None,
        entry_id: str = "",
    ) -> Dict[str, Any]:
        kind = str(kind or "api_key").strip().lower()
        if kind not in KINDS:
            kind = "api_key"
        name = (name or "").strip()[:80]
        if not name:
            raise ValueError("name is required")
        existing = self.get_entry(entry_id) if entry_id else self.find_by_name(name)
        doc = dict(existing) if existing else {
            "id": new_id("sv"),
            "created_at": now_iso(),
            "encrypted": {},
            "fields": [],
            "uses": 0,
        }
        doc["name"] = name
        doc["kind"] = kind
        doc["updated_at"] = now_iso()
        if meta:
            merged = dict(doc.get("meta") or {})
            merged.update({str(k)[:40]: str(v)[:200] for k, v in meta.items()})
            doc["meta"] = merged
        doc.setdefault("meta", {})
        if allowed_bots is not None:
            clean_bots = []
            for bot in allowed_bots:
                bot = re.sub(r"[^a-zA-Z0-9_*:-]", "", str(bot))[:40]
                if bot and bot not in clean_bots:
                    clean_bots.append(bot)
            doc["allowed_bots"] = clean_bots or ["*"]
        doc.setdefault("allowed_bots", ["*"])

        encrypted = dict(doc.get("encrypted") or {})
        fields = list(doc.get("fields") or [])
        for field, raw in (values or {}).items():
            field = re.sub(r"[^a-z_]", "", str(field).lower())[:24]
            if not field or field not in KINDS[kind]["fields"]:
                continue
            raw = str(raw or "")
            if not raw:
                continue
            encrypted[field] = self._enc(raw)
            if field not in fields:
                fields.append(field)
        doc["encrypted"] = encrypted
        doc["fields"] = fields
        if not doc.get("encrypted"):
            raise ValueError("at least one field value is required")
        with self._lock:
            self.store.put(ENTRY_PREFIX + str(doc["id"]), doc)
        return doc

    def delete_entry(self, entry_id: str) -> bool:
        doc = self.get_entry(entry_id)
        if not doc:
            return False
        return self.store.delete(ENTRY_PREFIX + str(doc["id"]))

    def _plain_fields(self, doc: Dict[str, Any]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for field, token in (doc.get("encrypted") or {}).items():
            out[field] = self._dec(token)
        return out

    def masked(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        """Browser-safe view: no plaintext, ever."""
        plain = self._plain_fields(doc)
        preview = {}
        for field in KINDS.get(str(doc.get("kind")), {}).get("fields", []):
            if field in plain and plain[field]:
                preview[field] = _mask_value(field, plain[field])
        return {
            "id": doc.get("id"),
            "name": doc.get("name"),
            "kind": doc.get("kind"),
            "kind_label": KINDS.get(str(doc.get("kind")), {}).get("label", "Secret"),
            "preview": preview,
            "fields": list(doc.get("fields") or []),
            "allowed_bots": doc.get("allowed_bots") or ["*"],
            "meta": doc.get("meta") or {},
            "uses": int(doc.get("uses") or 0),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
        }

    def list_entries(self) -> List[Dict[str, Any]]:
        return [self.masked(doc) for doc in self._entries()]

    # -- per-bot access --------------------------------------------------
    @staticmethod
    def bot_allowed(doc: Dict[str, Any], bot_id: str) -> bool:
        allowed = doc.get("allowed_bots") or ["*"]
        if "*" in allowed or not bot_id:
            return True
        return str(bot_id) in [str(x) for x in allowed]

    def can_use(self, entry_id: str, bot_id: str) -> Dict[str, Any]:
        doc = self.get_entry(entry_id)
        if not doc:
            return {"ok": False, "error": "secret not found"}
        if not self.bot_allowed(doc, bot_id):
            return {"ok": False, "error": "this bot is not allowed to use that secret"}
        return {"ok": True, "entry": doc}

    def use(self, entry_id: str, bot_id: str = "", field: str = "") -> Dict[str, Any]:
        """Server-side use: returns plaintext to the *caller code*, never to a model."""
        check = self.can_use(entry_id, bot_id)
        if not check["ok"]:
            return check
        doc = check["entry"]
        plain = self._plain_fields(doc)
        doc["uses"] = int(doc.get("uses") or 0) + 1
        doc["last_used_at"] = now_iso()
        self.store.put(ENTRY_PREFIX + str(doc["id"]), doc)
        if field:
            return {"ok": True, "value": plain.get(field, ""), "kind": doc.get("kind")}
        return {"ok": True, "fields": plain, "kind": doc.get("kind")}

    def totp_for(self, entry_id: str, bot_id: str = "") -> Dict[str, Any]:
        doc = self.get_entry(entry_id)
        if not doc:
            return {"ok": False, "error": "secret not found"}
        if not self.bot_allowed(doc, bot_id):
            return {"ok": False, "error": "this bot is not allowed to use that secret"}
        plain = self._plain_fields(doc)
        seed = plain.get("secret") or plain.get("totp") or ""
        code = totp_code(seed)
        if not code:
            return {"ok": False, "error": "no TOTP seed on this entry"}
        return {"ok": True, "code": code, "seconds_left": 30 - int(time.time() % 30)}

    # -- secret requests (agent asks, user fills) ------------------------
    def request_secret(
        self,
        name: str,
        kind: str = "api_key",
        why: str = "",
        agent_id: str = "luffy",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        kind = str(kind or "api_key").strip().lower()
        if kind not in KINDS:
            kind = "api_key"
        request = {
            "id": new_id("sr"),
            "agent_id": agent_id or "luffy",
            "name": (name or "Secret").strip()[:80],
            "kind": kind,
            "fields": fields or KINDS[kind]["fields"],
            "why": (why or "").strip()[:300],
            "status": "pending",
            "created_at": now_iso(),
            "created_ts": time.time(),
            "resolved_at": "",
        }
        self.store.put(REQUEST_PREFIX + request["id"], request)
        return request

    def pending_requests(self, agent_id: str = "") -> List[Dict[str, Any]]:
        rows = [
            doc
            for doc in self.store.all(REQUEST_PREFIX).values()
            if isinstance(doc, dict) and doc.get("status") == "pending"
        ]
        if agent_id:
            rows = [d for d in rows if str(d.get("agent_id")) == str(agent_id)]
        rows.sort(key=lambda d: float(d.get("created_ts") or 0))
        return rows

    def resolve_request(self, request_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
        clean = re.sub(r"[^a-zA-Z0-9]", "", str(request_id or ""))[:40]
        doc = self.store.get(REQUEST_PREFIX + clean)
        if not doc:
            return {"ok": False, "error": "request not found"}
        if doc.get("status") != "pending":
            return {"ok": False, "error": f"request already {doc.get('status')}"}
        entry = self.save_entry(
            name=str(doc.get("name") or "Secret"),
            kind=str(doc.get("kind") or "api_key"),
            values=values or {},
            allowed_bots=[str(doc.get("agent_id") or "*")],
            meta={"source": "request", "request_id": clean},
        )
        doc["status"] = "saved"
        doc["resolved_at"] = now_iso()
        doc["entry_id"] = entry.get("id")
        self.store.put(REQUEST_PREFIX + clean, doc)
        return {"ok": True, "entry": self.masked(entry), "request": doc}

    def cancel_request(self, request_id: str) -> Dict[str, Any]:
        clean = re.sub(r"[^a-zA-Z0-9]", "", str(request_id or ""))[:40]
        doc = self.store.get(REQUEST_PREFIX + clean)
        if not doc:
            return {"ok": False, "error": "request not found"}
        doc["status"] = "cancelled"
        doc["resolved_at"] = now_iso()
        self.store.put(REQUEST_PREFIX + clean, doc)
        return {"ok": True, "request": doc}

    # -- LumisVault-compatible surface -----------------------------------
    def get_secret(self, key_name: str, env_fallback: Optional[str] = None) -> Optional[str]:
        doc = self.find_by_name(key_name)
        if doc:
            plain = self._plain_fields(doc)
            value = plain.get("value") or plain.get("password") or ""
            if value:
                return value
        return os.getenv(env_fallback or key_name)

    def set_secret(
        self,
        key_name: str,
        plain_value: str,
        category: str = "model",
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        merged_meta = dict(meta or {})
        merged_meta.setdefault("category", category)
        self.save_entry(
            name=key_name,
            kind="api_key",
            values={"value": plain_value},
            meta=merged_meta,
        )

    def delete_secret(self, key_name: str) -> None:
        doc = self.find_by_name(key_name)
        if doc:
            self.delete_entry(str(doc.get("id")))

    def list_masked(self) -> List[Dict[str, Any]]:
        """Old shape kept for /api/vault and the existing app sheet."""
        out: List[Dict[str, Any]] = []
        for doc in self._entries():
            view = self.masked(doc)
            preview = view.get("preview") or {}
            masked_value = (
                preview.get("value")
                or preview.get("password")
                or preview.get("number")
                or next((v for v in preview.values() if v), MASK)
            )
            meta = dict(view.get("meta") or {})
            meta.setdefault("category", meta.get("category") or view.get("kind"))
            out.append(
                {
                    "key_name": view["name"],
                    "category": meta.get("category") or view.get("kind"),
                    "masked_value": masked_value,
                    "meta": meta,
                    "updated_at": view.get("updated_at"),
                    "id": view["id"],
                    "kind": view["kind"],
                    "allowed_bots": view["allowed_bots"],
                }
            )
        return out

    # -- migration -------------------------------------------------------
    def migrate_from(self, old_vault: Any) -> int:
        """Copy entries from the old SQLite vault. Additive: nothing is deleted."""
        if old_vault is None:
            return 0
        copied = 0
        try:
            rows = old_vault.list_masked()
        except Exception:
            return 0
        for row in rows or []:
            name = str(row.get("key_name") or "").strip()
            if not name or self.find_by_name(name):
                continue
            try:
                value = old_vault.get_secret(name)
            except Exception:
                value = None
            if not value:
                continue
            try:
                self.save_entry(
                    name=name,
                    kind="api_key",
                    values={"value": value},
                    meta={"category": str(row.get("category") or "model"), "migrated": "sqlite"},
                )
                copied += 1
            except Exception:
                continue
        return copied

    def stats(self) -> Dict[str, Any]:
        entries = self._entries()
        by_kind: Dict[str, int] = {}
        for doc in entries:
            kind = str(doc.get("kind") or "api_key")
            by_kind[kind] = by_kind.get(kind, 0) + 1
        return {
            "total": len(entries),
            "by_kind": by_kind,
            "pending_requests": len(self.pending_requests()),
            "storage": self.store.backend(),
            "kinds": {k: v["label"] for k, v in KINDS.items()},
        }
