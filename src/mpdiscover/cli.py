from __future__ import annotations

import argparse
import json
import sys
from importlib import resources
from pathlib import Path

import jsonschema

from . import __version__
from .discover import run_discovery
from .output import load_json, write_json_atomic


def _provider(name: str, verbose: bool):
    if name == "github":
        from .providers.github import GitHubProvider, resolve_token
        return GitHubProvider(token=resolve_token(), verbose=verbose)
    raise SystemExit(f"unknown provider: {name}")


def cmd_discover(args) -> int:
    manifest = run_discovery(_provider(args.provider, args.verbose), args)
    print(json.dumps({k: manifest[k] for k in ("candidates_examined", "marketplaces", "plugins", "rejected")}))
    return 0


def cmd_validate(args) -> int:
    schema = json.loads(resources.files("mpdiscover").joinpath("schemas/marketplaces.schema.json")
                        .read_text(encoding="utf-8"))
    doc = load_json(Path(args.file))
    if doc is None:
        print(f"cannot read/parse {args.file}", file=sys.stderr)
        return 2
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))
    for e in errs[:20]:
        print(f"{'/'.join(map(str, e.path))}: {e.message}", file=sys.stderr)
    print("valid" if not errs else f"{len(errs)} error(s)")
    return 0 if not errs else 1


def _fetch_sources(args) -> list:
    from .registry import RegistryError, fetch_registry
    sources = []
    for url in args.registry or []:  # only registries the user names; nothing is contacted by default
        try:
            snap = fetch_registry(url, ref=args.registry_ref, verify=not args.no_verify_registry)
            sources.append({"url": url, "snapshot": snap, "error": None})
            print(f"registry {url}: {len(snap['tags'])} tags, {len(snap['facets'])} facets"
                  f"{', hashes verified' if snap['verified'] else ''}", file=sys.stderr)
        except RegistryError as e:
            sources.append({"url": url, "snapshot": None, "error": str(e)})
            print(f"registry {url}: {e}", file=sys.stderr)
    return sources


def cmd_build_report(args) -> int:
    from .report import write_report
    if args.render_only:  # reuse the saved analysis: refresh only the registry snapshot, rule text and template
        from .search import parse_interests
        a = load_json(Path(args.analysis_out))
        if a is None:
            print(f"cannot read {args.analysis_out}; run without --render-only first", file=sys.stderr)
            return 2
        from .search import interests_text
        rx = {f"{f}/{sl}": r for f, sl, r in parse_interests(interests_text(args.interests)[0])}
        for i in a.get("interests", []):
            i["rx"] = rx.get(f"{i['facet']}/{i['slug']}", i.get("rx", ""))
        a["registry"] = {"sources": _fetch_sources(args)}
        write_json_atomic(Path(args.analysis_out), a)
        write_report(a, Path(args.out))
        print(json.dumps({"report": args.out, "render_only": True, "registry_sources": len(a["registry"]["sources"])}))
        return 0
    try:
        from .analyze import analyze
    except ImportError:
        print("build-report needs scikit-learn: pip install \"mpdiscover[analysis]\"", file=sys.stderr)
        return 2
    doc = load_json(Path(args.input))
    if doc is None:
        print(f"cannot read/parse {args.input}", file=sys.stderr)
        return 2
    from . import seen as seen_mod
    runs = seen_mod.load(Path(args.input).parent)["runs"]
    from .search import load_enrichment, parse_interests
    enrich = {} if args.no_enrich else load_enrichment(Path(args.input).parent)
    from .search import interests_text
    itext, isrc = interests_text(args.interests)
    interests = [i for i in parse_interests(itext) if i[0] != "other"]
    print(f"interests: {len(interests)} from {isrc}", file=sys.stderr)
    sources = _fetch_sources(args)
    try:
        a = analyze(doc, themes=args.themes, top_stars=args.top_stars, top_rising=args.top_rising,
                    top_unusual=args.top_unusual, top_gems=args.top_gems, latest_run=runs[-1]["id"] if runs else None,
                    enrich=enrich, interests=interests, registry={"sources": sources})
    except ValueError as e:
        print(f"Cannot build the report: {e}. Crawl more marketplaces (for example quickstart --count 150) or use quickstart --sample.", file=sys.stderr)
        return 2
    write_json_atomic(Path(args.analysis_out), a)
    write_report(a, Path(args.out))
    print(json.dumps({"corpus": a["corpus"], "themes": len(a["themes"]), "overlaps": len(a["overlaps"]),
                      "report": args.out, "analysis": args.analysis_out}))
    return 0


def cmd_enrich(args) -> int:
    from .enrich import run_enrich
    doc = load_json(Path(args.input))
    if doc is None:
        print(f"cannot read/parse {args.input}", file=sys.stderr)
        return 2
    ms = sorted(doc["marketplaces"], key=lambda m: (-m.get("stars", 0), m["id"]))
    match = [t.strip() for t in (args.match or "").split(",") if t.strip()]
    if args.interests:
        import re
        from .search import parse_interests
        rxs = [rx for _f, _s, rx in parse_interests(Path(args.interests).read_text(encoding="utf-8"))]
        if args.interest_cap:  # skip interests that match too many plugins to enrich wholesale
            texts = [" ".join([p.get("name") or "", p.get("description") or "", " ".join(p.get("keywords") or [])])
                     for m in ms for p in m["plugins"] if p.get("source_kind") == "relative"]
            kept = []
            for rx in rxs:
                n = sum(1 for t in texts if re.search(rx, t, re.I))
                (kept if n <= args.interest_cap else []).append(rx)
                if n > args.interest_cap:
                    print(f"skipping broad interest ({n} plugins > cap {args.interest_cap}): {rx[:70]}", file=sys.stderr)
            rxs = kept
        match += rxs
    stats = run_enrich(_provider(args.provider, args.verbose), ms, Path(args.input).parent, top=args.top, match=match,
                       max_plugins=args.max_plugins, resume_hours=args.resume_hours, verbose=args.verbose)
    print(json.dumps(stats))
    return 0


def cmd_search(args) -> int:
    from .textutil import frontmatter, one_line, safe_text
    from .search import load_enrichment, search
    from .search import parse_interests, render_block, write_evaluation
    interests = parse_interests("\n".join(args.terms))
    if args.terms_file:
        interests += parse_interests(Path(args.terms_file).read_text(encoding="utf-8"))
    terms = [rx for _f, _s, rx in interests]
    if not terms:
        print("give at least one term or --terms-file", file=sys.stderr)
        return 2
    out = Path(args.input).parent
    plugins = load_json(out / "plugins.json")
    plugins = plugins if isinstance(plugins, list) else (plugins or {}).get("plugins")
    mdoc = load_json(Path(args.input))
    if not plugins or mdoc is None:
        print("need output/plugins.json and output/marketplaces.json", file=sys.stderr)
        return 2
    stars = {m["id"]: m.get("stars", 0) for m in mdoc["marketplaces"]}
    enrich = load_enrichment(out)
    res = search(plugins, stars, enrich, terms, args.limit)
    lines = [frontmatter({"type": "search", "terms": terms, "enriched_plugins": len(enrich)}), "# Interest search\n",
             f"Terms are regexes. {len(enrich):,} plugins have file-level data (skills, commands, MCP); the rest match on "
             "marketplace metadata only. Stars are the marketplace's, not the plugin's.\n"]
    if args.eval_dir:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        changed = 0
        for facet, slug, rx in interests:
            if facet == "other":
                continue
            block = render_block(facet, slug, rx, res[rx], len(enrich), now)
            changed += write_evaluation(Path(args.eval_dir) / f"{facet}-{slug}.md", facet, slug, block, now)
        print(f"evaluation notes: {sum(1 for f, _s, _r in interests if f != 'other')} ({changed} changed) in {args.eval_dir}")
    for t, r in res.items():
        print(f"\n== {t}: {r['total']} plugins in {r['marketplaces']} marketplaces")
        lines += [f"## `{safe_text(t)}` — {r['total']} plugins in {r['marketplaces']} marketplaces\n"]
        for h in r["hits"]:
            print(f"  {h['stars']:>6}* {h['marketplace']} | {h['name']} | {', '.join(h['where'])}")
            lines.append(f"- **{safe_text(h['name'])}** — [{safe_text(h['marketplace'])}]({h['repo_url']}) · {h['stars']:,}★ · "
                         f"matched: {', '.join(h['where'])} — {one_line(h['description'], 140)}")
        lines.append("")
    if args.note:
        Path(args.note).parent.mkdir(parents=True, exist_ok=True)
        Path(args.note).write_text("\n".join(lines), encoding="utf-8", newline="\n")
        print(f"\nwrote {args.note}")
    return 0


def cmd_merge(args) -> int:
    merged: dict[str, dict] = {}
    for f in args.files:
        doc = load_json(Path(f))
        if doc is None:
            print(f"skipping unreadable {f}", file=sys.stderr)
            continue
        for m in doc.get("marketplaces", []):
            cur = merged.get(m["id"])
            if cur is None or m.get("discovered_at", "") >= cur.get("discovered_at", ""):
                merged[m["id"]] = m
    items = sorted(merged.values(), key=lambda m: m["id"])
    first = load_json(Path(args.files[0])) or {}
    write_json_atomic(Path(args.output), {
        "schema_version": first.get("schema_version", "1.0"), "generated_at": first.get("generated_at"),
        "provider": first.get("provider", "mixed"), "count": len(items), "marketplaces": items})
    print(f"merged {len(items)} marketplaces -> {args.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cc-marketplace-discover", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="search a VCS host and write JSON inventories")
    d.add_argument("--provider", default="github", choices=["github"])
    d.add_argument("--out-dir", default="output")
    d.add_argument("--max-repos", type=int, default=10,
                   help="stop after discovering N valid marketplaces (default 10; 0 = no limit)")
    d.add_argument("--order", choices=["stars", "discovery"], default="stars",
                   help="stars: search everything, process most-starred first (default); "
                        "discovery: process in search order and stop early (faster for small runs)")
    d.add_argument("--min-stars", type=int, default=0)
    d.add_argument("--include-forks", action="store_true")
    d.add_argument("--include-archived", action="store_true")
    d.add_argument("--refresh-candidates", action="store_true",
                   help="ignore candidates.json and redo the search (stars order only)")
    d.add_argument("--resume-hours", type=float, default=24,
                   help="batched crawl: reuse results from crawl.jsonl newer than this (0 = refetch all)")
    d.add_argument("--no-search", action="store_true",
                   help="crawl the candidates already in candidates.json (even a partial search); never search")
    d.add_argument("--no-history", action="store_true", help="do not record this run in seen.json")
    d.add_argument("--no-batch", action="store_true", help="use the slower per-repo REST path instead of GraphQL batches")
    d.add_argument("--incremental", action="store_true", help="reuse unchanged entries from prior output")
    d.add_argument("--seed-file", help="file of owners or owner/repo lines to include")
    d.add_argument("--no-topics", action="store_true", help="skip topic-based repo search")
    d.add_argument("-v", "--verbose", action="store_true")
    d.set_defaults(func=cmd_discover)

    v = sub.add_parser("validate", help="validate a marketplaces.json against the schema")
    v.add_argument("file")
    v.set_defaults(func=cmd_validate)

    r = sub.add_parser("build-report", help="analyze the corpus and write a self-contained HTML report")
    r.add_argument("--input", default="output/marketplaces.json")
    r.add_argument("--out", default="output/report.html")
    r.add_argument("--analysis-out", default="output/analysis.json")
    r.add_argument("--themes", type=int, default=14, help="number of themes (clusters)")
    r.add_argument("--interests", help="interests file (default: ./interests.txt, else the bundled starter list); its best matches join the slice")
    r.add_argument("--no-enrich", action="store_true", help="ignore output/enrich.jsonl")
    r.add_argument("--registry", action="append", metavar="URL",
                   help="tag registry to use as a client (repeatable; earlier wins). e.g. https://github.com/dstaulcu/tag-registry")
    r.add_argument("--registry-ref", help="branch or tag of the registry (default: the repo's default branch)")
    r.add_argument("--render-only", action="store_true", help="reuse output/analysis.json; refresh only the registry snapshot, rules and template (fast)")
    r.add_argument("--no-verify-registry", action="store_true", help="skip SHA-256 verification of registry notes")
    r.add_argument("--top-stars", type=int, default=300, help="slice: this many most-starred marketplaces")
    r.add_argument("--top-rising", type=int, default=150, help="slice: this many fastest-rising marketplaces")
    r.add_argument("--top-gems", type=int, default=150, help="slice: this many low-star, active, unusual marketplaces")
    r.add_argument("--top-unusual", type=int, default=100, help="slice: this many marketplaces with the most unusual plugins")
    r.set_defaults(func=cmd_build_report)

    e = sub.add_parser("enrich", help="read plugin.json/.mcp.json/SKILL.md metadata inside plugin folders (no clones)")
    e.add_argument("--provider", default="github", choices=["github"])
    e.add_argument("--input", default="output/marketplaces.json")
    e.add_argument("--top", type=int, default=2000, help="enrich every relative plugin of the top N marketplaces by stars")
    e.add_argument("--match", default="", help="comma-separated regexes; also enrich matching plugins of any marketplace")
    e.add_argument("--interests", help="interests file (tool/..., technique/..., project/...): enrich plugins matching any of them")
    e.add_argument("--interest-cap", type=int, default=0, help="with --interests: skip interests matching more than N plugins")
    e.add_argument("--max-plugins", type=int, default=150, help="cap plugins per marketplace")
    e.add_argument("--resume-hours", type=float, default=168)
    e.add_argument("-v", "--verbose", action="store_true")
    e.set_defaults(func=cmd_enrich)

    s = sub.add_parser("search", help="rank plugins matching interest terms (regexes) across the whole corpus")
    s.add_argument("terms", nargs="*", help="e.g. outlook splunk 'exchange (online|server)'")
    s.add_argument("--terms-file", help="one regex per line; # comments allowed")
    s.add_argument("--input", default="output/marketplaces.json")
    s.add_argument("--limit", type=int, default=15, help="results per term")
    s.add_argument("--note", help="also write a Markdown note, e.g. output/interests.md")
    s.add_argument("--eval-dir", help="write one evaluation note per interest (only the marked block is regenerated; "
                                      "your text outside it is kept), e.g. output/evaluations")
    s.set_defaults(func=cmd_search)

    dr = sub.add_parser("doctor", help="check that this machine is ready (python, packages, GitHub token, rate limits)")
    dr.add_argument("--out-dir", default="output")
    dr.set_defaults(func=cmd_doctor)

    qs = sub.add_parser("quickstart", help="one command from nothing to an open report (--sample needs no token)")
    qs.add_argument("--sample", action="store_true", help="use the bundled sample dataset: no token, no crawl, about a minute")
    qs.add_argument("--count", type=int, default=150, help="live mode: how many marketplaces to look at (default 150)")
    qs.add_argument("--out-dir", help="default: output-sample with --sample, else output")
    qs.add_argument("--registry", action="append", metavar="URL", help="tag registry to use as a client (repeatable)")
    qs.add_argument("--no-open", action="store_true", help="do not open the report in a browser")
    qs.set_defaults(func=cmd_quickstart)

    m = sub.add_parser("merge", help="merge several marketplaces.json files")
    m.add_argument("files", nargs="+")
    m.add_argument("-o", "--output", required=True)
    m.set_defaults(func=cmd_merge)
    return p


def cmd_doctor(args) -> int:
    from .onboarding import cmd_doctor as run
    return run(args)


def cmd_quickstart(args) -> int:
    from .onboarding import cmd_quickstart as run
    return run(args)


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
