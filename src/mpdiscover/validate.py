"""Structural validation of a Claude Code marketplace.json."""
from __future__ import annotations

from typing import Any


def validate_marketplace(doc: Any) -> list[str]:
    """Return a list of problems; empty means valid."""
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["root is not a JSON object"]
    if not isinstance(doc.get("name"), str) or not doc["name"].strip():
        errs.append("missing/invalid 'name'")
    owner = doc.get("owner")
    if not isinstance(owner, dict) or not isinstance(owner.get("name"), str):
        errs.append("missing/invalid 'owner.name'")
    plugins = doc.get("plugins")
    if not isinstance(plugins, list):
        errs.append("missing/invalid 'plugins' array")
        return errs
    for i, p in enumerate(plugins):
        if not isinstance(p, dict):
            errs.append(f"plugins[{i}] is not an object")
            continue
        if not isinstance(p.get("name"), str) or not p["name"].strip():
            errs.append(f"plugins[{i}] missing 'name'")
        if "source" not in p or not isinstance(p["source"], (str, dict)):
            errs.append(f"plugins[{i}] missing/invalid 'source'")
    return errs


COMPONENT_KEYS = ("commands", "agents", "skills", "hooks", "mcpServers", "lspServers")


def _str(v):
    return v if isinstance(v, str) and v.strip() else None


def _str_list(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def source_kind(source) -> tuple[str, str | None]:
    """('relative'|'github'|'url'|'git-subdir'|'other', target)."""
    if isinstance(source, str):
        return "relative", source
    if isinstance(source, dict):
        kind = source.get("source") if isinstance(source.get("source"), str) else "other"
        target = source.get("repo") or source.get("url")
        return kind, target if isinstance(target, str) else None
    return "other", None


def _components(p: dict) -> tuple[dict, list[dict]]:
    """Components declared INLINE in the marketplace entry. Absent key = unknown, not 'none'."""
    comps: dict = {}
    mcp: list[dict] = []
    for key in COMPONENT_KEYS:
        if key not in p:
            continue
        val = p[key]
        if isinstance(val, dict):
            comps[key] = {"count": len(val), "items": list(val)[:50]}
        elif isinstance(val, list):
            comps[key] = {"count": len(val), "items": [x if isinstance(x, str) else None for x in val][:50]}
        elif isinstance(val, str):
            comps[key] = {"ref": val}
        if key == "mcpServers" and isinstance(val, dict):
            for name, cfg in val.items():
                if isinstance(cfg, dict):
                    mcp.append({"name": name, "type": _str(cfg.get("type")), "command": _str(cfg.get("command")),
                                "args": _str_list(cfg.get("args"))[:6], "url": _str(cfg.get("url"))})
    return comps, mcp


def summarize_plugins(doc: dict) -> list[dict]:
    """Normalized plugin metadata taken ONLY from marketplace.json (no plugin contents fetched).

    `components`/`mcp_servers` reflect what the marketplace entry declares inline; for
    relative-source plugins the real contents live in the plugin directory and are unknown here
    (metadata_depth == 'marketplace-only').
    """
    out = []
    for p in doc.get("plugins", []):
        if not isinstance(p, dict) or not isinstance(p.get("name"), str):
            continue
        author = p.get("author")
        if isinstance(author, str):
            author = {"name": author}
        elif isinstance(author, dict):
            author = {k: author.get(k) for k in ("name", "email", "url") if isinstance(author.get(k), str)}
        else:
            author = None
        kind, target = source_kind(p.get("source"))
        comps, mcp = _components(p)
        out.append({
            "name": p["name"],
            "description": _str(p.get("description")),
            "version": _str(p.get("version")),
            "category": _str(p.get("category")),
            "source": p.get("source"),
            "source_kind": kind,
            "source_target": target,
            "author": author or None,
            "homepage": _str(p.get("homepage")),
            "repository": _str(p.get("repository")),
            "license": _str(p.get("license")),
            "keywords": sorted(set(_str_list(p.get("keywords")) + _str_list(p.get("tags")))),
            "strict": p.get("strict") if isinstance(p.get("strict"), bool) else None,
            "components": comps,
            "mcp_servers": mcp,
            "metadata_depth": "marketplace-only",
            "raw": p,
        })
    return out
