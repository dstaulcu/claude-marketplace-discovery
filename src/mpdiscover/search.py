"""Interest search across the whole corpus, using enriched plugin files when available.

Each term is a case-insensitive regex. A plugin's score for a term is a weighted sum of where it matches:
plugin name, keywords, description, skill names/descriptions, command/agent names, MCP server names/hosts.
Ties and near-ties are broken by marketplace stars (popularity), which says nothing about plugin quality.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .enrich import STORE


def load_enrichment(out: Path) -> dict:
    """{(marketplace_id, plugin_name): enriched plugin record}; latest record per marketplace wins."""
    path = out / STORE
    latest: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("status") == "ok":
                latest[r["mid"]] = r
    return {(mid, p["name"]): p for mid, r in latest.items() for p in r["plugins"]}


def _fields(p: dict, e: dict | None) -> list[tuple[str, float, str]]:
    f = [("name", 5.0, p.get("name") or ""), ("keywords", 3.0, " ".join(p.get("keywords") or [])),
         ("description", 2.0, p.get("description") or "")]
    if e:
        pj = e.get("plugin_json") or {}
        f += [("plugin.json", 1.5, f"{pj.get('description') or ''} {' '.join(pj.get('keywords') or [])}"),
              ("skill", 3.0, " ".join((s.get("name") or s.get("dir") or "") for s in e["skills"])),
              ("skill text", 1.0, " ".join((s.get("description") or "") for s in e["skills"])),
              ("command/agent", 2.0, " ".join(e["commands"] + e["agents"])),
              ("mcp", 4.0, " ".join(f"{s.get('name') or ''} {s.get('host') or ''}" for s in e.get("mcp_servers") or []))]
    return f


def search(plugins: list[dict], stars: dict[str, int], enrich: dict, terms: list[str], limit: int = 15) -> dict:
    """Return {term: {"total": n, "marketplaces": n, "hits": [...]}}; hits ranked by score then stars."""
    result = {}
    for t in terms:
        rx = re.compile(t, re.I)
        hits = []
        for p in plugins:
            e = enrich.get((p["marketplace_id"], p["name"]))
            score, where = 0.0, []
            for label, weight, text in _fields(p, e):
                if text and rx.search(text):
                    score += weight
                    where.append(label)
            if score:
                hits.append({"score": score, "stars": stars.get(p["marketplace_id"], 0), "where": where,
                             "marketplace": p["marketplace_id"].split("/", 1)[-1], "repo_url": p["repo_url"],
                             "marketplace_id": p["marketplace_id"],
                             "name": p["name"], "description": p.get("description") or "", "enriched": e is not None,
                             "skills": len(e["skills"]) if e else None,
                             "skill_names": [(s.get("name") or s.get("dir") or "") for s in e["skills"][:4]] if e else [],
                             "mcp": sorted({s.get("host") or s.get("name") or "" for s in (e.get("mcp_servers") or [])})[:4] if e else []})
        hits.sort(key=lambda h: -(h["score"] + math.log10(1 + h["stars"]) * 0.5))
        result[t] = {"total": len(hits), "marketplaces": len({h["marketplace"] for h in hits}), "hits": hits[:limit]}
    return result


# --------------------------------------------------------------------------- interests as projects / techniques / tools
FACETS = ("project", "technique", "tool")
START, END = "<!-- mpdiscover:start -->", "<!-- mpdiscover:end -->"


def parse_interests(text: str) -> list[tuple[str, str, str]]:
    """Lines: `facet/slug: regex` (facet = tool|technique|project) or a bare regex (facet 'other', slug = the regex)."""
    out = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        m = re.match(r"^(tool|technique|project)/([\w.-]+):\s*(.+)$", ln)
        out.append((m.group(1), m.group(2), m.group(3).strip()) if m else ("other", re.sub(r"\W+", "-", ln).strip("-")[:40] or "term", ln))
    return out


def _cell(s, n: int) -> str:
    from .textutil import one_line
    return one_line(s, n).replace("|", "\\|")


def render_block(facet: str, slug: str, regex: str, r: dict, enriched_total: int, now: str) -> str:
    lines = [START,
             f"_Generated {now} by mpdiscover — everything between the markers is replaced on each run; write below the end marker._\n",
             f"**{r['total']:,} plugins in {r['marketplaces']:,} marketplaces** match `{regex.replace('`', chr(39))}`. "
             f"Ranked by where they match (name and skill names count most), then by marketplace stars. "
             f"{enriched_total:,} plugins corpus-wide have file-level data; others match on marketplace metadata only.\n",
             "| Plugin | Marketplace | ★ | Skills | MCP | Matched in | Skill names |", "|---|---|---|---|---|---|---|"]
    for h in r["hits"]:
        lines.append(f"| {_cell(h['name'], 40)} | [{_cell(h['marketplace'], 50)}]({h['repo_url']}) | {h['stars']:,} | "
                     f"{h['skills'] if h['skills'] is not None else '–'} | {_cell(', '.join(x for x in h['mcp'] if x), 50) or '–'} | "
                     f"{', '.join(h['where'])} | {_cell(', '.join(x for x in h['skill_names'] if x), 70) or '–'} |")
    lines.append(END)
    return "\n".join(lines)


def write_evaluation(path: Path, facet: str, slug: str, block: str, now: str) -> bool:
    """Create the note, or replace only the generated block; text outside the markers is never touched."""
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if START in text and END in text:
            head, rest = text.split(START, 1)
            _, tail = rest.split(END, 1)
            new = head + block + tail
        else:
            new = text.rstrip("\n") + "\n\n" + block + "\n"
    else:
        tags = [f"{facet}/{slug}", "evaluation"] if facet in FACETS else ["evaluation"]
        new = (f"---\ntype: evaluation\nfacet: {facet}\ninterest: {json.dumps(slug)}\ntags: {json.dumps(tags)}\n"
               f"status: candidate\n---\n\n# Evaluating: {slug} ({facet})\n\n{block}\n\n## My evaluation\n\n"
               "- Verdict: \n- Fits which project / technique: \n- Next step: \n")
    if path.exists() and path.read_text(encoding="utf-8") == new:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8", newline="\n")
    return True


def interests_text(path: str | None) -> tuple[str, str]:
    """Interests to use and where they came from: the given file, else ./interests.txt, else the bundled starter list."""
    from importlib import resources
    for cand in ([Path(path)] if path else []) + [Path("interests.txt")]:
        if cand.exists():
            return cand.read_text(encoding="utf-8"), str(cand)
    return resources.files("mpdiscover").joinpath("data/interests.example.txt").read_text(encoding="utf-8"), "bundled starter interests"
