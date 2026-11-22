"""Read-only client for a tag registry (https://github.com/dstaulcu/tag-registry, manifest version 2).

Follows the registry's own client rules (docs/building-clients.md): refuse unknown manifest versions, reject unsafe
paths, verify every note against its SHA-256 and abort the whole run on any mismatch, read `facet`/`source` from the
manifest (never from `path`), ignore unknown fields. No registry is built in: the caller names the URL.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

import httpx

KNOWN_VERSIONS = (2,)
TAG_RX = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*/[a-z0-9]+(-[a-z0-9]+)*$")
STATUSES = ("active", "proposed", "deprecated")


class RegistryError(Exception):
    pass


def raw_base(url: str, ref: str | None = None) -> str:
    """https://github.com/<owner>/<repo>[.git] -> its raw-content base; any other http(s) URL is used as the base."""
    u = url.strip().rstrip("/")
    m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?$", u)
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{ref or 'HEAD'}/"
    if not re.match(r"^https?://", u):
        raise RegistryError(f"unsupported registry URL: {url!r}")
    return u + "/"


def safe_path(path) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or re.match(r"^[A-Za-z]:", path):
        return False
    return all(seg and seg != ".." and not seg.startswith(".") for seg in path.split("/"))


def validate_manifest(m) -> None:
    if not isinstance(m, dict):
        raise RegistryError("manifest is not an object")
    if m.get("version") not in KNOWN_VERSIONS:
        raise RegistryError(f"unknown manifest version {m.get('version')!r}; this client knows {list(KNOWN_VERSIONS)}")
    if not isinstance(m.get("facets"), list) or not isinstance(m.get("tags"), list) or not isinstance(m.get("teams", []), list):
        raise RegistryError("manifest needs facets[], tags[] and (optionally) teams[]")
    facets = set(m["facets"])
    for t in m["tags"]:
        if not isinstance(t, dict) or not isinstance(t.get("tag"), str) or not TAG_RX.match(t["tag"]):
            raise RegistryError(f"bad tag entry: {str(t)[:80]}")
        if t.get("facet") not in facets:
            raise RegistryError(f"tag {t['tag']} uses a facet that is not listed")
        if not safe_path(t.get("path")):
            raise RegistryError(f"unsafe path for {t['tag']}: {t.get('path')!r}")
        if t.get("status") not in STATUSES:
            raise RegistryError(f"tag {t['tag']} has unknown status {t.get('status')!r}")


def fetch_registry(url: str, *, ref: str | None = None, verify: bool = True, client: httpx.Client | None = None) -> dict:
    """Fetch + validate (+ verify) one registry and return a snapshot the report embeds. Raises RegistryError."""
    base = raw_base(url, ref)
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "cc-marketplace-discover"})
    try:
        r = client.get(base + "registry.json")
        if r.status_code != 200:
            raise RegistryError(f"registry.json: HTTP {r.status_code}")
        try:
            m = r.json()
        except ValueError as e:
            raise RegistryError("registry.json is not valid JSON") from e
        validate_manifest(m)
        bad = []
        if verify:
            for t in m["tags"]:
                n = client.get(base + t["path"])
                if n.status_code != 200 or hashlib.sha256(n.content).hexdigest() != t.get("hash"):
                    bad.append(t["tag"])
            if bad:
                raise RegistryError(f"hash verification failed for {len(bad)} note(s): {', '.join(bad[:5])}; nothing was applied")
        return {
            "source_url": url, "base": base, "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "version": m["version"], "verified": bool(verify), "facets": [str(f) for f in m["facets"]],
            "teams": [{k: t.get(k) for k in ("id", "name", "description", "level", "parent", "example")} for t in m.get("teams", [])],
            "tags": [{"tag": t["tag"], "facet": t["facet"], "source": t.get("source") or "core", "status": t["status"],
                      "replaced_by": t.get("replaced_by"), "definition": (t.get("definition") or "")[:300],
                      "path": t["path"], "hash": t.get("hash")} for t in m["tags"]],
        }
    except httpx.HTTPError as e:
        raise RegistryError(f"network error: {e.__class__.__name__}") from e
    finally:
        if own:
            client.close()
