"""First-run helpers: `doctor` (is this machine ready?) and `quickstart` (one command from nothing to a report)."""
from __future__ import annotations

import importlib
import json
import shutil
import sys
import webbrowser
from importlib import resources
from pathlib import Path

from .output import flatten_plugins, write_json_atomic


def _line(state: str, name: str, detail: str = "") -> None:
    print(f"  {state:<5} {name}" + (f": {detail}" if detail else ""))


def cmd_doctor(args) -> int:
    """Check everything quickstart needs and say how to fix what is missing. Never prints the token."""
    problems = 0
    print("cc-marketplace-discover doctor\n")
    v = sys.version_info
    if v >= (3, 10):
        _line("ok", "python", f"{v.major}.{v.minor}.{v.micro}")
    else:
        problems += 1
        _line("FAIL", "python", f"{v.major}.{v.minor} found, 3.10+ needed")
    for mod, extra in (("httpx", ""), ("jsonschema", ""), ("yaml", "")):
        try:
            importlib.import_module(mod)
            _line("ok", mod)
        except ImportError:
            problems += 1
            _line("FAIL", mod, "missing: pip install -e .")
    try:
        import sklearn  # noqa: F401
        _line("ok", "scikit-learn", "needed for the report")
    except ImportError:
        problems += 1
        _line("FAIL", "scikit-learn", 'missing: pip install -e ".[analysis]"')

    from .providers.github import resolve_token
    tok = resolve_token()
    if not tok:
        _line("warn", "GitHub token", "none found. Live crawling needs one: run `gh auth login` or set GITHUB_TOKEN. "
                                       "`quickstart --sample` works without it.")
    else:
        _line("ok", "GitHub token", "found (not shown)")
        try:
            import httpx
            r = httpx.get("https://api.github.com/rate_limit", headers={"Authorization": f"Bearer {tok}"}, timeout=15)
            if r.status_code == 200:
                res = r.json()["resources"]
                _line("ok", "rate limits", ", ".join(f"{k} {res[k]['remaining']}/{res[k]['limit']}" for k in ("core", "graphql", "code_search") if k in res))
            else:
                problems += 1
                _line("FAIL", "GitHub API", f"HTTP {r.status_code}: the token was rejected")
        except Exception as e:  # network down, proxy, ...
            _line("warn", "GitHub API", f"could not reach it ({e.__class__.__name__})")

    out = Path(args.out_dir)
    try:
        out.mkdir(parents=True, exist_ok=True)
        (out / ".write-test").write_text("x")
        (out / ".write-test").unlink()
        _line("ok", "output folder", str(out.resolve()))
    except OSError as e:
        problems += 1
        _line("FAIL", "output folder", f"not writable: {e}")

    try:
        import playwright  # noqa: F401
        _line("ok", "playwright", "optional: UI tests and the demo recorder")
    except ImportError:
        _line("info", "playwright", "optional; only for the demo recorder and UI tests (pip install -e \".[dev]\")")
    print("\n" + ("Ready." if not problems else f"{problems} problem(s) to fix first."))
    return 1 if problems else 0


def _copy_sample(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    base = resources.files("mpdiscover").joinpath("data/sample")
    for name in ("marketplaces.json", "enrich.jsonl"):
        (out / name).write_bytes(base.joinpath(name).read_bytes())
    doc = json.loads((out / "marketplaces.json").read_text(encoding="utf-8"))
    write_json_atomic(out / "plugins.json", flatten_plugins(doc["marketplaces"]))


def cmd_quickstart(args) -> int:
    """Sample data -> report in about a minute, or a small live crawl -> report in about ten."""
    from .cli import main as run

    out = Path(args.out_dir or ("output-sample" if args.sample else "output"))
    if args.sample:
        print(f"[1/2] copying the bundled sample ({'150 marketplaces, public metadata'}) to {out}/")
        _copy_sample(out)
        steps = 2
    else:
        from .providers.github import resolve_token
        if not resolve_token():
            print("No GitHub token found. Run `gh auth login` (or set GITHUB_TOKEN), or try `quickstart --sample`.", file=sys.stderr)
            return 2
        if args.count < 30:
            print(f"--count {args.count} is too small to analyse; using 30.")
        n = str(max(args.count, 30))
        print(f"[1/3] finding the first {n} marketplaces on GitHub (a quick look, not the most-starred; see `discover` for a full crawl)")
        if run(["discover", "--order", "discovery", "--max-repos", n, "--out-dir", str(out), "-v"]):
            return 1
        print(f"[2/3] reading plugin.json / .mcp.json / SKILL.md metadata for those marketplaces (no code is downloaded)")
        if run(["enrich", "--input", str(out / "marketplaces.json"), "--top", n, "-v"]):
            return 1
        steps = 3
    print(f"[{steps}/{steps}] analysing and building the report")
    cmd = ["build-report", "--input", str(out / "marketplaces.json"), "--out", str(out / "report.html"),
           "--analysis-out", str(out / "analysis.json")]
    if args.sample:  # a neutral starter list, even if you keep personal interests in ./interests.txt
        (out / "interests.example.txt").write_text(resources.files("mpdiscover").joinpath("data/interests.example.txt").read_text(encoding="utf-8"), encoding="utf-8")
        cmd += ["--interests", str(out / "interests.example.txt")]
    for url in args.registry or []:
        cmd += ["--registry", url]
    if run(cmd):
        return 1
    report = (out / "report.html").resolve()
    print(f"\nDone. Open: {report}")
    if not args.no_open:
        webbrowser.open(report.as_uri())
    print("In the report, press \"Take the tour\" for a two-minute walkthrough.")
    return 0
