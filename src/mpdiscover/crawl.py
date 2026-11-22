"""Resumable batched crawl: inspect many repos per request and checkpoint every batch.

Outcomes per candidate: ok | rejected | gone | unresolved (| filtered/prefiltered, never stored).
ok/rejected/gone are reused on resume while fresh; unresolved ones are always retried.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .progress import eta_text, fmt_dur

STORE = "crawl.jsonl"
BATCH = 30


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
        if r.get("outcome") in ("ok", "rejected", "gone") and at >= cutoff:
            recs[r["name"]] = r
        else:
            recs.pop(r.get("name"), None)
    return recs


def crawl(provider, names: list[str], args, out: Path, build, metas: dict) -> tuple[dict[str, dict], dict]:
    """Return ({name: record}, stats). `build(info) -> (entry|None, rejection|None)`."""
    store_path = out / STORE
    store = load_store(store_path, args.resume_hours)
    results: dict[str, dict] = {}
    stats = {"candidates": len(names), "reused": 0, "ok": 0, "rejected": 0, "gone": 0, "unresolved": 0,
             "prefiltered": 0, "filtered": 0, "not_reached": 0}
    target = args.max_repos or None
    t0 = time.monotonic()
    fetched = 0
    work = []
    for n in names:
        m = metas.get(n)
        if m is not None and ((m["is_fork"] and not args.include_forks) or (m["archived"] and not args.include_archived)
                              or m["stars"] < args.min_stars):
            stats["prefiltered"] += 1
            continue
        work.append(n)
    ok_so_far = 0
    i = 0
    while i < len(work):
        if target and ok_so_far >= target:
            break
        chunk = work[i:i + BATCH]
        i += len(chunk)
        todo = [n for n in chunk if n not in store]
        recs: list[dict] = []
        if todo:
            res = provider.batch_inspect(todo)
            fetched += len(todo)
            for n in todo:
                r = res.get(n) or {"status": "unresolved", "reason": "missing from response"}
                rec = {"name": n, "at": _now()}
                if r["status"] == "gone":
                    rec.update(outcome="gone", reason=r.get("reason"))
                elif r["status"] != "ok":
                    rec.update(outcome="unresolved", reason=r.get("reason"))
                elif r["private"] or (r["is_fork"] and not args.include_forks) or (r["archived"] and not args.include_archived) \
                        or r["stars"] < args.min_stars:
                    stats["filtered"] += 1
                    continue
                else:
                    if r["has_manifest"] and (r["manifest_truncated"] or r["manifest_text"] is None):
                        r["manifest_text"] = provider.fetch_file(r["full_name"], ".claude-plugin/marketplace.json",
                                                                 r["default_branch"])
                    entry, rej = build(r)
                    rec.update(outcome="ok", entry=entry) if entry else rec.update(outcome="rejected", rej=rej)
                recs.append(rec)
            with store_path.open("a", encoding="utf-8", newline="\n") as f:
                for rec in recs:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            store.update({r["name"]: r for r in recs if r["outcome"] in ("ok", "rejected", "gone")})
            for r in recs:
                if r["outcome"] == "unresolved":
                    results[r["name"]] = r
        for n in chunk:
            r = store.get(n) if n in store else results.get(n)
            if r is None:
                continue
            if n in store and n not in {x["name"] for x in recs}:
                stats["reused"] += 1
            results[n] = r
            stats[r["outcome"]] += 1
            if r["outcome"] == "ok":
                ok_so_far += 1
        if args.verbose:
            total = len(work)
            tgt_done, tgt_total = (ok_so_far, target) if target else (i, total)
            print(f"[crawl] {i}/{total} candidates | ok {stats['ok']} rejected {stats['rejected']} gone {stats['gone']} "
                  f"unresolved {stats['unresolved']} | elapsed {fmt_dur(time.monotonic() - t0)} | "
                  f"{eta_text(time.monotonic() - t0, tgt_done, tgt_total)}", file=sys.stderr)
    stats["not_reached"] = len(work) - i
    accounted = (stats["ok"] + stats["rejected"] + stats["gone"] + stats["unresolved"] + stats["prefiltered"]
                 + stats["filtered"] + stats["not_reached"])
    stats["accounted"] = accounted
    stats["balanced"] = accounted == stats["candidates"]
    return results, stats
