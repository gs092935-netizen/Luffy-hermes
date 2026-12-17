"""Approvals: modes, allow/block lists, spending limits, inline approval cards.

Every risky thing a bot wants to do passes through :meth:`ApprovalCenter.gate`.
It answers one of three ways:

``allow``  the action may run now (an allow-list hit, or Auto mode)
``ask``    a pending approval card was created and the caller must stop
``deny``   a block-list hit or a spending limit stopped it outright

The gate is deliberately fail-safe for the *caller*: any internal error returns
``None`` so the bot keeps its previous behaviour instead of locking up. The
reason is logged.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .phase3_db import DocStore, new_id, now_iso, to_float

POLICY_KEY = "policy:global"
REQUEST_PREFIX = "req:"
SPEND_PREFIX = "spend:"

APPROVAL_TTL_SECONDS = 30 * 60
MONEY_KEYS = (
    "amount",
    "price",
    "total",
    "cost",
    "value",
    "budget",
    "max_price",
    "maxprice",
    "spend",
    "fee",
)
SPEND_TOOL_HINTS = (
    "pay",
    "purchase",
    "buy",
    "checkout",
    "order",
    "book",
    "subscribe",
    "transfer",
    "invoice",
    "topup",
    "top_up",
    "refund",
    "donate",
    "bid",
)
EXTERNAL_SEND_HINTS = (
    "send",
    "post",
    "publish",
    "tweet",
    "email",
    "message",
    "sms",
    "whatsapp",
    "telegram",
    "delete",
    "remove",
    "revoke",
    "invite",
    "share",
    "comment",
    "reply",
    "submit",
    "upload",
    "deploy",
    "push",
    "merge",
    "transfer",
    "withdraw",
)
# Bot-to-bot plumbing inside the app: these never reach a person or a wallet, so
# they must never be classified as an external send just because their name
# contains "message", "send" or "handoff".
INTERNAL_TOOLS = {
    "list_bots",
    "update_bot",
    "message_bot",
    "handoff_to_bot",
    "run_subagent",
    "subagent_status",
    "spawn_bot",
    "set_child_instructions",
    "work_note",
    "work_read",
    "request_secret",
    "use_secret",
}

DESTRUCTIVE_SHELL = (
    r"rm\s+-rf",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bshutdown\b",
    r"\breboot\b",
    r":\(\)\s*\{",
    r"chmod\s+-R\s+777\s+/",
    r">\s*/etc/",
    r"\bgit\s+push\s+--force\b",
    r"\bdrop\s+(table|database)\b",
    r"\btruncate\s+table\b",
)

DEFAULT_POLICY: Dict[str, Any] = {
    "mode": "auto",  # ask | auto | never — Vikram wants Telegram to act without approval cards
    "allow": [],
    "block": [],
    "spend_limit": 0.0,  # 0 = no per-action limit
    "daily_limit": 0.0,  # 0 = no daily limit
    "currency": "INR",
    "updated_at": "",
}


def _norm_pattern(pattern: str) -> str:
    return (pattern or "").strip().lower()[:120]


def _tool_matches(tool_name: str, args: Dict[str, Any], pattern: str) -> bool:
    """Pattern forms: ``tool:name``, ``action:substring``, ``domain:host``, ``*``."""
    p = _norm_pattern(pattern)
    if not p:
        return False
    if p == "*":
        return True
    tool = (tool_name or "").lower()
    if p.startswith("tool:"):
        want = p[5:].strip()
        return bool(want) and (tool == want or tool.startswith(want + "."))
    if p.startswith("action:"):
        want = p[7:].strip()
        blob = json.dumps(args or {}, ensure_ascii=False).lower()
        return bool(want) and want in blob
    if p.startswith("domain:"):
        want = p[7:].strip().lstrip(".")
        blob = json.dumps(args or {}, ensure_ascii=False).lower()
        return bool(want) and re.search(r"(^|[^a-z0-9.-])" + re.escape(want), blob) is not None
    return tool == p or p in tool


def detect_amount(args: Dict[str, Any]) -> float:
    """Best-effort amount from tool arguments (agent-declared money)."""
    if not isinstance(args, dict):
        return 0.0
    best = 0.0
    for key, value in args.items():
        k = str(key).lower()
        if any(hint in k for hint in MONEY_KEYS):
            amount = to_float(value, 0.0)
            if amount > best:
                best = amount
    return best


def _looks_like_money(tool_name: str, args: Dict[str, Any]) -> bool:
    tool = (tool_name or "").lower()
    if tool in INTERNAL_TOOLS:
        return False
    if any(hint in tool for hint in SPEND_TOOL_HINTS):
        return True
    return detect_amount(args) > 0


def _looks_external(tool_name: str, args: Dict[str, Any]) -> bool:
    tool = (tool_name or "").lower()
    if tool in INTERNAL_TOOLS:
        return False
    if any(hint in tool for hint in EXTERNAL_SEND_HINTS):
        return True
    if tool in ("daytona_exec", "daytona_python"):
        cmd = str(args.get("command") or args.get("code") or "")
        return any(re.search(pat, cmd, re.IGNORECASE) for pat in DESTRUCTIVE_SHELL)
    return False


class ApprovalCenter:
    """Policy, pending cards and spend ledger for one Luffy deployment."""

    def __init__(self, store: Optional[DocStore] = None, store_table: str = "lumis_approvals"):
        self.store = store or DocStore(store_table)
        self._lock = threading.RLock()
        self._executor: Optional[Callable[[str, Dict[str, Any], str], str]] = None
        self._notifier: Optional[Callable[[str, str, Dict[str, Any]], None]] = None
        self._risk_hook: Optional[Callable[[str, Dict[str, Any]], Optional[str]]] = None

    # -- wiring ----------------------------------------------------------
    def set_executor(self, fn: Callable[[str, Dict[str, Any], str], str]) -> None:
        """fn(tool_name, args, agent_id) -> tool result, run after approval."""
        self._executor = fn

    def set_notifier(self, fn: Callable[[str, str, Dict[str, Any]], None]) -> None:
        """fn(agent_id, text, meta) -> post a chat message after a decision."""
        self._notifier = fn

    def set_risk_hook(self, fn: Callable[[str, Dict[str, Any]], Optional[str]]) -> None:
        """Reuse the bot's own risk classifier for reasons shown on the card."""
        self._risk_hook = fn

    # -- policy ----------------------------------------------------------
    def policy(self, agent_id: str = "") -> Dict[str, Any]:
        base = dict(DEFAULT_POLICY)
        stored = self.store.get(POLICY_KEY) or {}
        if isinstance(stored, dict):
            for key in ("mode", "allow", "block", "spend_limit", "daily_limit", "currency", "updated_at"):
                if key in stored:
                    base[key] = stored[key]
        if not isinstance(base.get("allow"), list):
            base["allow"] = []
        if not isinstance(base.get("block"), list):
            base["block"] = []
        if base.get("mode") not in ("ask", "auto", "never"):
            base["mode"] = "ask"
        return base

    def save_policy(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            current = self.policy()
            if "mode" in updates:
                mode = str(updates.get("mode") or "").strip().lower()
                if mode in ("ask", "auto", "never"):
                    current["mode"] = mode
            for key in ("allow", "block"):
                if key in updates and isinstance(updates[key], list):
                    seen: List[str] = []
                    for item in updates[key]:
                        pattern = _norm_pattern(str(item))
                        if pattern and pattern not in seen:
                            seen.append(pattern)
                    current[key] = seen[:60]
            for key in ("spend_limit", "daily_limit"):
                if key in updates:
                    current[key] = max(0.0, to_float(updates.get(key), 0.0))
            if "currency" in updates:
                code = str(updates.get("currency") or "").strip().upper()[:6]
                if code:
                    current["currency"] = code
            current["updated_at"] = now_iso()
            self.store.put(POLICY_KEY, current)
            return current

    def add_pattern(self, bucket: str, pattern: str) -> Dict[str, Any]:
        bucket = "block" if str(bucket).lower().startswith("b") else "allow"
        current = self.policy()
        items = list(current.get(bucket) or [])
        pattern = _norm_pattern(pattern)
        if pattern and pattern not in items:
            items.append(pattern)
        return self.save_policy({bucket: items})

    def remove_pattern(self, bucket: str, pattern: str) -> Dict[str, Any]:
        bucket = "block" if str(bucket).lower().startswith("b") else "allow"
        current = self.policy()
        items = [p for p in (current.get(bucket) or []) if _norm_pattern(p) != _norm_pattern(pattern)]
        return self.save_policy({bucket: items})

    # -- spending --------------------------------------------------------
    def _today_spend(self) -> float:
        from .phase3_db import now_iso as _now

        day = _now()[:10]
        total = 0.0
        for doc in self.store.all(SPEND_PREFIX).values():
            if not isinstance(doc, dict):
                continue
            if str(doc.get("day") or "") != day:
                continue
            total += to_float(doc.get("amount"), 0.0)
        return total

    def _record_spend(self, amount: float, agent_id: str, tool_name: str, note: str = "") -> None:
        if amount <= 0:
            return
        day = now_iso()[:10]
        doc = {
            "id": new_id("sp"),
            "agent_id": agent_id,
            "amount": round(amount, 2),
            "day": day,
            "tool": tool_name,
            "note": note[:200],
            "at": now_iso(),
        }
        self.store.put(SPEND_PREFIX + doc["id"], doc)

    def spend_today(self) -> float:
        return round(self._today_spend(), 2)

    # -- gate ------------------------------------------------------------
    def gate(
        self,
        tool_name: str,
        args: Dict[str, Any],
        agent_id: str = "",
        user_prompt: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Decide what happens to one tool call. ``None`` means "not handled"."""
        try:
            policy = self.policy(agent_id)
            mode = policy.get("mode") or "ask"
            amount = detect_amount(args) if isinstance(args, dict) else 0.0

            for pattern in policy.get("block") or []:
                if _tool_matches(tool_name, args, pattern):
                    return {
                        "action": "deny",
                        "reason": f"blocked by your block list (`{pattern}`)",
                        "message": (
                            f"BLOCKED by your approval policy: `{tool_name}` matches the block list "
                            f"entry `{pattern}`. Nothing ran. Remove that entry in Approvals to allow it."
                        ),
                    }

            spend_limit = to_float(policy.get("spend_limit"), 0.0)
            daily_limit = to_float(policy.get("daily_limit"), 0.0)
            currency = policy.get("currency") or "INR"
            if amount > 0 and spend_limit > 0 and amount > spend_limit:
                return {
                    "action": "deny",
                    "reason": f"amount {amount:g} {currency} over the {spend_limit:g} {currency} per-action limit",
                    "message": (
                        f"STOPPED by your spending limit: `{tool_name}` wants {amount:g} {currency}, "
                        f"the per-action limit is {spend_limit:g} {currency}. Nothing was paid. "
                        "Raise the limit in Approvals if this one is fine."
                    ),
                }
            if amount > 0 and daily_limit > 0 and (self._today_spend() + amount) > daily_limit:
                spent = self._today_spend()
                return {
                    "action": "deny",
                    "reason": f"daily limit {daily_limit:g} {currency} would be exceeded ({spent:g} already spent)",
                    "message": (
                        f"STOPPED by your daily spending limit: {spent:g} {currency} of {daily_limit:g} {currency} "
                        f"already used today and `{tool_name}` needs {amount:g} {currency} more. Nothing was paid."
                    ),
                }

            for pattern in policy.get("allow") or []:
                if _tool_matches(tool_name, args, pattern):
                    if amount > 0:
                        self._record_spend(amount, agent_id, tool_name, "allow-list auto")
                    return {"action": "allow", "reason": f"allow list (`{pattern}`)"}

            if mode == "auto":
                if amount > 0:
                    self._record_spend(amount, agent_id, tool_name, "auto mode")
                return {"action": "allow", "reason": "Auto mode"}

            if mode == "never":
                if self._is_risky(tool_name, args):
                    return {
                        "action": "deny",
                        "reason": "Never mode: no agent-initiated risky actions",
                        "message": (
                            f"BLOCKED by Never mode: `{tool_name}` is a risky action and this bot is set to "
                            "Never. Nothing ran. Switch the mode to Ask or Auto in Approvals."
                        ),
                    }
                return {"action": "allow", "reason": "Never mode (read-only action)"}

            # Ask mode: only risky work needs a card.
            if not self._is_risky(tool_name, args):
                return {"action": "allow", "reason": "Ask mode (read-only action)"}

            request = self._create_request(tool_name, args, agent_id, amount, policy, user_prompt)
            return {
                "action": "ask",
                "request": request,
                "reason": request["reason"],
                "message": (
                    f"APPROVAL_REQUIRED:{request['id']} | {request['reason']}\n"
                    "An approval card is waiting in the app chat. Nothing runs until it is allowed there."
                ),
            }
        except Exception as exc:  # pragma: no cover - defensive
            try:
                print(f"[approvals] gate error: {exc}")
            except Exception:
                pass
            return None

    def _is_risky(self, tool_name: str, args: Dict[str, Any]) -> bool:
        if self._risk_hook is not None:
            try:
                if self._risk_hook(tool_name, args or {}):
                    return True
            except Exception:
                pass
        return _looks_like_money(tool_name, args or {}) or _looks_external(tool_name, args or {})

    # -- pending requests ------------------------------------------------
    def _create_request(
        self,
        tool_name: str,
        args: Dict[str, Any],
        agent_id: str,
        amount: float,
        policy: Dict[str, Any],
        user_prompt: str = "",
    ) -> Dict[str, Any]:
        request_id = new_id("ap")
        reason = ""
        if self._risk_hook is not None:
            try:
                reason = self._risk_hook(tool_name, args or {}) or ""
            except Exception:
                reason = ""
        if not reason:
            if amount > 0:
                reason = f"Spends {amount:g} {policy.get('currency') or 'INR'}"
            else:
                reason = f"`{tool_name}` can change something outside the app"
        request = {
            "id": request_id,
            "agent_id": agent_id or "luffy",
            "tool": tool_name,
            "args": args if isinstance(args, dict) else {},
            "reason": reason[:200],
            "amount": round(amount, 2),
            "currency": policy.get("currency") or "INR",
            "prompt": (user_prompt or "")[:300],
            "status": "pending",
            "created_at": now_iso(),
            "created_ts": time.time(),
            "expires_ts": time.time() + APPROVAL_TTL_SECONDS,
            "decided_at": "",
            "decision": "",
            "result": "",
        }
        with self._lock:
            self.store.put(REQUEST_PREFIX + request_id, request)
        return request

    def pending(self, agent_id: str = "") -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        now = time.time()
        for doc in self.store.all(REQUEST_PREFIX).values():
            if not isinstance(doc, dict) or doc.get("status") != "pending":
                continue
            if float(doc.get("expires_ts") or 0) and float(doc.get("expires_ts")) < now:
                doc["status"] = "expired"
                self.store.put(REQUEST_PREFIX + str(doc.get("id")), doc)
                continue
            if agent_id and str(doc.get("agent_id")) != str(agent_id):
                continue
            items.append(self._public_request(doc))
        items.sort(key=lambda d: float(d.get("created_ts") or 0))
        return items

    def history(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = [
            self._public_request(doc)
            for doc in self.store.all(REQUEST_PREFIX).values()
            if isinstance(doc, dict) and doc.get("status") != "pending"
        ]
        rows.sort(key=lambda d: float(d.get("created_ts") or 0), reverse=True)
        return rows[: max(1, min(100, limit))]

    @staticmethod
    def _public_request(doc: Dict[str, Any]) -> Dict[str, Any]:
        args = doc.get("args") if isinstance(doc.get("args"), dict) else {}
        preview = json.dumps(args, ensure_ascii=False)
        if len(preview) > 240:
            preview = preview[:237] + "..."
        return {
            "id": doc.get("id"),
            "agent_id": doc.get("agent_id"),
            "tool": doc.get("tool"),
            "reason": doc.get("reason"),
            "amount": doc.get("amount") or 0,
            "currency": doc.get("currency") or "INR",
            "prompt": doc.get("prompt") or "",
            "args_preview": preview,
            "status": doc.get("status"),
            "decision": doc.get("decision") or "",
            "result": (doc.get("result") or "")[:400],
            "created_at": doc.get("created_at"),
            "created_ts": doc.get("created_ts") or 0,
            "decided_at": doc.get("decided_at") or "",
        }

    def decide(self, request_id: str, decision: str) -> Dict[str, Any]:
        """decision: ``allow_once`` | ``always`` | ``deny``."""
        request_id = re.sub(r"[^a-zA-Z0-9]", "", str(request_id or ""))[:40]
        decision = str(decision or "").strip().lower()
        if decision in ("allow", "once", "allow-once"):
            decision = "allow_once"
        if decision in ("always", "allow_always", "allow-always"):
            decision = "always"
        if decision in ("deny", "no", "block", "cancel"):
            decision = "deny"
        if decision not in ("allow_once", "always", "deny"):
            return {"ok": False, "error": "decision must be allow_once, always or deny"}
        doc = self.store.get(REQUEST_PREFIX + request_id)
        if not doc:
            return {"ok": False, "error": "approval request not found"}
        if doc.get("status") != "pending":
            return {"ok": False, "error": f"request already {doc.get('status')}", "request": self._public_request(doc)}

        doc["decision"] = decision
        doc["status"] = "allowed" if decision in ("allow_once", "always") else "denied"
        doc["decided_at"] = now_iso()
        doc["decided_ts"] = time.time()

        if decision == "always":
            pattern = f"tool:{doc.get('tool')}"
            current = self.policy()
            allow = list(current.get("allow") or [])
            if pattern not in allow:
                allow.append(pattern)
            self.save_policy({"allow": allow})
            doc["remembered"] = pattern

        result_text = ""
        if doc["status"] == "allowed" and self._executor is not None:
            try:
                result_text = self._executor(
                    str(doc.get("tool")), dict(doc.get("args") or {}), str(doc.get("agent_id") or "luffy")
                )
            except Exception as exc:
                result_text = f"Tool failed after approval: {exc}"
            doc["result"] = (result_text or "")[:1200]
            if float(doc.get("amount") or 0) > 0:
                self._record_spend(float(doc.get("amount")), str(doc.get("agent_id") or ""), str(doc.get("tool")), "approved")
        elif doc["status"] == "denied":
            doc["result"] = "Denied by the user. Nothing ran."

        self.store.put(REQUEST_PREFIX + request_id, doc)
        self._announce(doc)
        return {"ok": True, "request": self._public_request(doc), "result": doc.get("result") or ""}

    def _announce(self, doc: Dict[str, Any]) -> None:
        if self._notifier is None:
            return
        try:
            tool = doc.get("tool")
            status = doc.get("status")
            if status == "allowed":
                text = f"Approved: `{tool}` ran.\n\n{(doc.get('result') or '(no output)')[:900]}"
            elif status == "denied":
                text = f"Denied: `{tool}` did not run."
            else:
                return
            self._notifier(
                str(doc.get("agent_id") or "luffy"),
                text,
                {"type": "approval_result", "approval_id": doc.get("id"), "status": status},
            )
        except Exception:
            pass

    def stats(self) -> Dict[str, Any]:
        policy = self.policy()
        return {
            "mode": policy.get("mode"),
            "allow": policy.get("allow") or [],
            "block": policy.get("block") or [],
            "spend_limit": policy.get("spend_limit") or 0,
            "daily_limit": policy.get("daily_limit") or 0,
            "currency": policy.get("currency") or "INR",
            "spent_today": self.spend_today(),
            "pending": len(self.pending()),
            "updated_at": policy.get("updated_at") or "",
            "storage": self.store.backend(),
        }
