"""HTTP surface for Phase 3: approvals, the upgraded vault and personal API keys.

The bot's own request handler is a single hand-rolled ``BaseHTTPRequestHandler``.
Rather than grow it, this module owns a self-contained router that the handler
calls at the end of ``do_GET`` and ``do_POST``::

    if PHASE3_API is not None and PHASE3_API.handle(self):
        return

Everything lives under ``/api/p3/`` so it cannot collide with other surfaces,
plus the public OpenAI-compatible ``/api/v1/`` endpoints and the
``/control`` page.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

from .api_keys import ApiKeyStore
from .approvals import ApprovalCenter
from .secret_vault import KINDS, SecretVault

UI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lumis_ui")

MAX_BODY = 65536


class Phase3API:
    def __init__(self) -> None:
        self.approvals = ApprovalCenter()
        self.vault = SecretVault()
        self.keys = ApiKeyStore()
        self._llm: Optional[Callable[[List[Dict[str, Any]], str], Dict[str, Any]]] = None
        self._agents: Optional[Callable[[], List[Dict[str, Any]]]] = None

    # -- wiring ----------------------------------------------------------
    def set_llm(self, fn: Callable[[List[Dict[str, Any]], str], Dict[str, Any]]) -> None:
        self._llm = fn

    def set_agents(self, fn: Callable[[], List[Dict[str, Any]]]) -> None:
        self._agents = fn

    def agents(self) -> List[Dict[str, Any]]:
        if self._agents is None:
            return [{"id": "luffy", "name": "Luffy"}]
        try:
            return self._agents() or [{"id": "luffy", "name": "Luffy"}]
        except Exception:
            return [{"id": "luffy", "name": "Luffy"}]

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _send(handler: Any, status: int, payload: Any, content_type: str = "application/json; charset=utf-8") -> None:
        body = payload if isinstance(payload, (bytes, str)) else json.dumps(payload, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Access-Control-Allow-Origin", "*")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    @staticmethod
    def _body(handler: Any) -> Dict[str, Any]:
        try:
            length = int(handler.headers.get("Content-Length", "0") or "0")
        except Exception:
            length = 0
        if length <= 0:
            return {}
        try:
            raw = handler.rfile.read(min(length, MAX_BODY)).decode("utf-8", errors="replace")
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _key_ok(handler: Any, qs: Dict[str, List[str]]) -> bool:
        checker = getattr(handler, "_check_key", None)
        if callable(checker):
            try:
                if checker(qs):
                    return True
            except Exception:
                pass
        return False

    @staticmethod
    def _bearer(handler: Any) -> str:
        auth = (handler.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return (handler.headers.get("X-Api-Key") or "").strip()

    def _asset(self, handler: Any, name: str, content_type: str) -> None:
        path = os.path.join(UI_DIR, name)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except Exception:
            self._send(handler, 404, {"ok": False, "error": f"{name} missing"})
            return
        self._send(handler, 200, data, content_type)

    # -- router ----------------------------------------------------------
    def handle(self, handler: Any) -> bool:
        parsed = urllib.parse.urlparse(getattr(handler, "path", "") or "")
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)
        method = (getattr(handler, "command", "GET") or "GET").upper()

        if method == "OPTIONS" and (path.startswith("/api/p3") or path.startswith("/api/v1")):
            self._send(handler, 204, b"", "text/plain")
            return True

        if path in ("/control", "/vault"):
            if not self._key_ok(handler, qs):
                self._send(handler, 403, b"403 Forbidden", "text/plain; charset=utf-8")
                return True
            self._asset(handler, "control.html", "text/html; charset=utf-8")
            return True
        if path == "/control.css":
            self._asset(handler, "control.css", "text/css; charset=utf-8")
            return True
        if path == "/control.js":
            self._asset(handler, "control.js", "application/javascript; charset=utf-8")
            return True

        if path.startswith("/api/v1/"):
            return self._handle_v1(handler, path, method)

        if not path.startswith("/api/p3"):
            return False

        if not self._key_ok(handler, qs):
            self._send(handler, 403, {"ok": False, "error": "403 Forbidden"})
            return True

        try:
            return self._handle_p3(handler, path, method, qs)
        except Exception as exc:  # pragma: no cover - defensive
            self._send(handler, 500, {"ok": False, "error": str(exc)[:300]})
            return True

    # -- /api/p3 ---------------------------------------------------------
    def _handle_p3(self, handler: Any, path: str, method: str, qs: Dict[str, List[str]]) -> bool:
        agent_id = re.sub(r"[^a-z0-9_-]", "", (qs.get("agent_id") or [""])[0].lower())[:32]

        if path == "/api/p3/overview":
            self._send(
                handler,
                200,
                {
                    "ok": True,
                    "approvals": dict(self.approvals.stats(), wired=self.approvals._executor is not None),
                    "vault": self.vault.stats(),
                    "keys": {"total": len(self.keys.list_keys())},
                    "agents": self.agents(),
                    "kinds": KINDS,
                },
            )
            return True

        if path == "/api/p3/approvals":
            self._send(
                handler,
                200,
                {
                    "ok": True,
                    "policy": self.approvals.policy(),
                    "pending": self.approvals.pending(agent_id),
                    "history": self.approvals.history(20),
                    "spent_today": self.approvals.spend_today(),
                },
            )
            return True

        if path == "/api/p3/approvals/decide":
            body = self._body(handler)
            result = self.approvals.decide(str(body.get("id") or ""), str(body.get("decision") or ""))
            self._send(handler, 200 if result.get("ok") else 400, result)
            return True

        if path == "/api/p3/policy":
            body = self._body(handler)
            if method == "GET":
                self._send(handler, 200, {"ok": True, "policy": self.approvals.policy()})
                return True
            if body.get("add_pattern"):
                bucket = str(body.get("bucket") or "allow")
                policy = self.approvals.add_pattern(bucket, str(body.get("add_pattern")))
            elif body.get("remove_pattern"):
                bucket = str(body.get("bucket") or "allow")
                policy = self.approvals.remove_pattern(bucket, str(body.get("remove_pattern")))
            else:
                policy = self.approvals.save_policy(body)
            self._send(handler, 200, {"ok": True, "policy": policy})
            return True

        if path == "/api/p3/vault":
            self._send(
                handler,
                200,
                {
                    "ok": True,
                    "entries": self.vault.list_entries(),
                    "requests": self.vault.pending_requests(),
                    "kinds": KINDS,
                    "stats": self.vault.stats(),
                    "agents": self.agents(),
                },
            )
            return True

        if path == "/api/p3/vault/save":
            body = self._body(handler)
            values = body.get("values") if isinstance(body.get("values"), dict) else {}
            bots = body.get("allowed_bots") if isinstance(body.get("allowed_bots"), list) else None
            try:
                entry = self.vault.save_entry(
                    name=str(body.get("name") or ""),
                    kind=str(body.get("kind") or "api_key"),
                    values=values,
                    allowed_bots=bots,
                    meta=body.get("meta") if isinstance(body.get("meta"), dict) else None,
                    entry_id=str(body.get("id") or ""),
                )
            except Exception as exc:
                self._send(handler, 400, {"ok": False, "error": str(exc)[:200]})
                return True
            self._send(handler, 200, {"ok": True, "entry": self.vault.masked(entry), "entries": self.vault.list_entries()})
            return True

        if path == "/api/p3/vault/delete":
            body = self._body(handler)
            ok = self.vault.delete_entry(str(body.get("id") or ""))
            self._send(handler, 200 if ok else 404, {"ok": ok, "entries": self.vault.list_entries()})
            return True

        if path == "/api/p3/vault/use":
            body = self._body(handler)
            result = self.vault.use(str(body.get("id") or ""), str(body.get("bot_id") or ""), str(body.get("field") or ""))
            # Deliberately no plaintext in the response: "use" is a server-side check.
            self._send(handler, 200 if result.get("ok") else 400, {"ok": bool(result.get("ok")), "error": result.get("error", "")})
            return True

        if path == "/api/p3/vault/totp":
            body = self._body(handler)
            result = self.vault.totp_for(str(body.get("id") or ""), str(body.get("bot_id") or ""))
            self._send(handler, 200 if result.get("ok") else 400, result)
            return True

        if path == "/api/p3/secret-requests":
            self._send(handler, 200, {"ok": True, "requests": self.vault.pending_requests(agent_id)})
            return True

        if path == "/api/p3/secret-requests/resolve":
            body = self._body(handler)
            values = body.get("values") if isinstance(body.get("values"), dict) else {}
            result = self.vault.resolve_request(str(body.get("id") or ""), values)
            self._send(handler, 200 if result.get("ok") else 400, result)
            return True

        if path == "/api/p3/secret-requests/cancel":
            body = self._body(handler)
            result = self.vault.cancel_request(str(body.get("id") or ""))
            self._send(handler, 200 if result.get("ok") else 400, result)
            return True

        if path == "/api/p3/keys":
            self._send(handler, 200, {"ok": True, "keys": self.keys.list_keys()})
            return True

        if path == "/api/p3/keys/create":
            body = self._body(handler)
            created = self.keys.create(str(body.get("name") or "Key"), body.get("scopes") if isinstance(body.get("scopes"), list) else None)
            self._send(handler, 200, {"ok": True, "created": created, "keys": self.keys.list_keys()})
            return True

        if path == "/api/p3/keys/revoke":
            body = self._body(handler)
            result = self.keys.revoke(str(body.get("id") or ""))
            result["keys"] = self.keys.list_keys()
            self._send(handler, 200 if result.get("ok") else 404, result)
            return True

        return False

    # -- /api/v1 ---------------------------------------------------------
    def _handle_v1(self, handler: Any, path: str, method: str) -> bool:
        token = self._bearer(handler)
        key = self.keys.verify(token, "chat") if token else None
        if not key:
            self._send(handler, 401, {"error": {"message": "Invalid or missing API key", "type": "invalid_request_error"}})
            return True

        if path == "/api/v1/models":
            models = [{"id": "luffy", "object": "model", "created": int(time.time()), "owned_by": "lumis"}]
            try:
                for agent in self.agents():
                    models.append(
                        {
                            "id": str(agent.get("id") or "luffy"),
                            "object": "model",
                            "created": int(time.time()),
                            "owned_by": "lumis",
                        }
                    )
            except Exception:
                pass
            self._send(handler, 200, {"object": "list", "data": models})
            return True

        if path == "/api/v1/chat/completions":
            if method != "POST":
                self._send(handler, 405, {"error": {"message": "Use POST", "type": "invalid_request_error"}})
                return True
            body = self._body(handler)
            messages = body.get("messages")
            if not isinstance(messages, list) or not messages:
                self._send(handler, 400, {"error": {"message": "messages[] is required", "type": "invalid_request_error"}})
                return True
            clean: List[Dict[str, Any]] = []
            for item in messages[:40]:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "user")
                if role not in ("system", "user", "assistant"):
                    role = "user"
                content = item.get("content")
                if isinstance(content, list):
                    content = " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
                clean.append({"role": role, "content": str(content or "")[:12000]})
            if self._llm is None:
                self._send(handler, 503, {"error": {"message": "Model router unavailable", "type": "server_error"}})
                return True
            started = time.time()
            try:
                reply = self._llm(clean, str(body.get("model") or "luffy"))
            except Exception as exc:
                self._send(handler, 502, {"error": {"message": str(exc)[:300], "type": "server_error"}})
                return True
            content = str((reply or {}).get("content") or "")
            model_name = str(body.get("model") or "luffy")
            if body.get("stream"):
                chunk = {
                    "id": "chatcmpl-lumis",
                    "object": "chat.completion.chunk",
                    "created": int(started),
                    "model": model_name,
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
                }
                done = dict(chunk)
                done["choices"] = [{"index": 0, "delta": {}, "finish_reason": "stop"}]
                payload = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: {json.dumps(done, ensure_ascii=False)}\n\ndata: [DONE]\n\n"
                self._send(handler, 200, payload, "text/event-stream; charset=utf-8")
                return True
            usage = (reply or {}).get("usage") or {}
            self._send(
                handler,
                200,
                {
                    "id": "chatcmpl-lumis",
                    "object": "chat.completion",
                    "created": int(started),
                    "model": model_name,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                        "completion_tokens": int(usage.get("completion_tokens") or 0),
                        "total_tokens": int(usage.get("total_tokens") or 0),
                    },
                    "lumis": {"api_key": key.get("name"), "agent": model_name},
                },
            )
            return True

        self._send(handler, 404, {"error": {"message": "Unknown endpoint", "type": "invalid_request_error"}})
        return True
