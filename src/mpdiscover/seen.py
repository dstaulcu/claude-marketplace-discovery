"""History of what each run has seen: first-seen run/time per marketplace and a star-snapshot trail.

Only *full* crawls (--max-repos 0) are recorded as runs, so partial development runs can't make
the long tail look "new" later. The first recorded run is the BASELINE: nothing in it is "new".
"""
from __future__ import annotations

from pathlib import Path

from .output import load_json, write_json_atomic

FILENAME = "seen.json"
MAX_HISTORY = 60


def load(out: Path) -> dict:
    doc = load_json(out / FILENAME)
    if not isinstance(doc, dict) or "runs" not in doc:
        return {"runs": [], "entries": {}}
    return doc


def annotate(entries: list[dict], seen: dict) -> None:
    """Attach first_seen_* from existing history (no mutation of history)."""
    for e in entries:
        s = seen["entries"].get(e["id"])
        e["first_seen_run"] = s["first_run"] if s else None
        e["first_seen_at"] = s["first_seen_at"] if s else None


def record_run(out: Path, entries: list[dict], now: str, seen: dict) -> dict:
    run = len(seen["runs"])
    seen["runs"].append({"id": run, "at": now, "baseline": run == 0, "marketplaces": len(entries)})
    for e in entries:
        s = seen["entries"].setdefault(e["id"], {"first_run": run, "first_seen_at": now, "stars_history": []})
        s["stars_history"] = (s["stars_history"] + [[now, e["stars"]]])[-MAX_HISTORY:]
    write_json_atomic(out / FILENAME, seen)
    return seen["runs"][-1]
