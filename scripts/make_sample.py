"""Refresh the bundled sample dataset from a real crawl (maintainers only).

    python scripts/make_sample.py [--top 150] [--max-plugins 40] [--out-dir output]

Writes src/mpdiscover/data/sample/{marketplaces.json,enrich.jsonl}: the most-starred marketplaces, their plugin entries
(without the raw manifest copy) and the file-level data (skills, MCP servers) that `enrich` collected for them. It is public
metadata copied from each repository's own marketplace.json, trimmed so the sample stays small and loads in seconds.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--top", type=int, default=120)
ap.add_argument("--gems", type=int, default=30, help="extra low-star, active marketplaces flagged as hidden gems by the analysis")
ap.add_argument("--max-plugins", type=int, default=40)
ap.add_argument("--out-dir", default="output")
a = ap.parse_args()

out = Path(a.out_dir)
dest = Path(__file__).resolve().parent.parent / "src" / "mpdiscover" / "data" / "sample"
dest.mkdir(parents=True, exist_ok=True)

doc = json.loads((out / "marketplaces.json").read_text(encoding="utf-8"))
ranked = sorted(doc["marketplaces"], key=lambda m: (-m.get("stars", 0), m["id"]))
ms = ranked[: a.top]
analysis = out / "analysis.json"
if a.gems and analysis.exists():  # a few real hidden gems and rising marketplaces, so the sample shows every card
    an = json.loads(analysis.read_text(encoding="utf-8"))
    enriched = {json.loads(l)["mid"] for l in (out / "enrich.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    by_id = {m["id"]: m for m in ranked}
    picks = [m for m in sorted(an["marketplaces"], key=lambda m: -m.get("unusual", 0))
             if "gem" in m["reasons"] and m["id"] in enriched and m["id"] in by_id and len(by_id[m["id"]]["plugins"]) >= 2]
    ms += [by_id[m["id"]] for m in picks[: a.gems] if by_id[m["id"]] not in ms]
for m in ms:
    m["plugins"] = [{k: v for k, v in p.items() if k != "raw"} for p in m["plugins"][: a.max_plugins]]
    m["plugin_count"] = len(m["plugins"])
    for k in ("first_seen_run", "first_seen_at"):
        m.pop(k, None)
keep = {m["id"] for m in ms}
(dest / "marketplaces.json").write_text(json.dumps({
    "schema_version": doc["schema_version"], "generated_at": doc["generated_at"], "provider": doc["provider"],
    "sample": True, "count": len(ms), "marketplaces": ms}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

latest: dict[str, dict] = {}
for line in (out / "enrich.jsonl").read_text(encoding="utf-8").splitlines():
    try:
        r = json.loads(line)
    except ValueError:
        continue
    if r.get("status") == "ok" and r["mid"] in keep:
        latest[r["mid"]] = r
names = {m["id"]: {p["name"] for p in m["plugins"]} for m in ms}
with (dest / "enrich.jsonl").open("w", encoding="utf-8", newline="\n") as f:
    for mid, r in latest.items():
        r["plugins"] = [p for p in r["plugins"] if p["name"] in names[mid]]
        f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
print(f"{len(ms)} marketplaces, {sum(len(m['plugins']) for m in ms)} plugins, {len(latest)} with file-level data")
for p in sorted(dest.iterdir()):
    print(f"  {p.name}: {p.stat().st_size / 1e6:.2f} MB")
