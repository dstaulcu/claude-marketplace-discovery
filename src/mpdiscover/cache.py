"""Candidate cache: remembers search results + repo metadata between runs."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION
from .output import load_json, write_json_atomic

FILENAME = "candidates.json"


class CandidateCache:
    def __init__(self, out_dir: Path, provider: str, params: dict):
        self.path = out_dir / FILENAME
        self.provider = provider
        self.params = params
        self.names: list[str] = []
        self.metas: dict[str, dict | None] = {}  # None = gone/private (don't refetch)
        self.search_complete = False
        self.searched_at: str | None = None

    def load(self) -> bool:
        """Load a compatible cache; return True if one was used."""
        doc = load_json(self.path)
        if (not isinstance(doc, dict) or doc.get("provider") != self.provider
                or doc.get("search_params") != self.params):
            return False
        self.names = list(doc.get("names", []))
        self.metas = dict(doc.get("metas", {}))
        self.search_complete = bool(doc.get("search_complete"))
        self.searched_at = doc.get("searched_at")
        return True

    def age_text(self) -> str:
        if not self.searched_at:
            return "unknown age"
        t = datetime.strptime(self.searched_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - t).total_seconds() / 3600
        return f"{hours:.1f}h old" if hours < 48 else f"{hours / 24:.1f}d old"

    def save(self) -> None:
        write_json_atomic(self.path, {
            "schema_version": SCHEMA_VERSION, "provider": self.provider,
            "search_params": self.params, "search_complete": self.search_complete,
            "searched_at": self.searched_at,
            "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "count": len(self.names), "names": self.names, "metas": self.metas})
