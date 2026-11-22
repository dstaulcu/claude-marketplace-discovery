"""Metadata enrichment: read small files from inside each plugin's folder -- never clone or download code.

Per plugin (relative-path sources only) we read through GraphQL, pinned to the marketplace's recorded commit:
  <plugin>/.claude-plugin/plugin.json   -> declared metadata
  <plugin>/.mcp.json                    -> MCP servers (names, transport, command, url host)
  <plugin>/skills|commands|agents       -> directory listings (component names)
  <plugin>/skills/<name>/SKILL.md       -> frontmatter name/description + a short excerpt
Everything fetched is third-party text: stored as data only, size-capped, never executed.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .progress import eta_text, fmt_dur

STORE = "enrich.jsonl"
REPO_PER_QUERY = 6
PLUGINS_PER_QUERY = 30
BLOBS_PER_QUERY = 120
MAX_SKILLS = 25
MAX_NAMES = 60
DESC_CAP = 600
EXCERPT_CAP = 600


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def plugin_base(p: dict) -> str | None:
    """Folder of a relative-source plugin inside its repo ('' = repo root), or None if not resolvable."""
    if p.get("source_kind") != "relative":
        return None
    t = str(p.get("source_target") or "./").strip()
    t = t[2:] if t.startswith("./") else t
    t = t.strip("/")
    if any(part in ("..", "") for part in (t.split("/") if t else [])) or "\\" in t:
        return None
    return t


def _join(base: str, rest: str) -> str:
    return f"{base}/{rest}" if base else rest


def select(marketplaces: list[dict], top: int, match: list[str], max_plugins: int) -> tuple[dict, dict]:
    """Return ({marketplace_id: [plugin entries to enrich]}, stats). Top-N marketplaces by stars take all
    their relative plugins; other marketplaces contribute only plugins whose name/description/keywords match."""
    rx = re.compile("|".join(match), re.I) if match else None
    chosen: dict[str, tuple[dict, list]] = {}
    skipped_external = 0
    for rank, m in enumerate(marketplaces):
        whole = rank < top
        picks = []
        for p in m["plugins"]:
            if plugin_base(p) is None:
                skipped_external += 1 if whole else 0
                continue
            if whole or (rx and rx.search(" ".join([p.get("name") or "", p.get("description") or "",
                                                     " ".join(p.get("keywords") or [])]))):
                picks.append(p)
        if picks:
            chosen[m["id"]] = (m, picks[:max_plugins])
    return chosen, {"marketplaces": len(chosen), "plugins": sum(len(v[1]) for v in chosen.values()),
                    "skipped_external_in_top": skipped_external}


def load_store(path: Path, max_age_hours: float) -> dict[str, dict]:
    recs: dict[str, dict] = {}
    if not path.exists() or max_age_hours <= 0:
        return recs
    cutoff = time.time() - max_age_hours * 3600
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            at = datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except (ValueError, KeyError):
            continue
        if r.get("status") in ("ok", "gone") and at >= cutoff:
            recs[r["mid"]] = r
        else:
            recs.pop(r.get("mid"), None)
    return recs


# --------------------------------------------------------------------------- parsing (pure functions)
def parse_plugin_json(text: str | None) -> dict | None:
    if not text:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return {"parse_error": True}
    if not isinstance(d, dict):
        return {"parse_error": True}
    author = d.get("author")
    mcp = d.get("mcpServers")
    return {
        "name": _s(d.get("name"), 120), "description": _s(d.get("description"), DESC_CAP), "version": _s(d.get("version"), 40),
        "author": _s(author.get("name") if isinstance(author, dict) else author, 120),
        "license": _s(d.get("license"), 60), "homepage": _s(d.get("homepage"), 300),
        "keywords": [_s(k, 60) for k in (d.get("keywords") or [])[:30] if isinstance(k, str)] if isinstance(d.get("keywords"), list) else [],
        "declares": sorted(k for k in ("hooks", "mcpServers", "skills", "commands", "agents", "lspServers", "outputStyles") if k in d),
        "mcp_inline": sorted(mcp)[:MAX_NAMES] if isinstance(mcp, dict) else None,
    }


def _s(v, cap: int):
    return v[:cap] if isinstance(v, str) else None


def parse_mcp_json(text: str | None) -> list[dict] | None:
    """MCP servers as {name, transport, command, host}. Arguments and env are deliberately not stored."""
    if not text:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    servers = d.get("mcpServers") if isinstance(d.get("mcpServers"), dict) else d
    out = []
    for name, cfg in list(servers.items())[:MAX_NAMES]:
        if not isinstance(cfg, dict):
            continue
        url = cfg.get("url") if isinstance(cfg.get("url"), str) else None
        cmd = cfg.get("command") if isinstance(cfg.get("command"), str) else None
        out.append({"name": _s(name, 80), "transport": _s(cfg.get("type"), 20) or ("stdio" if cmd else ("http" if url else None)),
                    "command": _s(cmd.split("/")[-1].split("\\")[-1] if cmd else None, 60),
                    "host": urlparse(url).hostname if url else None})
    return out


def parse_skill_md(text: str | None) -> dict | None:
    if not text:
        return None
    fm, body = {}, text
    m = re.match(r"\A﻿?---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|\Z)", text, re.S)
    if m:
        body = text[m.end():]
        try:
            loaded = yaml.safe_load(m.group(1))
            fm = loaded if isinstance(loaded, dict) else {}
        except yaml.YAMLError:
            fm = {k: v.strip().strip("'\"") for k, v in re.findall(r"^(name|description):\s*(.+)$", m.group(1), re.M)}
    desc = fm.get("description")
    return {"name": _s(fm.get("name"), 120), "description": _s(desc if isinstance(desc, str) else None, DESC_CAP),
            "excerpt": re.sub(r"\s+", " ", body).strip()[:EXCERPT_CAP], "bytes": len(text.encode("utf-8", "ignore"))}


def names_from_tree(node: dict | None, strip_md: bool = False) -> list[dict] | None:
    if not node or "entries" not in node:
        return None
    out = []
    for e in node["entries"][:MAX_NAMES * 4]:
        n = e.get("name") or ""
        out.append({"name": n[:-3] if strip_md and n.endswith(".md") else n, "type": e.get("type")})
    return out


# --------------------------------------------------------------------------- GraphQL
BLOB = "... on Blob { text isTruncated }"
TREE = "... on Tree { entries { name type } }"


def _run(provider, repos: list[tuple[str, str, list]], kinds: dict) -> dict:
    """repos: [(full_name, sha, [(alias, path)])]; kinds: alias-> BLOB|TREE fragment. Returns {full_name: {alias: node}}
    or {full_name: None} for a repo that wasn't found. Raises GqlTransient only after retries; callers split."""
    decl, body, variables = [], [], {}
    for i, (full, sha, objs) in enumerate(repos):
        o, n = full.split("/")
        variables[f"o{i}"], variables[f"n{i}"] = o, n
        decl.append(f"$o{i}: String!, $n{i}: String!")
        fields = []
        for j, (alias, path) in enumerate(objs):
            variables[f"x{i}_{j}"] = f"{sha or 'HEAD'}:{path}"
            decl.append(f"$x{i}_{j}: String!")
            fields.append(f"a{j}: object(expression: $x{i}_{j}) {{ {kinds[alias]} }}")
        body.append(f"r{i}: repository(owner: $o{i}, name: $n{i}) {{ nameWithOwner {' '.join(fields)} }}")
    query = f"query({', '.join(decl)}) {{ rateLimit {{ cost remaining resetAt }} {' '.join(body)} }}"
    data, _errors = provider.gql(query, variables)
    out = {}
    for i, (full, _sha, objs) in enumerate(repos):
        node = data.get(f"r{i}")
        out[full] = None if not node else {alias: node.get(f"a{j}") for j, (alias, _p) in enumerate(objs)}
    return out


def _run_split(provider, repos, kinds, log) -> dict:
    from .providers.github import GqlTransient
    try:
        return _run(provider, repos, kinds)
    except GqlTransient as e:
        if len(repos) == 1:
            return {repos[0][0]: "unresolved"}
        log(f"[enrich] splitting {len(repos)} repos after: {e}")
        mid = len(repos) // 2
        return {**_run_split(provider, repos[:mid], kinds, log), **_run_split(provider, repos[mid:], kinds, log)}


def enrich_batch(provider, items: list[tuple[dict, list]], log=lambda s: None) -> list[dict]:
    """items: [(marketplace entry, [plugin entries])] -> one record per marketplace."""
    stage1, kinds = [], {}
    for m, plugins in items:
        sha, objs = m.get("head_sha"), []
        for j, p in enumerate(plugins):
            base = plugin_base(p)
            for tag, rel, frag in (("pj", ".claude-plugin/plugin.json", BLOB), ("mcp", ".mcp.json", BLOB),
                                   ("sk", "skills", TREE), ("cm", "commands", TREE), ("ag", "agents", TREE)):
                alias = f"{tag}:{j}"
                objs.append((alias, _join(base, rel)))
                kinds[alias] = frag
        stage1.append((m["repo_full_name"], sha, objs))
    # Different repos share alias names -> kinds is keyed by alias, which is the same shape everywhere. Fine.
    res1 = _run_split(provider, stage1, kinds, log)

    # stage 2: SKILL.md for every skill directory that stage 1 listed
    stage2, skill_dirs = [], {}
    for m, plugins in items:
        r = res1.get(m["repo_full_name"])
        if not isinstance(r, dict):
            continue
        objs = []
        for j, p in enumerate(plugins):
            tree = names_from_tree((r.get(f"sk:{j}") or None))
            dirs = [e["name"] for e in (tree or []) if e["type"] == "tree"][:MAX_SKILLS]
            skill_dirs[(m["id"], j)] = dirs
            for d in dirs:
                alias = f"md:{j}:{d}"
                objs.append((alias, _join(plugin_base(p), f"skills/{d}/SKILL.md")))
                kinds[alias] = BLOB
        for k in range(0, len(objs), BLOBS_PER_QUERY):
            stage2.append((m["repo_full_name"], m.get("head_sha"), objs[k:k + BLOBS_PER_QUERY]))
    res2: dict[str, dict] = {}
    for full, sha, objs in stage2:
        part = _run_split(provider, [(full, sha, objs)], kinds, log).get(full)
        if isinstance(part, dict):
            res2.setdefault(full, {}).update(part)

    records = []
    for m, plugins in items:
        full = m["repo_full_name"]
        r = res1.get(full)
        if r == "unresolved":
            records.append({"mid": m["id"], "repo": full, "at": _now(), "status": "unresolved", "plugins": []})
            continue
        if r is None:
            records.append({"mid": m["id"], "repo": full, "at": _now(), "status": "gone", "plugins": []})
            continue
        out = []
        for j, p in enumerate(plugins):
            pj = parse_plugin_json((r.get(f"pj:{j}") or {}).get("text"))
            skills = []
            for d in skill_dirs.get((m["id"], j), []):
                parsed = parse_skill_md(((res2.get(full) or {}).get(f"md:{j}:{d}") or {}).get("text"))
                skills.append({"dir": d, **(parsed or {"missing": True})})
            out.append({
                "name": p["name"], "base": plugin_base(p), "plugin_json": pj,
                "mcp_servers": parse_mcp_json((r.get(f"mcp:{j}") or {}).get("text")),
                "skills": skills, "skill_dirs_total": len([e for e in (names_from_tree(r.get(f"sk:{j}")) or []) if e["type"] == "tree"]),
                "commands": [e["name"] for e in (names_from_tree(r.get(f"cm:{j}"), True) or []) if e["type"] == "blob"][:MAX_NAMES],
                "agents": [e["name"] for e in (names_from_tree(r.get(f"ag:{j}"), True) or []) if e["type"] == "blob"][:MAX_NAMES],
            })
        records.append({"mid": m["id"], "repo": full, "at": _now(), "status": "ok", "plugins": out})
    return records


def run_enrich(provider, marketplaces: list[dict], out: Path, *, top: int, match: list[str], max_plugins: int,
               resume_hours: float, verbose: bool) -> dict:
    chosen, sel = select(marketplaces, top, match, max_plugins)
    store_path = out / STORE
    store = load_store(store_path, resume_hours)
    todo = [v for k, v in chosen.items() if k not in store]
    stats = {**sel, "reused": len(chosen) - len(todo), "ok": 0, "gone": 0, "unresolved": 0, "plugins_enriched": 0}
    t0 = time.monotonic()
    log = (lambda s: print(s, file=sys.stderr)) if verbose else (lambda s: None)
    i = 0
    while i < len(todo):
        batch, n = [], 0
        while i < len(todo) and len(batch) < REPO_PER_QUERY and (n == 0 or n + len(todo[i][1]) <= PLUGINS_PER_QUERY):
            batch.append(todo[i])
            n += len(todo[i][1])
            i += 1
        recs = enrich_batch(provider, batch, log)
        with store_path.open("a", encoding="utf-8", newline="\n") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        for r in recs:
            stats[r["status"]] += 1
            stats["plugins_enriched"] += len(r["plugins"])
        if verbose:
            print(f"[enrich] {i}/{len(todo)} marketplaces | ok {stats['ok']} gone {stats['gone']} unresolved {stats['unresolved']} "
                  f"| plugins {stats['plugins_enriched']} | elapsed {fmt_dur(time.monotonic() - t0)} | "
                  f"{eta_text(time.monotonic() - t0, i, len(todo))}", file=sys.stderr)
    stats["elapsed_s"] = round(time.monotonic() - t0, 1)
    return stats
