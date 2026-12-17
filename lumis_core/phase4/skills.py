"""Reusable skill library behind /skill and the dashboard.

A skill is a short markdown SOP the agent can run again later: the lead finder
brief, the outreach checklist, the design taste rules. Skills saved here are
mirrored into brain/skills/<slug>.md, which the prompt builder already loads, so
the agent sees them without any extra plumbing.

The library also lists the markdown files that were already in brain/skills, so
old hand-written skills appear next to new ones and can be read or run.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import ctx, store

KEY = "p4:skills:v1"


def _empty() -> Dict[str, Any]:
    return {"items": {}, "updated_at": store.iso_now()}


def _doc() -> Dict[str, Any]:
    doc = store.get(KEY, None)
    if not isinstance(doc, dict):
        return _empty()
    doc.setdefault("items", {})
    return doc


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "_", (name or "").strip().lower()).strip("_")[:40]


def _brain_skills() -> List[Dict[str, Any]]:
    names = ctx.call("brain_list", "brain/skills", default=[]) or []
    out = []
    for name in names:
        if not str(name).endswith(".md"):
            continue
        slug = str(name)[:-3]
        body = ctx.call("brain_read", f"brain/skills/{name}", "", default="") or ""
        first = ""
        for line in body.splitlines():
            line = line.strip().lstrip("#").strip()
            if line:
                first = line[:140]
                break
        out.append(
            {
                "slug": slug,
                "title": slug.replace("_", " ").title(),
                "description": first,
                "tags": ["brain"],
                "source": "brain",
                "chars": len(body),
                "runs": 0,
                "last_run_at": "",
            }
        )
    return out


def list_skills() -> List[Dict[str, Any]]:
    stored = _doc()["items"]
    merged: Dict[str, Dict[str, Any]] = {item["slug"]: item for item in _brain_skills()}
    for slug, item in stored.items():
        entry = dict(item)
        entry["source"] = "library"
        merged[slug] = entry
    return sorted(merged.values(), key=lambda s: (s.get("source") != "library", s.get("title", "")))


def get_skill(slug: str) -> Optional[Dict[str, Any]]:
    slug = slugify(slug)
    item = _doc()["items"].get(slug)
    if item:
        return dict(item, body=_body(item), source="library")
    body = ctx.call("brain_read", f"brain/skills/{slug}.md", "", default="") or ""
    if body:
        return {"slug": slug, "title": slug.replace("_", " ").title(), "body": body, "source": "brain"}
    return None


def _body(item: Dict[str, Any]) -> str:
    body = item.get("body", "")
    if body:
        return body
    return ctx.call("brain_read", f"brain/skills/{item.get('slug')}.md", "", default="") or ""


def save_skill(title: str, body: str, tags: Optional[List[str]] = None, description: str = "") -> Dict[str, Any]:
    slug = slugify(title)
    if not slug:
        return {"ok": False, "error": "title required"}
    body = (body or "").strip()
    if not body:
        return {"ok": False, "error": "body required"}
    tags = [re.sub(r"[^a-z0-9_-]", "", str(t).lower())[:20] for t in (tags or []) if str(t).strip()][:6]
    result: Dict[str, Any] = {}

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        existing = doc["items"].get(slug, {})
        entry = {
            "slug": slug,
            "title": str(title).strip()[:80],
            "description": (description or body.splitlines()[0])[:180],
            "body": body[:12000],
            "tags": tags,
            "runs": int(existing.get("runs") or 0),
            "last_run_at": existing.get("last_run_at", ""),
            "created_at": existing.get("created_at", store.iso_now()),
            "updated_at": store.iso_now(),
        }
        doc["items"][slug] = entry
        doc["updated_at"] = store.iso_now()
        result.update(entry)
        return doc

    store.update(KEY, _empty(), mutate)
    mirrored = ctx.call("brain_write", f"brain/skills/{slug}.md", f"# Skill: {title}\n\n{body}\n", f"skill: {slug}", default=False)
    return {"ok": True, "skill": result, "mirrored_to_brain": bool(mirrored)}


def delete_skill(slug: str) -> Dict[str, Any]:
    slug = slugify(slug)

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        doc["items"].pop(slug, None)
        doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": True, "deleted": slug}


def run_skill(slug: str, args: str, chat_id: str, bot_id: str = "luffy", test: bool = False) -> Dict[str, Any]:
    skill = get_skill(slug)
    if not skill:
        return {"ok": False, "error": f"skill '{slug}' not found"}
    body = skill.get("body", "")
    prompt = (
        f"Run this saved skill now.\n\n"
        f"# Skill: {skill.get('title', slug)}\n{body}\n\n"
        f"## Task for this run\n{args.strip() or 'Run the skill on the current context and report the result.'}\n"
    )
    if test:
        prompt = "[TEST RUN — do not send external messages]\n\n" + prompt
    output = ctx.call("run_agent_turn", chat_id, prompt, 6, default="") or ""

    def mutate(doc: Dict[str, Any]) -> Dict[str, Any]:
        entry = doc["items"].get(slug)
        if entry:
            entry["runs"] = int(entry.get("runs") or 0) + 1
            entry["last_run_at"] = store.iso_now()
            doc["updated_at"] = store.iso_now()
        return doc

    store.update(KEY, _empty(), mutate)
    return {"ok": True, "skill": slug, "output": output}


def stats() -> Dict[str, Any]:
    items = list_skills()
    return {
        "total": len(items),
        "library": sum(1 for i in items if i.get("source") == "library"),
        "brain": sum(1 for i in items if i.get("source") == "brain"),
    }
