import json
from types import SimpleNamespace

from mpdiscover.discover import run_discovery
from mpdiscover.cli import main
from mpdiscover.validate import validate_marketplace

GOOD = {"name": "m", "owner": {"name": "o"}, "plugins": [{"name": "p", "source": "./p", "version": "1.0"}]}


def test_validate():
    assert validate_marketplace(GOOD) == []
    assert validate_marketplace([]) != []
    assert validate_marketplace({"name": "x", "owner": {"name": "o"}, "plugins": [{"name": "p"}]}) != []


class Fake:
    name = "github"
    host = "github.com"

    def search_candidates(self, **kw):
        yield from ["a/good", "a/bad", "a/gone", "a/good"]

    def repo_meta(self, n):
        if n == "a/gone":
            return None
        return {"full_name": n, "url": f"https://github.com/{n}", "description": None, "default_branch": "main",
                "stars": 1, "forks_count": 0, "is_fork": False, "archived": False, "pushed_at": None,
                "license": None, "topics": []}

    def fetch_file(self, n, path, ref):
        if path.endswith("marketplace.json"):
            return json.dumps(GOOD) if n == "a/good" else "{not json"
        return None

    def head_sha(self, n, ref):
        return "abc"


def args(tmp, **kw):
    d = dict(out_dir=str(tmp), max_repos=0, order="stars", refresh_candidates=False, min_stars=0, include_forks=False, include_archived=False,
             incremental=False, seed_file=None, no_topics=True, verbose=False)
    d.update(kw)
    return SimpleNamespace(**d)


def test_discovery_and_validate(tmp_path):
    m = run_discovery(Fake(), args(tmp_path))
    assert (m["marketplaces"], m["rejected"], m["plugins"]) == (1, 1, 1)
    data = json.loads((tmp_path / "marketplaces.json").read_text())
    assert data["marketplaces"][0]["id"] == "github.com/a/good"
    assert main(["validate", str(tmp_path / "marketplaces.json")]) == 0
    run_discovery(Fake(), args(tmp_path, incremental=True))
    assert json.loads((tmp_path / "marketplaces.json").read_text())["count"] == 1


class Multi(Fake):
    STARS = {"a/low": 1, "a/high": 99, "a/mid": 50}

    def search_candidates(self, **kw):
        yield from ["a/low", "a/high", "a/mid"]

    def repo_meta(self, n):
        m = super().repo_meta(n)
        m["stars"] = self.STARS[n]
        return m

    def fetch_file(self, n, path, ref):
        return json.dumps(GOOD) if path.endswith("marketplace.json") else None


def test_star_order_and_max(tmp_path):
    run_discovery(Multi(), args(tmp_path, max_repos=2))
    ids = [m["id"] for m in json.loads((tmp_path / "marketplaces.json").read_text())["marketplaces"]]
    assert ids == ["github.com/a/high", "github.com/a/mid"]


def test_min_stars_and_discovery_order(tmp_path):
    run_discovery(Multi(), args(tmp_path, min_stars=40))
    assert json.loads((tmp_path / "marketplaces.json").read_text())["count"] == 2
    run_discovery(Multi(), args(tmp_path, order="discovery", max_repos=1))
    ids = [m["id"] for m in json.loads((tmp_path / "marketplaces.json").read_text())["marketplaces"]]
    assert ids == ["github.com/a/low"]


class Counting(Multi):
    searches = 0
    metas = 0

    def search_candidates(self, **kw):
        type(self).searches += 1
        yield from super().search_candidates(**kw)

    def repo_meta(self, n):
        type(self).metas += 1
        return super().repo_meta(n)


def test_candidate_cache_skips_search_and_meta(tmp_path):
    Counting.searches = Counting.metas = 0
    run_discovery(Counting(), args(tmp_path))
    assert (Counting.searches, Counting.metas) == (1, 3)
    assert (tmp_path / "candidates.json").exists()
    # second run: different filter, no new search or metadata calls
    run_discovery(Counting(), args(tmp_path, min_stars=40))
    assert (Counting.searches, Counting.metas) == (1, 3)
    assert json.loads((tmp_path / "marketplaces.json").read_text())["count"] == 2
    # refresh forces a new search
    run_discovery(Counting(), args(tmp_path, refresh_candidates=True))
    assert Counting.searches == 2


def test_progress_formatting():
    from mpdiscover.progress import eta_text, fmt_dur
    assert fmt_dur(None) == "?"
    assert (fmt_dur(9), fmt_dur(75), fmt_dur(3900)) == ("9s", "1m 15s", "1h 05m")
    assert eta_text(30, 3, 13) == "eta 1m 40s"
    assert eta_text(0, 0, 10) == "eta ?"
    assert eta_text(5, 2, None) == "eta ?"


def test_summarize_plugins_extended():
    from mpdiscover.validate import summarize_plugins
    doc = {"plugins": [
        {"name": "a", "source": "./a", "author": "Bob", "keywords": ["x", "y"], "tags": ["y", "z"],
         "mcpServers": {"s": {"command": "npx", "args": ["-y", "pkg"]}}, "commands": ["./c.md"]},
        {"name": "b", "source": {"source": "github", "repo": "o/r"}},
    ]}
    a, b = summarize_plugins(doc)
    assert a["source_kind"] == "relative" and a["author"] == {"name": "Bob"}
    assert a["keywords"] == ["x", "y", "z"]
    assert a["mcp_servers"][0]["command"] == "npx" and a["components"]["commands"]["count"] == 1
    assert b["source_kind"] == "github" and b["source_target"] == "o/r"
    # absent component keys stay absent (unknown), not empty
    assert b["components"] == {} and b["mcp_servers"] == [] and b["raw"]["name"] == "b"


def test_verbose_run_prints_progress(tmp_path, capsys):
    run_discovery(Multi(), args(tmp_path, verbose=True, max_repos=2))
    err = capsys.readouterr().err
    assert "[meta]" in err and "[inspect 1]" in err and "eta" in err and "[done]" in err


def test_github_search_with_mock_transport(tmp_path):
    import httpx
    from mpdiscover.providers.github import GitHubProvider

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/search/code":
            return httpx.Response(200, json={"items": [
                {"path": ".claude-plugin/marketplace.json", "repository": {"full_name": "o/r"}},
                {"path": "docs/marketplace.json", "repository": {"full_name": "o/ignored"}}]})
        return httpx.Response(404)

    p = GitHubProvider(token="t", verbose=True, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert list(p.search_candidates(topics=False, seeds=[])) == ["o/r"]


class FakeBatch(Multi):
    """Provider with batch_inspect, to exercise the crawl/checkpoint/accounting path."""
    calls = []

    def batch_inspect(self, names):
        type(self).calls.append(list(names))
        out = {}
        for n in names:
            if n == "a/gone":
                out[n] = {"status": "gone"}
            elif n == "a/flaky":
                out[n] = {"status": "unresolved", "reason": "502"}
            else:
                out[n] = {"status": "ok", "full_name": n, "url": f"https://github.com/{n}", "description": None,
                          "default_branch": "main", "head_sha": "abc", "stars": self.STARS.get(n, 0), "forks_count": 0,
                          "is_fork": False, "archived": False, "private": False, "created_at": "2026-01-01T00:00:00Z",
                          "pushed_at": None, "license": None, "topics": [], "manifest_text": json.dumps(GOOD),
                          "manifest_truncated": False, "has_manifest": True, "manifest_updated_at": None,
                          "has_plugin_json": False, "has_plugins_json": False}
        return out

    def search_candidates(self, **kw):
        yield from ["a/low", "a/high", "a/mid", "a/gone", "a/flaky"]


def test_batch_crawl_accounting_resume_and_seen(tmp_path):
    FakeBatch.calls = []
    m = run_discovery(FakeBatch(), args(tmp_path, resume_hours=24, verbose=False))
    st = m["crawl"]
    assert st["balanced"] and (st["ok"], st["gone"], st["unresolved"]) == (3, 1, 1)
    ids = [x["id"] for x in json.loads((tmp_path / "marketplaces.json").read_text())["marketplaces"]]
    assert len(ids) == 3
    # a full crawl is recorded as the baseline run; nothing is "new"
    seen = json.loads((tmp_path / "seen.json").read_text())
    assert seen["runs"][0]["baseline"] is True and len(seen["entries"]) == 3
    # rerun: ok/gone reused from checkpoint, only the unresolved repo is fetched again
    FakeBatch.calls = []
    run_discovery(FakeBatch(), args(tmp_path, resume_hours=24))
    assert sum(len(c) for c in FakeBatch.calls) == 1 and FakeBatch.calls[0] == ["a/flaky"]
    assert len(json.loads((tmp_path / "seen.json").read_text())["runs"]) == 2


def test_partial_runs_do_not_record_history(tmp_path):
    run_discovery(FakeBatch(), args(tmp_path, resume_hours=24, max_repos=2))
    assert not (tmp_path / "seen.json").exists()


def test_adaptive_ranges_split_until_under_cap():
    import httpx
    from mpdiscover.providers.github import GitHubProvider

    def handler(req: httpx.Request) -> httpx.Response:
        q = req.url.params["q"]
        lo, hi = [int(x) for x in q.split("size:")[1].split("..")]
        # fake world: 3000 results spread evenly over sizes 0..2999, one per byte
        total = max(0, min(hi, 2999) - lo + 1)
        items = [{"path": ".claude-plugin/marketplace.json", "repository": {"full_name": f"o/r{lo + i}"}}
                 for i in range(min(total, 100))]
        return httpx.Response(200, json={"total_count": total, "items": items})

    p = GitHubProvider(token="t", client=httpx.Client(transport=httpx.MockTransport(handler)))
    ranges = list(p._adaptive_ranges("x", 0, 4_000_000))
    assert all(total <= 1000 for _, _, total, _ in ranges)
    assert sum(total for _, _, total, _ in ranges) == 3000  # nothing lost, nothing double-counted


def test_no_search_and_no_history(tmp_path):
    import pytest
    FakeBatch.calls = []
    run_discovery(FakeBatch(), args(tmp_path, resume_hours=24))            # creates candidates.json + baseline
    (tmp_path / "crawl.jsonl").unlink()

    class Boom(FakeBatch):
        def search_candidates(self, **kw):
            raise AssertionError("must not search")

    m = run_discovery(Boom(), args(tmp_path, resume_hours=24, no_search=True, no_history=True))
    assert m["crawl"]["ok"] == 3
    assert len(json.loads((tmp_path / "seen.json").read_text())["runs"]) == 1   # not recorded
    with pytest.raises(SystemExit):
        run_discovery(Boom(), args(tmp_path / "empty", resume_hours=24, no_search=True))


def test_enrich_parsers_and_selection():
    from mpdiscover import enrich as en
    assert en.plugin_base({"source_kind": "relative", "source_target": "./plugins/a/"}) == "plugins/a"
    assert en.plugin_base({"source_kind": "relative", "source_target": "./"}) == ""
    assert en.plugin_base({"source_kind": "relative", "source_target": "../x"}) is None
    assert en.plugin_base({"source_kind": "github", "source_target": "o/r"}) is None
    sk = en.parse_skill_md("---\nname: x\ndescription: Does a thing\n---\n# Body\nhello  world")
    assert sk["name"] == "x" and sk["description"] == "Does a thing" and sk["excerpt"] == "# Body hello world"
    assert en.parse_skill_md("---\nname: [broken\n---\nbody")["excerpt"] == "body"
    mcp = en.parse_mcp_json('{"mcpServers": {"s": {"command": "/usr/bin/npx", "args": ["--token", "SECRET"], "env": {"K": "V"}},'
                            ' "h": {"type": "http", "url": "https://api.example.com/x?k=1"}}}')
    assert mcp[0]["command"] == "npx" and mcp[1]["host"] == "api.example.com" and "SECRET" not in json.dumps(mcp)
    assert en.parse_plugin_json("not json") == {"parse_error": True}
    ms = [{"id": f"github.com/o/r{i}", "plugins": [{"name": "outlook-x" if i == 1 else "p", "source_kind": "relative",
                                                    "source_target": "./", "description": "", "keywords": []},
                                                   {"name": "ext", "source_kind": "github", "source_target": "a/b"}]} for i in range(3)]
    chosen, st = en.select(ms, top=1, match=["outlook"], max_plugins=10)
    assert set(chosen) == {"github.com/o/r0", "github.com/o/r1"} and st["plugins"] == 2


def test_search_ranks_skill_name_matches_above_stars():
    from mpdiscover.search import search
    plugins = [{"marketplace_id": "github.com/o/a", "repo_url": "u", "name": "mail-tools", "description": "x", "keywords": []},
               {"marketplace_id": "github.com/o/b", "repo_url": "u", "name": "other", "description": "Outlook helper", "keywords": []}]
    enrich = {("github.com/o/a", "mail-tools"): {"skills": [{"dir": "d", "name": "outlook-inbox", "description": ""}], "commands": [],
                                                  "agents": [], "mcp_servers": [{"name": "ms", "host": "graph.microsoft.com"}],
                                                  "plugin_json": None}}
    res = search(plugins, {"github.com/o/a": 5, "github.com/o/b": 500}, enrich, ["outlook"])
    assert res["outlook"]["total"] == 2 and res["outlook"]["hits"][0]["name"] == "mail-tools"  # skill-name match outranks stars


def test_interests_and_evaluation_notes_preserve_user_text(tmp_path):
    from mpdiscover.search import parse_interests, render_block, write_evaluation
    got = parse_interests("# c\ntool/splunk: \bsplunk\b\ntechnique/x-y: a|b\nplain term\n")
    assert got[0] == ("tool", "splunk", "\bsplunk\b") and got[1][:2] == ("technique", "x-y") and got[2][0] == "other"
    r = {"total": 1, "marketplaces": 1, "hits": [{"name": "p|q", "marketplace": "o/r", "repo_url": "https://x", "stars": 3,
                                                  "skills": 2, "mcp": ["h.example"], "where": ["name"], "skill_names": ["s1"]}]}
    f = tmp_path / "tool-splunk.md"
    assert write_evaluation(f, "tool", "splunk", render_block("tool", "splunk", "x", r, 5, "2026-01-01"), "2026-01-01")
    assert 'tags: ["tool/splunk", "evaluation"]' in f.read_text(encoding="utf-8")
    f.write_text(f.read_text(encoding="utf-8").replace("- Verdict: ", "- Verdict: KEEP, tested"), encoding="utf-8")
    r["hits"][0]["stars"] = 9
    write_evaluation(f, "tool", "splunk", render_block("tool", "splunk", "x", r, 5, "2026-02-02"), "2026-02-02")
    t = f.read_text(encoding="utf-8")
    assert "Verdict: KEEP, tested" in t and "| 9 |" in t and "2026-02-02" in t and "p\\|q" in t and t.count("mpdiscover:start") == 1


def test_registry_client_follows_the_registry_rules():
    import hashlib
    import httpx
    import pytest
    from mpdiscover.registry import RegistryError, fetch_registry, raw_base, safe_path

    note = b"---\ntag: tool/a\n---\n\nDefinition: A.\n"
    def manifest(**over):
        m = {"version": 2, "facets": ["tool"], "teams": [], "tags": [{"tag": "tool/a", "facet": "tool", "source": "core", "status": "active",
             "replaced_by": None, "definition": "A.", "path": "core/tool/a.md", "hash": hashlib.sha256(note).hexdigest(), "extra": "ignored"}]}
        m.update(over)
        return m
    def client(m, body=note):
        def handler(req):
            if req.url.path.endswith("registry.json"):
                return httpx.Response(200, json=m)
            return httpx.Response(200, content=body)
        return httpx.Client(transport=httpx.MockTransport(handler))

    snap = fetch_registry("https://github.com/o/r", client=client(manifest()))
    assert snap["verified"] and snap["tags"][0]["tag"] == "tool/a" and "extra" not in snap["tags"][0]
    assert raw_base("https://github.com/o/r.git", "v1") == "https://raw.githubusercontent.com/o/r/v1/"
    with pytest.raises(RegistryError, match="unknown manifest version"):
        fetch_registry("https://github.com/o/r", client=client(manifest(version=3)))
    with pytest.raises(RegistryError, match="hash verification failed"):
        fetch_registry("https://github.com/o/r", client=client(manifest(), body=b"tampered"))
    bad = manifest(); bad["tags"][0]["path"] = "../escape.md"
    with pytest.raises(RegistryError, match="unsafe path"):
        fetch_registry("https://github.com/o/r", client=client(bad))
    assert not safe_path(".git/x") and not safe_path("/abs") and not safe_path("a/../b") and safe_path("core/tool/a.md")
    with pytest.raises(RegistryError, match="unsupported registry URL"):
        raw_base("ftp://x")
