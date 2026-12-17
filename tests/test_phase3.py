"""Phase 3 checks: approvals gate, vault masking/TOTP, API keys.

Run with:  python3 -m pytest tests/test_phase3.py -q   (or plain python3)
The stores are pointed at a throwaway SQLite file so the real vault is untouched.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TMP = tempfile.mkdtemp(prefix="lumis-p3-")
os.environ.setdefault("LUMIS_STATE_DB", os.path.join(_TMP, "state.db"))
os.environ.setdefault("DASHBOARD_KEY", "test-key")

from lumis_core.approvals import ApprovalCenter  # noqa: E402
from lumis_core.secret_vault import SecretVault, totp_code  # noqa: E402
from lumis_core.api_keys import ApiKeyStore  # noqa: E402


def _center():
    center = ApprovalCenter()
    center.calls = []
    center.set_executor(lambda tool, args, agent: center.calls.append((tool, args, agent)) or "ran")
    center.set_risk_hook(lambda tool, args: "external send" if tool in ("composio_execute", "send_email") else None)
    center.save_policy({"mode": "ask", "allow": [], "block": [], "spend_limit": 0, "daily_limit": 0})
    for leftover in center.pending():
        center.decide(leftover["id"], "deny")
    return center


def test_ask_mode_parks_a_risky_call():
    center = _center()
    verdict = center.gate("send_email", {"to": "a@b.com"}, "luffy")
    assert verdict["action"] == "ask"
    pending = center.pending("luffy")
    assert len(pending) == 1
    assert pending[0]["tool"] == "send_email"
    assert center.calls == []


def test_allow_once_runs_and_records():
    center = _center()
    verdict = center.gate("send_email", {"to": "a@b.com"}, "luffy")
    request_id = verdict["request"]["id"]
    result = center.decide(request_id, "allow_once")
    assert result["ok"]
    assert center.calls and center.calls[0][0] == "send_email"
    assert center.pending("luffy") == []


def test_always_adds_to_allow_list():
    center = _center()
    verdict = center.gate("send_email", {"to": "a@b.com"}, "luffy")
    center.decide(verdict["request"]["id"], "always")
    assert "tool:send_email" in center.policy()["allow"]
    second = center.gate("send_email", {"to": "c@d.com"}, "luffy")
    assert second["action"] == "allow"


def test_deny_does_not_run():
    center = _center()
    verdict = center.gate("send_email", {"to": "a@b.com"}, "luffy")
    center.decide(verdict["request"]["id"], "deny")
    assert center.calls == []
    assert center.pending("luffy") == []


def test_block_list_wins():
    center = _center()
    center.save_policy({"block": ["tool:composio_execute"]})
    verdict = center.gate("composio_execute", {"action_name": "GMAIL_SEND"}, "luffy")
    assert verdict["action"] == "deny"


def test_spending_limit_stops_the_call():
    center = _center()
    center.save_policy({"spend_limit": 500})
    verdict = center.gate("buy_domain", {"amount": 1200}, "luffy")
    assert verdict["action"] == "deny"
    assert "spending limit" in verdict["message"].lower()


def test_daily_limit_uses_todays_ledger():
    center = _center()
    center.save_policy({"daily_limit": 1000})
    center._record_spend(800, "luffy", "buy_domain")
    verdict = center.gate("buy_domain", {"amount": 400}, "luffy")
    assert verdict["action"] == "deny"
    assert "daily" in verdict["message"].lower()


def test_auto_mode_allows_reads_and_spend_within_limit():
    center = _center()
    center.save_policy({"mode": "auto", "spend_limit": 900})
    assert center.gate("web_search", {"query": "x"}, "luffy")["action"] == "allow"
    assert center.gate("buy_domain", {"amount": 500}, "luffy")["action"] == "allow"
    assert center.spend_today() == 500


def test_never_mode_blocks_risky_only():
    center = _center()
    center.save_policy({"mode": "never"})
    assert center.gate("send_email", {"to": "a@b.com"}, "luffy")["action"] == "deny"
    assert center.gate("web_search", {"query": "x"}, "luffy")["action"] == "allow"


def test_vault_masks_everything():
    vault = SecretVault()
    entry = vault.save_entry("GROQ_API_KEY", "api_key", {"value": "gsk_abcdefghijklmnop"})
    view = vault.masked(entry)
    blob = str(view)
    assert "gsk_abcdefghijklmnop" not in blob
    assert view["preview"]["value"].endswith("mnop")
    assert vault.get_secret("GROQ_API_KEY") == "gsk_abcdefghijklmnop"


def test_vault_per_bot_access():
    vault = SecretVault()
    entry = vault.save_entry("Scout token", "api_key", {"value": "tok-123456789"}, allowed_bots=["scout"])
    assert vault.can_use(entry["id"], "scout")["ok"]
    assert not vault.can_use(entry["id"], "luffy")["ok"]
    assert vault.use(entry["id"], "luffy").get("ok") is False


def test_vault_secret_request_never_returns_plaintext():
    vault = SecretVault()
    request = vault.request_secret("OpenAI key", "api_key", "for the writer bot", agent_id="luffy")
    resolved = vault.resolve_request(request["id"], {"value": "sk-live-abcdef123456"})
    assert resolved["ok"]
    assert "sk-live-abcdef123456" not in str(resolved)
    assert vault.get_secret("OpenAI key") == "sk-live-abcdef123456"


def test_totp_matches_rfc6238_vector():
    # RFC 6238 appendix B: ASCII "12345678901234567890" at T=59 -> 94287082 (8 digits).
    base32_seed = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp_code(base32_seed, digits=8, at=59) == "94287082"
    assert totp_code(base32_seed, digits=6, at=1111111109) == "081804"


def test_api_keys_hash_and_revoke():
    keys = ApiKeyStore()
    created = keys.create("laptop")
    token = created["key"]
    assert token.startswith("lfy_sk_")
    assert keys.verify(token) is not None
    assert keys.verify("lfy_sk_deadbeef") is None
    listed = keys.list_keys()
    assert all("key" not in row for row in listed)
    keys.revoke(created["id"])
    assert keys.verify(token) is None


if __name__ == "__main__":
    failures = 0
    started = time.time()
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:  # pragma: no cover
            failures += 1
            print(f"ERROR {name}: {exc}")
    print(f"\n{failures} failure(s) in {time.time() - started:.2f}s")
    sys.exit(1 if failures else 0)
