from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from . import crawl as crawl_mod
from . import seen as seen_mod
from .cache import CandidateCache
from .progress import eta_text, fmt_dur
from .output import flatten_plugins, load_json, write_json_atomic
from .validate import summarize_plugins, validate_marketplace

MARKETPLACE_PATH = ".claude-plugin/marketplace.json"
PLUGIN_JSON_PATH = ".claude-plugin/plugin.json"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_entry(provider, info: dict, raw_manifest: str | None) -> tuple[dict | None, dict | None]:
    """(entry, rejection) from repo info + manifest text. `info` keys: see providers/github._norm_repo."""
    rid = f"{provider.host}/{info['full_name']}"
    if raw_manifest is None:
        return None, {"id": rid, "repo_url": info["url"], "reason": f"{MARKETPLACE_PATH} not found"}
    try:
        doc = json.loads(raw_manifest)
    except ValueError as e:
        return None, {"id": rid, "repo_url": info["url"], "reason": f"invalid JSON: {e}"}
    errs = validate_marketplace(doc)
    if errs:
        return None, {"id": rid, "repo_url": info["url"], "reason": "; ".join(errs)}
    plugins = summarize_plugins(doc)
    owner = doc["owner"]
    entry = {
        "id": rid, "provider": provider.name, "repo_full_name": info["full_name"], "repo_url": info["url"],
        "description": info.get("description"), "default_branch": info["default_branch"],
        "head_sha": info.get("head_sha"), "stars": info["stars"], "forks_count": info.get("forks_count", 0),
        "created_at": info.get("created_at"), "pushed_at": info.get("pushed_at"),
        "manifest_updated_at": info.get("manifest_updated_at"),
        "license": info.get("license"), "topics": info.get("topics", []),
        "is_fork": info["is_fork"], "archived": info["archived"],
        "marketplace_name": doc["name"],
        "marketplace_description": (doc.get("metadata") or {}).get("description")
        if isinstance(doc.get("metadata"), dict) else doc.get("description"),
        "owner": {"name": owner["name"], "email": owner.get("email")},
        "plugin_count": len(plugins), "plugins": plugins,
        "has_plugin_json": info.get("has_plugin_json"), "has_plugins_json": info.get("has_plugins_json"),
        "discovered_at": _now(),
    }
    return entry, None


def inspect_repo(provider, full_name: str, args, meta: dict | None = None) -> tuple[dict | None, dict | None]:
    """Per-repo (REST) path. Return (marketplace_entry, rejected_entry); both None when silently skipped."""
    if meta is None:
        meta = provider.repo_meta(full_name)
    if meta is None:
        return None, None
    if meta["is_fork"] and not args.include_forks:
        return None, None
    if meta["archived"] and not args.include_archived:
        return None, None
    if meta["stars"] < args.min_stars:
        return None, None
    ref = meta["default_branch"]
    raw = provider.fetch_file(full_name, MARKETPLACE_PATH, ref)
    info = dict(meta, head_sha=provider.head_sha(full_name, ref) if hasattr(provider, "head_sha") else None,
                has_plugin_json=provider.fetch_file(full_name, PLUGIN_JSON_PATH, ref) is not None,
                has_plugins_json=provider.fetch_file(full_name, "plugins.json", ref) is not None
                or provider.fetch_file(full_name, ".claude-plugin/plugins.json", ref) is not None)
    return build_entry(provider, info, raw)


def _search_with_cache(provider, args, out, seeds, cands=None) -> CandidateCache:
    """Search (or reuse candidates.json) and return the cache with all candidate names."""
    cache = CandidateCache(out, provider.name, {"topics": not args.no_topics, "seeds": seeds})
    if getattr(args, "no_search", False):  # crawl what is already in candidates.json; never search
        if not cache.load():
            raise SystemExit("--no-search needs a compatible candidates.json in --out-dir")
        if args.verbose:
            print(f"[cache] --no-search: using {len(cache.names)} candidates as saved "
                  f"({'complete' if cache.search_complete else 'search still incomplete'})", file=sys.stderr)
        return cache
    if cands is None:
        cands = provider.search_candidates(topics=not args.no_topics, seeds=seeds)
    reused = (not args.refresh_candidates) and cache.load()
    if reused and args.verbose:
        state = "complete" if cache.search_complete else "partial"
        print(f"[cache] using {state} candidate cache: {len(cache.names)} candidates, "
              f"{cache.age_text()} (use --refresh-candidates to re-search)", file=sys.stderr)
    if not (reused and cache.search_complete):
        known = set(cache.names)
        if not reused:
            cache.names, cache.metas = [], {}
            known = set()
        for n in cands:
            if n not in known:
                known.add(n)
                cache.names.append(n)
                if len(cache.names) % 100 == 0:
                    cache.save()
        cache.search_complete = True
        cache.searched_at = _now()
        cache.save()
    return cache


def run_discovery(provider, args) -> dict:
    t0 = time.time()
    out = Path(args.out_dir)
    previous: dict[str, dict] = {}
    if args.incremental:
        prev = load_json(out / "marketplaces.json")
        if prev:
            previous = {m["id"]: m for m in prev.get("marketplaces", [])}

    seeds = []
    if args.seed_file:
        seeds = [ln.strip() for ln in Path(args.seed_file).read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.startswith("#")]

    found: dict[str, dict] = {}
    rejected: dict[str, dict] = {}
    examined = 0

    def work_items():
        """Yield (full_name, meta-or-None) in the requested execution order."""
        cands = provider.search_candidates(topics=not args.no_topics, seeds=seeds)
        if args.order == "discovery":
            for n in cands:
                yield n, None
            return
        cache = _search_with_cache(provider, args, out, seeds, cands)
        uncached = sum(1 for n in cache.names if n not in cache.metas)
        if args.verbose:
            print(f"[order] {len(cache.names)} candidates; fetching stars for {uncached} uncached ...",
                  file=sys.stderr)
        metas = []
        t_meta = time.monotonic()
        fetched = 0
        for n in cache.names:
            if n not in cache.metas:
                fetched += 1
                if args.verbose and (fetched % 25 == 0 or fetched == uncached):
                    print(f"[meta] {fetched}/{uncached} | elapsed {fmt_dur(time.monotonic() - t_meta)} | "
                          f"{eta_text(time.monotonic() - t_meta, fetched, uncached)}", file=sys.stderr)
                cache.metas[n] = provider.repo_meta(n)
                if len(cache.metas) % 50 == 0:
                    cache.save()
            m = cache.metas[n]
            if m is None or m["stars"] < args.min_stars:
                continue
            metas.append((n, m))
        cache.save()
        if args.verbose:
            print(f"[order] {len(metas)} candidates pass filters; inspecting most-starred first "
                  f"(target: {args.max_repos or 'all'} marketplaces)", file=sys.stderr)
        metas.sort(key=lambda nm: (-nm[1]["stars"], nm[1]["full_name"].lower()))
        pool["size"] = len(metas)
        yield from metas

    stats = None
    use_batch = hasattr(provider, "batch_inspect") and args.order == "stars" and not getattr(args, "no_batch", False)
    if use_batch:
        cache = _search_with_cache(provider, args, out, seeds)
        ordered = sorted(cache.names, key=lambda n: (-(cache.metas.get(n) or {}).get("stars", -1), n.lower()))
        metas = {n: m for n, m in cache.metas.items() if m is not None}
        gone_known = {n for n, m in cache.metas.items() if m is None}
        ordered = [n for n in ordered if n not in gone_known]
        if args.verbose:
            print(f"[crawl] {len(ordered)} candidates to inspect in batches of {crawl_mod.BATCH} "
                  f"(resume window {args.resume_hours}h; target {args.max_repos or 'all'})", file=sys.stderr)
        results, stats = crawl_mod.crawl(provider, ordered, args, out,
                                         lambda info: build_entry(provider, info, info.get("manifest_text")), metas)
        examined = len(results)
        for n, r in results.items():
            if r["outcome"] == "ok":
                found[r["entry"]["id"]] = r["entry"]
            elif r["outcome"] == "rejected":
                rejected[r["rej"]["id"]] = r["rej"]
        if args.max_repos and len(found) > args.max_repos:
            keep = sorted(found.values(), key=lambda m: (-m["stars"], m["id"]))[: args.max_repos]
            found = {m["id"]: m for m in keep}
        if args.verbose:
            print(f"[crawl] accounting: {stats}", file=sys.stderr)
        if not stats["balanced"]:
            print("WARNING: candidate accounting does not balance; see stats in run-manifest.json", file=sys.stderr)
    pool: dict = {"size": None}  # candidates available to inspect (known in stars mode)
    t_inspect = time.monotonic()
    for full_name, meta in ([] if use_batch else work_items()):
        if args.max_repos and len(found) >= args.max_repos:
            break
        if examined == 0:
            t_inspect = time.monotonic()  # exclude search/metadata time from the inspect pace
        examined += 1
        if args.verbose:
            # ETA aims at the --max-repos target; if unlimited, at the whole candidate pool.
            if args.max_repos:
                done, total = len(found), args.max_repos
            else:
                done, total = examined - 1, pool["size"]
            print(f"[inspect {examined}] {full_name} ({len(found)} found"
                  f"{'/' + str(args.max_repos) if args.max_repos else ''}) | "
                  f"{eta_text(time.monotonic() - t_inspect, done, total)}", file=sys.stderr)
        entry, rej = inspect_repo(provider, full_name, args, meta)
        if entry:
            old = previous.get(entry["id"])
            if old and old.get("head_sha") and old["head_sha"] == entry["head_sha"]:
                old["stars"] = entry["stars"]  # cheap refresh; contents unchanged
                entry = old
            found[entry["id"]] = entry
            if args.verbose:
                print(f"[ok] {entry['id']} - {entry['stars']} stars, {entry['plugin_count']} plugins", file=sys.stderr)
        elif rej:
            rejected[rej["id"]] = rej
            if args.verbose:
                print(f"[rejected] {rej['id']}: {rej['reason']}", file=sys.stderr)

    marketplaces = sorted(found.values(), key=lambda m: (-m["stars"], m["id"]))
    generated = _now()
    seen = seen_mod.load(out)
    run_info = None
    if not args.max_repos and not getattr(args, "no_history", False):  # only full crawls count as runs (first = baseline)
        run_info = seen_mod.record_run(out, marketplaces, generated, seen)
    seen_mod.annotate(marketplaces, seen)
    write_json_atomic(out / "marketplaces.json", {
        "schema_version": SCHEMA_VERSION, "generated_at": generated, "provider": provider.name,
        "count": len(marketplaces), "marketplaces": marketplaces})
    plugins = flatten_plugins(marketplaces)
    write_json_atomic(out / "plugins.json", {
        "schema_version": SCHEMA_VERSION, "generated_at": generated, "provider": provider.name,
        "count": len(plugins), "plugins": plugins})
    rej_list = sorted(rejected.values(), key=lambda r: r["id"])
    write_json_atomic(out / "rejected.json", {
        "schema_version": SCHEMA_VERSION, "generated_at": generated, "count": len(rej_list),
        "rejected": rej_list})
    manifest = {"schema_version": SCHEMA_VERSION, "tool_version": __version__, "generated_at": generated,
                "provider": provider.name, "candidates_examined": examined, "crawl": stats, "run": run_info,
                "marketplaces": len(marketplaces), "plugins": len(plugins), "rejected": len(rej_list),
                "duration_seconds": round(time.time() - t0, 1),
                "args": {k: v for k, v in vars(args).items() if k not in ("func",)}}
    write_json_atomic(out / "run-manifest.json", manifest)
    if args.verbose:
        print(f"[done] {len(marketplaces)} marketplaces, {len(rej_list)} rejected, "
              f"{examined} inspected in {fmt_dur(time.time() - t0)}", file=sys.stderr)
    return manifest
