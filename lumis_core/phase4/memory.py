"""Persistent bot memory: one MEMORY.md per bot plus a shared pool.

Two scopes, one store:

* bot memory belongs to a single agent (`luffy`, `scout`, ...) and is the file
  rendered as that bot's MEMORY.md.
* shared memory is visible to every bot and is where cross-agent facts live
  (the boss's timezone, the tracker sheet id, the standing rules).

Entries are short factual lines, deduplicated on save so a repeated fact
refreshes its timestamp instead of piling up. Every entry keeps an id so it can
be forgotten precisely, and a source so an untrusted web page can never be
mistaken for something the user said.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Dict, Iterable, List, Optional

from . import store

KEY = "p4:memory:v1"
MAX_BOT_ENTRIES = 300
MAX_SHARED_ENTRIES = 400
VALID_SCOPES = ("bot", "shared")


def _empty() -> Dict[str, Any]:
    return {"bots": {}, "shared": [], "updated_at": store.iso_now()}


def _doc() -> Dict[str, Any]:
    doc = store.get(KEY, None)
    if not isinstance(doc, dict):
        return _empty()
    doc.setdefault("bots", {})
    doc.setdefault("shared", [])
    return doc


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _clean(text: str, limit: int = 600) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:limit]


def _new_id() -> str:
    return "mem-" + uuid.uuid4().hex[:10]


def bot_entries(bot_id: str) -> List[Dict[str, Any]]:
    return list(_doc()["bots"].get(bot_id, []))


def shared_entries() -> List[Dict[str, Any]]:
    return list(_doc()["shared"])


def entries(bot_id: str, include_shared: bool = True) -> List[Dict[str, Any]]:
    out = [dict(e, scope="bot") for e in bot_entries(bot_id)]
    if include_shared:
        out += [dict(e, scope="shared") for e in shared_entries()]
    out.sort(key=lambda e: e.get("created_at", ""), reverse=True)
    return out


def save(
    bot_id: str,
    text: str,
    scope: str = "bot",
    tags: Optional[Iterable[str]] = None,
    source: str = "chat",
) -> Dict[str, Any]:
    """Save one memory line; a duplicate refreshes the existing entry."""
    scope = scope if scope in VALID_SCOPES else "bot"
    clean = _clean(text)
    if not clean:
        return {"ok": False, "error": "empty memory text"}
    tag_list = [re.sub(r"[^a-z0-9_-]", "", str(t).lower())[:24] for t in (tags or []) if str(t).strip()][:6]
    now = store.iso_now()
    result: Dict[str, Any] = {}

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        bucket = doc["shared"] if scope == "shared" else doc["bots"].setdefault(bot_id, [])
        needle = _norm(clean)
        for entry in bucket:
            if _norm(entry.get("text", "")) == needle:
                entry["updated_at"] = now
                entry["source"] = source
                if tag_list:
                    entry["tags"] = sorted(set(entry.get("tags", [])) | set(tag_list))
                result.update(entry, ok=True, deduped=True)
                return doc
        entry = {
            "id": _new_id(),
            "text": clean,
            "tags": tag_list,
            "source": source,
            "created_at": now,
            "updated_at": now,
        }
        bucket.append(entry)
        cap = MAX_SHARED_ENTRIES if scope == "shared" else MAX_BOT_ENTRIES
        if len(bucket) > cap:
            del bucket[: len(bucket) - cap]
        doc["updated_at"] = now
        result.update(entry, ok=True, deduped=False)
        return doc

    store.update(KEY, _empty(), mutate)
    return result


def forget(
    bot_id: str,
    entry_id: str = "",
    query: str = "",
    scope: str = "any",
) -> Dict[str, Any]:
    """Delete one entry by id, or every entry matching a query."""
    removed: List[Dict[str, Any]] = []

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        buckets = []
        if scope in ("any", "bot"):
            buckets.append(("bot", doc["bots"].setdefault(bot_id, [])))
        if scope in ("any", "shared"):
            buckets.append(("shared", doc["shared"]))
        needle = _norm(query)
        for _, bucket in buckets:
            keep = []
            for entry in bucket:
                hit = (entry_id and entry.get("id") == entry_id) or (
                    needle and needle in _norm(entry.get("text", ""))
                )
                if hit:
                    removed.append(entry)
                else:
                    keep.append(entry)
            bucket[:] = keep
        if removed:
            doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": bool(removed), "removed": len(removed), "entries": removed}


def _score(entry: Dict[str, Any], tokens: List[str]) -> int:
    text = _norm(entry.get("text", ""))
    tags = " ".join(entry.get("tags", []))
    score = 0
    for token in tokens:
        if token in text:
            score += 3
        elif token in tags:
            score += 2
    if entry.get("scope") == "shared":
        score += 1  # shared facts usually apply everywhere
    return score


def recall(bot_id: str, query: str, limit: int = 8, include_shared: bool = True) -> List[Dict[str, Any]]:
    """Rank memories against a query; an empty query returns the newest ones."""
    pool = entries(bot_id, include_shared=include_shared)
    tokens = [t for t in re.split(r"[^a-z0-9]+", _norm(query)) if len(t) > 2][:12]
    if not tokens:
        return pool[:limit]
    ranked = []
    for entry in pool:
        score = _score(entry, tokens)
        if score:
            ranked.append((score, entry))
    ranked.sort(key=lambda pair: (pair[0], pair[1].get("updated_at", "")), reverse=True)
    return [entry for _, entry in ranked[:limit]]


def render_md(bot_id: str) -> str:
    """The bot's MEMORY.md, generated from the store."""
    mine = bot_entries(bot_id)
    shared = shared_entries()
    lines = [
        f"# MEMORY.md — {bot_id}",
        f"_updated {store.now_ist()} · {len(mine)} bot memories · {len(shared)} shared_",
        "",
        "## This bot",
    ]
    if mine:
        for entry in sorted(mine, key=lambda e: e.get("created_at", ""), reverse=True):
            stamp = str(entry.get("created_at", ""))[:10]
            lines.append(f"- [{stamp}] {entry.get('text', '')}")
    else:
        lines.append("- (nothing saved yet)")
    lines += ["", "## Shared across bots"]
    if shared:
        for entry in sorted(shared, key=lambda e: e.get("created_at", ""), reverse=True):
            stamp = str(entry.get("created_at", ""))[:10]
            lines.append(f"- [{stamp}] {entry.get('text', '')}")
    else:
        lines.append("- (nothing saved yet)")
    return "\n".join(lines) + "\n"


def context_block(bot_id: str, query: str = "", limit: int = 8) -> str:
    """A short memory block for the system prompt."""
    hits = recall(bot_id, query, limit=limit) if query else entries(bot_id)[:limit]
    if not hits:
        return ""
    lines = [f"## Memory for @{bot_id} (saved facts, newest first)"]
    for entry in hits:
        tag = "shared" if entry.get("scope") == "shared" else "bot"
        lines.append(f"- ({tag}) {entry.get('text', '')}")
    lines.append("Use p4_memory(op=save) to remember a standing fact and p4_memory(op=forget) to drop one.")
    return "\n".join(lines)


def bots_with_memory() -> List[str]:
    return sorted(_doc()["bots"].keys())


def stats() -> Dict[str, Any]:
    doc = _doc()
    return {
        "bots": {bot: len(items) for bot, items in doc["bots"].items()},
        "shared": len(doc["shared"]),
        "total": sum(len(v) for v in doc["bots"].values()) + len(doc["shared"]),
        "updated_at": doc.get("updated_at", ""),
    }
