"""MCP (Model Context Protocol) servers: registry, discovery and calls.

Two transports, both JSON-RPC 2.0:

* http  - a POST to the server URL; the reply is either a JSON body or an SSE
          stream (`data: {...}` lines), and an `Mcp-Session-Id` response header
          is echoed on later calls when the server issues one.
* stdio - a local command spawned for the handshake and the call, then closed.
          The free container has no long-lived process budget, so each call is
          its own short session.

The registry stores what each server advertised at its last successful probe,
so the dashboard can list tools even while a server is offline.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

from . import store

log = logging.getLogger("luffy.p4.mcp")

KEY = "p4:mcp:v1"
PROTOCOL_VERSION = "2025-06-18"
HTTP_TIMEOUT = 20
STDIO_TIMEOUT = 25


def _empty() -> Dict[str, Any]:
    return {"servers": {}, "updated_at": store.iso_now()}


def _doc() -> Dict[str, Any]:
    doc = store.get(KEY, None)
    if not isinstance(doc, dict):
        return _empty()
    doc.setdefault("servers", {})
    return doc


def _server_id(name: str) -> str:
    base = re.sub(r"[^a-z0-9_-]", "-", (name or "").strip().lower()).strip("-")[:32]
    return base or ("mcp-" + uuid.uuid4().hex[:6])


def list_servers() -> List[Dict[str, Any]]:
    servers = _doc()["servers"]
    return sorted(servers.values(), key=lambda s: s.get("name", ""))


def get_server(server_id: str) -> Optional[Dict[str, Any]]:
    return _doc()["servers"].get(server_id)


def upsert(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Add or update a server definition."""
    name = str(payload.get("name") or "").strip()
    transport = str(payload.get("transport") or "http").lower()
    if transport not in ("http", "stdio"):
        return {"ok": False, "error": "transport must be http or stdio"}
    if not name:
        return {"ok": False, "error": "name required"}
    if transport == "http" and not str(payload.get("url") or "").strip():
        return {"ok": False, "error": "url required for http transport"}
    if transport == "stdio" and not str(payload.get("command") or "").strip():
        return {"ok": False, "error": "command required for stdio transport"}
    server_id = str(payload.get("id") or "").strip() or _server_id(name)
    headers = payload.get("headers") or {}
    if not isinstance(headers, dict):
        headers = {}
    args = payload.get("args") or []
    if not isinstance(args, list):
        args = []
    env = payload.get("env") or {}
    if not isinstance(env, dict):
        env = {}
    result: Dict[str, Any] = {}

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        existing = doc["servers"].get(server_id, {})
        entry = {
            "id": server_id,
            "name": name,
            "transport": transport,
            "url": str(payload.get("url") or "").strip(),
            "command": str(payload.get("command") or "").strip(),
            "args": [str(a) for a in args][:20],
            "headers": {str(k): str(v) for k, v in list(headers.items())[:20]},
            "env": {str(k): str(v) for k, v in list(env.items())[:20]},
            "enabled": bool(payload.get("enabled", existing.get("enabled", True))),
            "tools": existing.get("tools", []),
            "last_status": existing.get("last_status", ""),
            "last_error": existing.get("last_error", ""),
            "last_seen_at": existing.get("last_seen_at", ""),
            "created_at": existing.get("created_at", store.iso_now()),
            "updated_at": store.iso_now(),
        }
        doc["servers"][server_id] = entry
        doc["updated_at"] = store.iso_now()
        result.update(entry)
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": True, "server": result}


def delete(server_id: str) -> Dict[str, Any]:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        removed = doc["servers"].pop(server_id, None)
        doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": get_server(server_id) is None}


def toggle(server_id: str, enabled: bool) -> Dict[str, Any]:
    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["servers"].get(server_id)
        if entry:
            entry["enabled"] = bool(enabled)
            entry["updated_at"] = store.iso_now()
            doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    server = get_server(server_id)
    return {"ok": bool(server), "server": server}


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------
class _HttpTransport:
    def __init__(self, server: Dict[str, Any]) -> None:
        self.url = server.get("url", "")
        self.headers = dict(server.get("headers") or {})
        self.session_id = ""
        self._next_id = 0

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Luffy-MCP/1.0",
        }
        headers.update(self.headers)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def request(self, method: str, params: Optional[Dict[str, Any]] = None, notify: bool = False) -> Dict[str, Any]:
        self._next_id += 1
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notify:
            payload["id"] = self._next_id
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers=self._headers(), method="POST")
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            session = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id") or ""
            if session:
                self.session_id = session
            raw = resp.read(400_000).decode("utf-8", errors="replace")
            ctype = (resp.headers.get("Content-Type") or "").lower()
        if notify:
            return {"result": {}}
        if "text/event-stream" in ctype or raw.lstrip().startswith(("event:", "data:")):
            for line in raw.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    parsed = json.loads(chunk)
                except Exception:
                    continue
                if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                    return parsed
            raise RuntimeError("MCP SSE stream carried no JSON-RPC result")
        parsed = json.loads(raw or "{}")
        if not isinstance(parsed, dict):
            raise RuntimeError("MCP returned a non-object JSON body")
        return parsed


class _StdioTransport:
    def __init__(self, server: Dict[str, Any]) -> None:
        self.command = server.get("command", "")
        self.args = list(server.get("args") or [])
        self.env = dict(server.get("env") or {})
        self.proc: Optional[subprocess.Popen] = None
        self._next_id = 0
        self._lock = threading.Lock()

    def start(self) -> None:
        env = dict(os.environ)
        env.update({str(k): str(v) for k, v in self.env.items()})
        self.proc = subprocess.Popen(
            [self.command] + [str(a) for a in self.args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )

    def _read_result(self, want_id: int) -> Dict[str, Any]:
        assert self.proc and self.proc.stdout
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("MCP stdio server closed the stream")
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                parsed = json.loads(line)
            except Exception:
                continue
            if isinstance(parsed, dict) and parsed.get("id") == want_id:
                return parsed

    def request(self, method: str, params: Optional[Dict[str, Any]] = None, notify: bool = False) -> Dict[str, Any]:
        if not self.proc:
            self.start()
        assert self.proc and self.proc.stdin
        self._next_id += 1
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notify:
            payload["id"] = self._next_id
        with self._lock:
            self.proc.stdin.write(json.dumps(payload) + "\n")
            self.proc.stdin.flush()
            if notify:
                return {"result": {}}
            return self._read_result(self._next_id)

    def close(self) -> None:
        if not self.proc:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.proc = None


def _open(server: Dict[str, Any]) -> Any:
    if server.get("transport") == "stdio":
        return _StdioTransport(server)
    return _HttpTransport(server)


def _handshake(transport: Any) -> Dict[str, Any]:
    init = transport.request(
        "initialize",
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"roots": {"listChanged": False}, "tools": {}},
            "clientInfo": {"name": "luffy", "version": "7.4"},
        },
    )
    if isinstance(init, dict) and init.get("error"):
        raise RuntimeError(str(init["error"])[:300])
    try:
        transport.request("notifications/initialized", {}, notify=True)
    except Exception:
        pass
    return init


def probe(server_id: str) -> Dict[str, Any]:
    """Handshake with a server, cache the tools it advertises, record status."""
    server = get_server(server_id)
    if not server:
        return {"ok": False, "error": "server not found"}
    transport = _open(server)
    tools: List[Dict[str, Any]] = []
    error = ""
    try:
        _handshake(transport)
        listing = transport.request("tools/list", {})
        if isinstance(listing, dict) and listing.get("error"):
            raise RuntimeError(str(listing["error"])[:300])
        result = (listing or {}).get("result") or {}
        for tool in result.get("tools") or []:
            if not isinstance(tool, dict):
                continue
            tools.append(
                {
                    "name": str(tool.get("name") or "")[:80],
                    "description": str(tool.get("description") or "")[:300],
                    "input_schema": tool.get("inputSchema") or {},
                }
            )
    except Exception as exc:
        error = str(exc)[:300]
    finally:
        if hasattr(transport, "close"):
            transport.close()

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["servers"].get(server_id)
        if entry:
            entry["tools"] = tools
            entry["last_status"] = "ok" if not error else "error"
            entry["last_error"] = error
            entry["last_seen_at"] = store.iso_now()
            entry["updated_at"] = store.iso_now()
            doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    return {
        "ok": not error,
        "server_id": server_id,
        "tools": tools,
        "tool_count": len(tools),
        "error": error,
    }


def call(server_id: str, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Call one tool on a server and flatten its content into text."""
    server = get_server(server_id)
    if not server:
        return {"ok": False, "error": "server not found"}
    if not server.get("enabled", True):
        return {"ok": False, "error": f"MCP server '{server_id}' is disabled"}
    tool_name = str(tool_name or "").strip()
    if not tool_name:
        return {"ok": False, "error": "tool name required"}
    transport = _open(server)
    try:
        _handshake(transport)
        reply = transport.request("tools/call", {"name": tool_name, "arguments": arguments or {}})
    except Exception as exc:
        if hasattr(transport, "close"):
            transport.close()
        return {"ok": False, "error": str(exc)[:300]}
    finally:
        if hasattr(transport, "close"):
            transport.close()
    if isinstance(reply, dict) and reply.get("error"):
        return {"ok": False, "error": str(reply["error"])[:300]}
    result = (reply or {}).get("result") or {}
    parts: List[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict):
            if item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(f"[{item.get('type', 'content')}]")
    text = "\n".join(p for p in parts if p).strip()
    if not text and result.get("structuredContent"):
        text = json.dumps(result["structuredContent"], ensure_ascii=False)[:4000]
    return {
        "ok": not bool(result.get("isError")),
        "server_id": server_id,
        "tool": tool_name,
        "text": text[:8000],
        "is_error": bool(result.get("isError")),
    }


def stats() -> Dict[str, Any]:
    servers = list_servers()
    return {
        "servers": len(servers),
        "enabled": sum(1 for s in servers if s.get("enabled", True)),
        "tools": sum(len(s.get("tools") or []) for s in servers),
        "healthy": sum(1 for s in servers if s.get("last_status") == "ok"),
    }
