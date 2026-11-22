from __future__ import annotations

import base64
import os
import subprocess
import sys
import time
from typing import Iterable, Optional

import httpx

from ..progress import fmt_dur
from ..ratelimit import request_with_retry

API = "https://api.github.com"
MARKETPLACE_PATH = ".claude-plugin/marketplace.json"


def resolve_token() -> Optional[str]:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# Query shards used to get past the 1000-result cap on code search.
MAX_SIZE = 4_000_000  # bytes; larger marketplace.json files are vanishingly rare


class GitHubProvider:
    name = "github"
    host = "github.com"

    def __init__(self, token: Optional[str] = None, verbose: bool = False, client: Optional[httpx.Client] = None):
        self.verbose = verbose
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "mpdiscover"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.token = token
        self.client = client or httpx.Client(headers=headers, timeout=30)

    def _get(self, url: str, **kw) -> httpx.Response:
        return request_with_retry(self.client, "GET", url, verbose=self.verbose, **kw)

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(msg, file=sys.stderr)

    def _adaptive_ranges(self, base: str, lo: int, hi: int):
        """Yield (lo, hi, total_count, first_page_response) for size ranges holding <= 1000 results each,
        splitting any range that would hit GitHub's 1000-result cap."""
        r = self._get(f"{API}/search/code", params={"q": f"{base} size:{lo}..{hi}", "per_page": 100, "page": 1})
        if r.status_code != 200:
            self._log(f"[search] size:{lo}..{hi}: HTTP {r.status_code}")
            return
        doc = r.json()
        total = doc.get("total_count", len(doc.get("items", [])))
        if total == 0:
            return
        if total <= 1000 or lo >= hi:
            yield lo, hi, total, r
            return
        mid = (lo + hi) // 2
        yield from self._adaptive_ranges(base, lo, mid)
        yield from self._adaptive_ranges(base, mid + 1, hi)

    def _paged_code_search(self, q: str, first=None) -> Iterable[str]:
        for page in range(1, 11):
            if page == 1 and first is not None:
                r = first
            else:
                r = self._get(f"{API}/search/code", params={"q": q, "per_page": 100, "page": page})
            if r.status_code != 200:
                self._log(f"code search '{q}' page {page}: HTTP {r.status_code}")
                return
            items = r.json().get("items", [])
            self._log(f"[search]   page {page}: {len(items)} hits")
            for it in items:
                if it.get("path") == MARKETPLACE_PATH:
                    yield it["repository"]["full_name"]
            if len(items) < 100:
                return

    def search_candidates(self, *, topics: bool = True, seeds: list[str] | None = None) -> Iterable[str]:
        seen: set[str] = set()

        def emit(name: str):
            key = name.lower()
            if key not in seen:
                seen.add(key)
                return True
            return False

        for seed in seeds or []:
            if "/" in seed:
                if emit(seed):
                    yield seed
            else:
                for n in self._paged_code_search(f"filename:marketplace.json path:.claude-plugin user:{seed}"):
                    if emit(n):
                        yield n
        if not self.token:
            self._log("no token: GitHub code search requires auth; skipping code search")
        else:
            base = "filename:marketplace.json path:.claude-plugin"
            t_start = time.monotonic()
            leaves = 0
            for lo, hi, total, first in self._adaptive_ranges(base, 0, MAX_SIZE):
                leaves += 1
                before = len(seen)
                self._log(f"[search] size:{lo}..{hi} ({total} results) ...")
                for n in self._paged_code_search(f"{base} size:{lo}..{hi}", first):
                    if emit(n):
                        yield n
                self._log(f"[search] range {leaves} done: +{len(seen) - before} new, {len(seen)} total | "
                          f"elapsed {fmt_dur(time.monotonic() - t_start)}")
            self._log("[search] note: code search indexes new repos with a delay, so very recent "
                      "marketplaces may appear only on later runs")
        if topics:
            for t in ("claude-code-marketplace", "claude-code-plugins", "claude-code-plugin-marketplace"):
                self._log(f"[search] topic:{t} ({len(seen)} candidates so far)")
                for page in range(1, 11):
                    r = self._get(f"{API}/search/repositories",
                                  params={"q": f"topic:{t}", "per_page": 100, "page": page})
                    if r.status_code != 200:
                        break
                    items = r.json().get("items", [])
                    for it in items:
                        if emit(it["full_name"]):
                            yield it["full_name"]
                    if len(items) < 100:
                        break

    def repo_meta(self, full_name: str) -> Optional[dict]:
        r = self._get(f"{API}/repos/{full_name}")
        if r.status_code != 200:
            return None
        d = r.json()
        if d.get("private") or d.get("disabled"):
            return None
        return {
            "full_name": d["full_name"], "url": d["html_url"], "description": d.get("description"),
            "default_branch": d.get("default_branch", "main"), "stars": d.get("stargazers_count", 0),
            "forks_count": d.get("forks_count", 0), "is_fork": bool(d.get("fork")),
            "archived": bool(d.get("archived")), "pushed_at": d.get("pushed_at"),
            "license": (d.get("license") or {}).get("spdx_id"), "topics": d.get("topics", []),
        }

    def fetch_file(self, full_name: str, path: str, ref: str) -> Optional[str]:
        r = self._get(f"{API}/repos/{full_name}/contents/{path}", params={"ref": ref})
        if r.status_code != 200:
            return None
        d = r.json()
        if isinstance(d, dict) and d.get("encoding") == "base64":
            return base64.b64decode(d["content"]).decode("utf-8", "replace")
        return None

    def head_sha(self, full_name: str, ref: str) -> Optional[str]:
        r = self._get(f"{API}/repos/{full_name}/commits/{ref}",
                      headers={"Accept": "application/vnd.github.sha"})
        return r.text.strip() if r.status_code == 200 else None


# --------------------------------------------------------------------------- GraphQL batch inspection
GQL_REPO_FIELDS = """
  nameWithOwner url description stargazerCount forkCount isFork isArchived isPrivate createdAt pushedAt
  licenseInfo { spdxId }
  repositoryTopics(first: 20) { nodes { topic { name } } }
  defaultBranchRef { name target { ... on Commit { oid
      history(first: 1, path: ".claude-plugin/marketplace.json") { nodes { committedDate } } } } }
  mf: object(expression: "HEAD:.claude-plugin/marketplace.json") { ... on Blob { text isTruncated byteSize } }
  pj: object(expression: "HEAD:.claude-plugin/plugin.json") { oid }
  pa: object(expression: "HEAD:plugins.json") { oid }
  pb: object(expression: "HEAD:.claude-plugin/plugins.json") { oid }
"""


class GqlTransient(Exception):
    pass


def _norm_repo(node: dict) -> dict:
    ref = node.get("defaultBranchRef") or {}
    target = ref.get("target") or {}
    hist = ((target.get("history") or {}).get("nodes") or [])
    mf = node.get("mf") or None
    return {
        "status": "ok", "full_name": node["nameWithOwner"], "url": node["url"], "description": node.get("description"),
        "default_branch": ref.get("name") or "main", "head_sha": target.get("oid"),
        "stars": node.get("stargazerCount", 0), "forks_count": node.get("forkCount", 0),
        "is_fork": bool(node.get("isFork")), "archived": bool(node.get("isArchived")),
        "private": bool(node.get("isPrivate")), "created_at": node.get("createdAt"), "pushed_at": node.get("pushedAt"),
        "license": (node.get("licenseInfo") or {}).get("spdxId"),
        "topics": [n["topic"]["name"] for n in (node.get("repositoryTopics") or {}).get("nodes", [])],
        "manifest_text": mf.get("text") if mf else None,
        "manifest_truncated": bool(mf and (mf.get("isTruncated") or (mf.get("text") is None))),
        "has_manifest": mf is not None,
        "manifest_updated_at": hist[0]["committedDate"] if hist else None,
        "has_plugin_json": bool(node.get("pj")), "has_plugins_json": bool(node.get("pa") or node.get("pb")),
    }


def _gql_batch_inspect(self, names: list[str]) -> dict[str, dict]:
    """Inspect many repos with one GraphQL query each. Never turns a transient failure into 'gone':
    transient problems retry, then split the batch; irrecoverable singles are 'unresolved'."""
    out: dict[str, dict] = {}
    self._gql_into(list(names), out)
    return out


def _gql_into(self, names: list[str], out: dict) -> None:
    if not names:
        return
    valid = [n for n in names if n.count("/") == 1 and all(n.split("/"))]
    for n in names:
        if n not in valid:
            out[n] = {"status": "gone", "reason": "invalid name"}
    if not valid:
        return
    try:
        data, errors = self._gql_once(valid)
    except GqlTransient as e:
        if len(valid) == 1:
            out[valid[0]] = {"status": "unresolved", "reason": str(e)}
            return
        mid = len(valid) // 2
        self._log(f"[graphql] splitting batch of {len(valid)} after: {e}")
        self._gql_into(valid[:mid], out)
        self._gql_into(valid[mid:], out)
        return
    err_by_alias: dict[str, list[dict]] = {}
    for e in errors:
        path = e.get("path") or []
        if path:
            err_by_alias.setdefault(str(path[0]), []).append(e)
    for i, n in enumerate(valid):
        node = data.get(f"r{i}")
        if node:
            out[n] = _norm_repo(node)
        elif any(e.get("type") == "NOT_FOUND" for e in err_by_alias.get(f"r{i}", [])):
            out[n] = {"status": "gone", "reason": "not found"}
        else:
            out[n] = {"status": "unresolved", "reason": "; ".join(e.get("message", "?") for e in err_by_alias.get(f"r{i}", [])) or "null result"}


def _gql_once(self, names: list[str], tries: int = 4):
    decl = ", ".join(f"$o{i}: String!, $n{i}: String!" for i in range(len(names)))
    body = " ".join(f"r{i}: repository(owner: $o{i}, name: $n{i}) {{ {GQL_REPO_FIELDS} }}" for i in range(len(names)))
    query = f"query({decl}) {{ rateLimit {{ cost remaining resetAt }} {body} }}"
    variables = {}
    for i, n in enumerate(names):
        o, r = n.split("/")
        variables[f"o{i}"], variables[f"n{i}"] = o, r
    return self._gql_post(query, variables, tries)


def _gql_post(self, query: str, variables: dict, tries: int = 4):
    """POST one GraphQL query with retries; returns (data, errors) or raises GqlTransient."""
    last = "unknown"
    for attempt in range(tries):
        try:
            resp = request_with_retry(self.client, "POST", f"{API}/graphql", verbose=self.verbose, timeout=90,
                                      json={"query": query, "variables": variables})
        except httpx.HTTPError as e:
            last = f"transport: {e.__class__.__name__}"
            time.sleep(min(2 ** attempt, 20))
            continue
        if resp.status_code == 401:
            raise SystemExit("GitHub rejected the token (401) for GraphQL")
        if resp.status_code != 200:
            last = f"HTTP {resp.status_code}"
            time.sleep(min(2 ** attempt * 2, 30))
            continue
        try:
            doc = resp.json()
        except ValueError:
            last = "bad JSON"
            continue
        errors = doc.get("errors") or []
        if any(e.get("type") == "RATE_LIMITED" for e in errors):
            self._sleep_until_reset((doc.get("data") or {}).get("rateLimit"))
            last = "rate limited"
            continue
        data = doc.get("data")
        if not isinstance(data, dict):
            last = "no data: " + "; ".join(e.get("message", "?") for e in errors)[:120]
            continue
        rl = data.get("rateLimit") or {}
        self._rl = rl
        if rl.get("remaining") is not None and rl["remaining"] < 30:
            self._sleep_until_reset(rl)
        return data, errors
    raise GqlTransient(last)


def _sleep_until_reset(self, rl) -> None:
    from datetime import datetime, timezone
    wait = 60.0
    try:
        t = datetime.strptime(rl["resetAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        wait = max(5.0, (t - datetime.now(timezone.utc)).total_seconds() + 2)
    except (KeyError, TypeError, ValueError):
        pass
    self._log(f"[graphql] rate limit low; sleeping {int(wait)}s until reset")
    time.sleep(min(wait, 3700))


GitHubProvider.batch_inspect = _gql_batch_inspect
GitHubProvider._gql_into = _gql_into
GitHubProvider._gql_once = _gql_once
GitHubProvider._gql_post = _gql_post
GitHubProvider.gql = _gql_post
GitHubProvider._sleep_until_reset = _sleep_until_reset
