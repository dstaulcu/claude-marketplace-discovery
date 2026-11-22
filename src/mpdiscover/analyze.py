"""Corpus analysis: themes, nearest neighbours, 2-D map, technology mentions, overlaps.

Works only from marketplace metadata (names, descriptions, keywords, categories); plugins are never
downloaded. Requires the optional `analysis` extra (scikit-learn).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

SKILLS_IN_REPORT = 12  # skills per plugin carried into the report's skill browser

# Technology / need terms mentioned in plugin names + descriptions (a *proxy* for dependencies,
# not verified dependencies). id -> (group, regex)
TECH = {
    "python": ("Language", r"\bpython\b|\bpip\b|\bpytest\b"), "typescript": ("Language", r"\btypescript\b"),
    "javascript": ("Language", r"\bjavascript\b|\bnode\.?js\b|\bnpm\b"), "go": ("Language", r"\bgolang\b|\bgo (?:service|module|code)\b"),
    "rust": ("Language", r"\brust\b|\bcargo\b"), "java": ("Language", r"\bjava\b|\bspring\b|\bkotlin\b"),
    "csharp": ("Language", r"\bc#|\.net\b|\bdotnet\b"), "swift": ("Language", r"\bswift\b|\bswiftui\b"),
    "react": ("Framework", r"\breact\b|\bnext\.?js\b"), "django": ("Framework", r"\bdjango\b|\bfastapi\b|\bflask\b"),
    "git": ("Workflow", r"\bgit\b|\bcommit(?:s)?\b|\bpull request"), "github": ("Platform", r"\bgithub\b"),
    "gitlab": ("Platform", r"\bgitlab\b"), "ci-cd": ("Workflow", r"\bci/cd\b|\bcicd\b|\bpipeline"),
    "testing": ("Workflow", r"\btest(?:s|ing)?\b|\btdd\b|\bplaywright\b|\bcypress\b"),
    "code-review": ("Workflow", r"code review|\breview(?:s|ing)? (?:code|pull)"),
    "docker": ("Infra", r"\bdocker\b|\bcontainer(?:s)?\b"), "kubernetes": ("Infra", r"\bkubernetes\b|\bk8s\b|\bhelm\b"),
    "terraform": ("Infra", r"\bterraform\b|\bpulumi\b|infrastructure as code|\biac\b"),
    "aws": ("Cloud", r"\baws\b|\bamazon web\b|\blambda\b|\bs3\b"), "azure": ("Cloud", r"\bazure\b"),
    "gcp": ("Cloud", r"\bgcp\b|\bgoogle cloud\b|\bbigquery\b|\bfirebase\b"),
    "sql": ("Data", r"\bsql\b|\bpostgres(?:ql)?\b|\bmysql\b|\bsqlite\b"), "postgres": ("Data", r"\bpostgres(?:ql)?\b|\bsupabase\b"),
    "mongodb": ("Data", r"\bmongo(?:db)?\b|\bredis\b|\bnosql\b"), "data-analysis": ("Data", r"\bdata (?:analysis|analytics|science)\b|\bpandas\b|\bdbt\b"),
    "api": ("Integration", r"\bapis?\b|\brest(?:ful)?\b|\bgraphql\b|\bopenapi\b"), "mcp": ("Integration", r"\bmcp\b|model context protocol"),
    "slack": ("SaaS", r"\bslack\b"), "jira": ("SaaS", r"\bjira\b|\batlassian\b|\bconfluence\b"),
    "notion": ("SaaS", r"\bnotion\b"), "linear": ("SaaS", r"\blinear\b"), "figma": ("SaaS", r"\bfigma\b"),
    "stripe": ("SaaS", r"\bstripe\b|\bpayments?\b"), "salesforce": ("SaaS", r"\bsalesforce\b|\bhubspot\b|\bcrm\b"),
    "security": ("Concern", r"\bsecurity\b|\bvulnerab|\bowasp\b|\bsast\b|\bpentest"), "compliance": ("Concern", r"\bcompliance\b|\bgdpr\b|\bsoc ?2\b|\baudit"),
    "monitoring": ("Concern", r"\bmonitor(?:ing)?\b|\bobservability\b|\bdatadog\b|\bsentry\b|\bprometheus\b|\bincident"),
    "docs": ("Concern", r"\bdocumentation\b|\bdocs\b|\breadme\b|\bchangelog\b"), "performance": ("Concern", r"\bperformance\b|\boptimi[sz]"),
    "memory": ("AI", r"\bmemory\b|\bcontext (?:window|engineering|management)\b|\brag\b|\bvector\b|\bembedding"),
    "agents": ("AI", r"\bsub-?agents?\b|\bmulti-?agent\b|\borchestrat"), "llm": ("AI", r"\bllm\b|\bprompt(?:s|ing)?\b|\bfine-?tun"),
    "browser": ("Tooling", r"\bbrowser\b|\bchrome\b|\bpuppeteer\b|\bscrap"), "seo-marketing": ("Domain", r"\bseo\b|\bmarketing\b|\bcontent\b|\bcopywrit"),
    "finance": ("Domain", r"\bfinanc|\binvest|\btrading\b|\baccounting\b|\bbank"), "product-mgmt": ("Domain", r"\bproduct (?:management|manager|strategy)\b|\bprd\b|\broadmap"),
    "design-ui": ("Domain", r"\bdesign\b|\bui\b|\bux\b|\bcss\b|\btailwind\b"), "research": ("Domain", r"\bresearch\b|\bscientific\b|\bpaper(?:s)?\b|\bbioinformatics\b"),
}

EXTRA_STOP = {"claude", "code", "plugin", "plugins", "skill", "skills", "use", "using", "via", "help", "helps",
              "tool", "tools", "build", "create", "creating", "support", "supports", "including", "workflow",
              "workflows", "provides", "provide", "ships", "bundle", "new", "based", "like", "ready", "full"}


def _doc(p: dict) -> str:
    name = re.sub(r"[-_]+", " ", p["name"])
    return " ".join(filter(None, [name, name, p.get("description"), " ".join(p.get("keywords") or []), p.get("category")]))


def _vectorizer(min_df, max_df):
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
    return TfidfVectorizer(stop_words=sorted(ENGLISH_STOP_WORDS | EXTRA_STOP), ngram_range=(1, 2), min_df=min_df,
                           max_df=max_df, sublinear_tf=True, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#.-]{1,}\b")


def _parse_ts(v):
    from datetime import datetime, timezone
    try:
        return datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def external_similarity(X, mk_ids, chunk: int = 256):
    """Per row: max cosine similarity to any plugin in a DIFFERENT marketplace (chunked: O(chunk*n) memory)."""
    import numpy as np
    n = X.shape[0]
    out = np.zeros(n, dtype=np.float32)
    XT = X.T.tocsc()
    for a in range(0, n, chunk):
        S = (X[a:a + chunk] @ XT).toarray().astype(np.float32)
        S[mk_ids[a:a + chunk, None] == mk_ids[None, :]] = -1.0
        out[a:a + chunk] = S.max(axis=1) if S.shape[1] else 0.0
    return out


def analyze(doc: dict, themes: int = 14, neighbors: int = 6, dup_threshold: float = 0.7, seed: int = 7,
            top_stars: int = 300, top_rising: int = 150, top_unusual: int = 100, top_gems: int = 150, max_new: int = 100,
            plugins_per_marketplace: int = 120, latest_run: int | None = None, now=None,
            enrich: dict | None = None, interests: list | None = None, top_interest: int = 12,
            registry: dict | None = None) -> dict:
    """Analyze the full corpus, select a slice by several rankings, and map/cluster only the slice."""
    import numpy as np
    from datetime import datetime, timezone
    from sklearn.cluster import KMeans
    from sklearn.decomposition import TruncatedSVD
    from sklearn.manifold import TSNE

    now = now or datetime.now(timezone.utc)
    all_m = sorted(doc["marketplaces"], key=lambda m: (-m.get("stars", 0), m["id"]))
    flat = [(mi, p) for mi, m in enumerate(all_m) for p in m.get("plugins", [])]
    n_all = len(flat)
    if n_all < 8:
        raise ValueError("need at least 8 plugins to analyze")

    # ---- stage A: whole corpus. How close is each plugin to anything in another marketplace?
    XA = _vectorizer(2, 0.4).fit_transform([_doc(p) for _, p in flat])
    mk_ids = np.array([mi for mi, _ in flat], dtype=np.int32)
    ext = external_similarity(XA, mk_ids)
    del XA
    desc_ok = np.array([len(p.get("description") or "") >= 40 for _, p in flat])

    # ---- marketplace metrics + ranking signals
    per_m = defaultdict(list)
    for gi, (mi, _) in enumerate(flat):
        per_m[mi].append(gi)
    metrics = []
    for mi, m in enumerate(all_m):
        idx = per_m.get(mi, [])
        copies = float(np.mean(ext[idx] >= 0.95)) if idx else 0.0
        good = [g for g in idx if desc_ok[g]]
        created, pushed = _parse_ts(m.get("created_at")), _parse_ts(m.get("pushed_at"))
        age = max((now - created).days, 0) if created else None
        idle = (now - pushed).days if pushed else None
        stars = m.get("stars", 0)
        metrics.append({
            "age_days": age, "idle_days": idle, "copy_ratio": round(copies, 3),
            "velocity": round(stars / max(age, 30), 3) if age is not None else 0.0,
            "unusual": round(float(np.mean(1 - ext[good])), 3) if good else 0.0,
            "quality": round(len(good) / len(idx), 2) if idx else 0.0})
    mirror = [x["copy_ratio"] >= 0.6 for x in metrics]
    rising_ok = [i for i, (m, x) in enumerate(zip(all_m, metrics)) if not mirror[i] and m.get("plugins") and m.get("stars", 0) >= 3
                 and x["age_days"] is not None and x["age_days"] <= 365 and (x["idle_days"] or 0) <= 120]
    unusual_ok = [i for i, (m, x) in enumerate(zip(all_m, metrics)) if not mirror[i] and x["quality"] >= 0.5 and len(m.get("plugins") or []) >= 3]
    gem_ok = [i for i, (m, x) in enumerate(zip(all_m, metrics)) if not mirror[i] and x["quality"] >= 0.6 and m.get("plugins")
              and m.get("stars", 0) <= 100 and (x["idle_days"] is not None and x["idle_days"] <= 90)
              and x["age_days"] is not None and x["age_days"] <= 540]
    is_new = [latest_run is not None and latest_run > 0 and m.get("first_seen_run") == latest_run for m in all_m]

    reasons: dict[int, set] = defaultdict(set)
    for i in range(min(top_stars, len(all_m))):
        reasons[i].add("top")
    for i in sorted(rising_ok, key=lambda i: -metrics[i]["velocity"])[:top_rising]:
        reasons[i].add("rising")
    for i in sorted(unusual_ok, key=lambda i: (-metrics[i]["unusual"], -all_m[i].get("stars", 0)))[:top_unusual]:
        reasons[i].add("unusual")
    for i in sorted(gem_ok, key=lambda i: (-metrics[i]["unusual"], -all_m[i].get("stars", 0)))[:top_gems]:
        reasons[i].add("gem")
    for i in sorted((i for i in range(len(all_m)) if is_new[i]), key=lambda i: -all_m[i].get("stars", 0))[:max_new]:
        reasons[i].add("new")
    # the best matches for each interest are pulled into the slice (with their marketplaces), whatever their rank
    enrich = enrich or {}
    interests = interests or []
    irx = [re.compile(rx, re.I) for _f, _s, rx in interests]
    forced: dict[int, set] = defaultdict(set)  # marketplace idx -> global plugin idx
    if irx:
        from .search import search
        sp = [{**p, "marketplace_id": all_m[mi]["id"], "repo_url": all_m[mi].get("repo_url")} for mi, p in flat]
        res = search(sp, {m["id"]: m.get("stars", 0) for m in all_m}, enrich, [rx for _f, _s, rx in interests], top_interest)
        wanted = {(h["marketplace_id"], h["name"]) for r in res.values() for h in r["hits"]}
        for g, (mi, p) in enumerate(flat):
            if (all_m[mi]["id"], p["name"]) in wanted:
                forced[mi].add(g)
                reasons[mi].add("interest")
        del sp
    sel = sorted(reasons)  # indices into all_m (stars order)

    # ---- stage B: the slice (capped per marketplace) -> themes, map, neighbours
    plugins = []  # (slice marketplace idx, global idx, plugin)
    remap = {mi: k for k, mi in enumerate(sel)}
    shown = {}
    for mi in sel:
        allg = per_m.get(mi, [])
        # a marketplace found only through your interests contributes just the matching plugins
        base = [] if reasons[mi] == {"interest"} else allg[:plugins_per_marketplace]
        take = sorted(set(base) | forced.get(mi, set()), key=allg.index)
        shown[mi] = len(take)
        plugins += [(remap[mi], g, flat[g][1]) for g in take]
    n = len(plugins)
    texts = [_doc(p) for _, _, p in plugins]
    vec = _vectorizer(2, 0.4)
    X = vec.fit_transform(texts)
    terms = np.array(vec.get_feature_names_out())

    S_top = np.zeros((n, neighbors), dtype=np.int32)
    S_val = np.zeros((n, neighbors), dtype=np.float32)
    pairs = []
    smk = np.array([m for m, _, _ in plugins], dtype=np.int32)
    XT = X.T.tocsc()
    for a in range(0, n, 256):
        S = (X[a:a + 256] @ XT).toarray().astype(np.float32)
        rows = np.arange(S.shape[0])
        S[rows, rows + a] = -1.0
        k = min(neighbors, n - 1)
        top = np.argpartition(-S, k - 1, axis=1)[:, :k]
        vals = np.take_along_axis(S, top, axis=1)
        o = np.argsort(-vals, axis=1)
        S_top[a:a + 256, :k] = np.take_along_axis(top, o, axis=1)
        S_val[a:a + 256, :k] = np.take_along_axis(vals, o, axis=1)
        hi = np.argwhere(S >= dup_threshold)
        for r, c in hi:
            i, j = a + int(r), int(c)
            if i < j and smk[i] != smk[j]:
                pairs.append([i, j, round(float(S[r, c]), 3)])

    k_svd = min(50, X.shape[1] - 1, n - 1)
    Z = TruncatedSVD(n_components=k_svd, random_state=seed).fit_transform(X)
    Z /= np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9
    k = max(2, min(themes, n // 5))
    labels = KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(Z)
    xy = TSNE(n_components=2, perplexity=min(30, (n - 1) / 3), init="pca", random_state=seed,
              metric="cosine").fit_transform(Z)
    xy = (xy - xy.min(0)) / (np.ptp(xy, axis=0) + 1e-9)

    glob = np.asarray(X.mean(axis=0)).ravel()
    theme_out = []
    for t in range(k):
        idx = np.where(labels == t)[0]
        cen = np.asarray(X[idx].mean(axis=0)).ravel() - glob
        top = [terms[j] for j in np.argsort(-cen)[:6]]
        theme_out.append({"id": t, "label": " \u00b7 ".join(top[:3]), "terms": top, "size": int(len(idx)),
                          "x": float(xy[idx, 0].mean()), "y": float(xy[idx, 1].mean())})
    order = sorted(range(k), key=lambda t: -theme_out[t]["size"])
    rm = {old: new for new, old in enumerate(order)}
    theme_out = [dict(theme_out[o], id=rm[o]) for o in order]
    labels = np.array([rm[int(x)] for x in labels])

    comp = {tid: re.compile(rx, re.I) for tid, (_, rx) in TECH.items()}
    plug_out = []
    for i, (smi, g, p) in enumerate(plugins):
        hay = f"{p['name']} {p.get('description') or ''} {' '.join(p.get('keywords') or [])}"
        e = enrich.get((all_m[flat[g][0]]["id"], p["name"]))
        iv = []
        if irx:
            from .search import _fields
            texts = [t for _l, _w, t in _fields(p, e) if t]
            iv = [k for k, rx in enumerate(irx) if any(rx.search(t) for t in texts)]
        plug_out.append({
            "e": 1 if e else 0, "iv": iv,
            "sk": len(e["skills"]) if e else None, "skt": e.get("skill_dirs_total", len(e["skills"])) if e else None,
            "bs": e.get("base") if e else None,
            # skill drill-down: [dir, name, description, excerpt]; text is capped to keep the report a manageable size
            # the 5th item lists the interests this skill's own text matches, so the browser can put relevant skills first
            "sd": [[s["dir"][:80], (s.get("name") or "")[:80], (s.get("description") or "")[:250], (s.get("excerpt") or "")[:320],
                    [k for k, rx in enumerate(irx) if rx.search(f"{s['dir']} {s.get('name') or ''} {s.get('description') or ''} {s.get('excerpt') or ''}")]]
                   for s in e["skills"][:SKILLS_IN_REPORT] if not s.get("missing")] if e else [],
            "cm": len(e["commands"]) if e else None, "ag": len(e["agents"]) if e else None,
            "mc": sorted({(s.get("host") or s.get("name") or "")[:60] for s in (e.get("mcp_servers") or [])})[:8] if e else [],
            "i": i, "n": p["name"], "m": smi, "d": p.get("description") or "", "c": p.get("category"),
            "k": p.get("keywords") or [], "s": p.get("source_kind"), "st": p.get("source_target"),
            "h": p.get("homepage"), "a": (p.get("author") or {}).get("name"), "v": p.get("version"),
            "x": round(float(xy[i, 0]), 4), "y": round(float(xy[i, 1]), 4), "t": int(labels[i]),
            "tech": [tid for tid, rx in comp.items() if rx.search(hay)],
            "u": round(float(1 - ext[g]), 3) if desc_ok[g] else None, "cp": bool(ext[g] >= 0.95),
            "nb": [[int(S_top[i, j]), round(float(S_val[i, j]), 3)] for j in range(min(neighbors, n - 1))]})

    names = defaultdict(list)
    for r in plug_out:
        names[r["n"].strip().lower()].append(r["i"])
    for r in plug_out:
        r["f"] = [j for j in names[r["n"].strip().lower()] if j != r["i"] and plug_out[j]["m"] != r["m"]]
    pairs.sort(key=lambda d: -d[2])
    dups = [[a, b, sc, plug_out[a]["n"].lower() == plug_out[b]["n"].lower()] for a, b, sc in pairs[:150]]

    publishers = Counter(r["st"] for r in plug_out if r["s"] not in ("relative", None) and r["st"])
    mk_out = []
    for mi in sel:
        m, x = all_m[mi], metrics[mi]
        mk_out.append({"i": remap[mi], "id": m["id"], "name": m["id"].split("/", 1)[1], "stars": m.get("stars", 0),
                       "sha": m.get("head_sha"),
                       "url": m.get("repo_url"), "plugins": shown[mi], "plugins_total": len(per_m.get(mi, [])),
                       "created_at": m.get("created_at"), "pushed_at": m.get("pushed_at"),
                       "first_seen_run": m.get("first_seen_run"), "reasons": sorted(reasons[mi]), **x})
    return {
        "schema_version": "1.1", "generated_at": doc.get("generated_at"),
        "corpus": {"marketplaces": len(all_m), "plugins": n_all, "slice_marketplaces": len(sel), "slice_plugins": n,
                   "mirrors": int(sum(mirror)), "rising_candidates": len(rising_ok), "gem_candidates": len(gem_ok), "latest_run": latest_run,
                   "baseline": latest_run in (None, 0), "new_marketplaces": int(sum(is_new))},
        "sample": bool(doc.get("sample")),
        "interests": [{"i": k, "facet": f, "slug": s, "rx": rx} for k, (f, s, rx) in enumerate(interests)],
        "registry": registry or {"sources": []},
        "marketplaces": mk_out, "plugins": plug_out, "themes": theme_out,
        "tech": {tid: {"group": g} for tid, (g, _) in TECH.items()},
        "overlaps": dups, "publishers": [{"target": t, "count": c} for t, c in publishers.most_common(25)],
        "notes": {"depth": "marketplace-only", "tech": "keyword mentions in names/descriptions, not verified dependencies",
                  "rank": "GitHub repo stars", "rising": "stars / max(age_days, 30); age<=365d, >=3 stars, active in last 120d, not a mirror",
                  "gem": "<=100 stars, active in last 90 days, repo <=18 months old, descriptions on >=60% of plugins, not a mirror; ranked by unusual score",
                  "unusual": "1 - highest similarity to any plugin in another marketplace (whole corpus)",
                  "slice": f"top {top_stars} by stars + top {top_rising} rising + top {top_unusual} unusual + top {top_gems} hidden gems + new; "
                           f"max {plugins_per_marketplace} plugins per marketplace on the map"
                  + (f"; plus the top {top_interest} matches for each of your {len(interests)} interests" if interests else ""),
                  "enrichment": f"{len(enrich):,} plugins corpus-wide have file-level data (skills, commands, agents, MCP servers); "
                                "others are marketplace-metadata only"}}
