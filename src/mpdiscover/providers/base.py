from __future__ import annotations

from typing import Iterable, Optional, Protocol


class Provider(Protocol):
    name: str
    host: str

    def search_candidates(self, *, topics: bool, seeds: list[str]) -> Iterable[str]:
        """Yield candidate repo full names ('owner/repo')."""

    def repo_meta(self, full_name: str) -> Optional[dict]:
        """Normalized repo metadata, or None if gone/private."""

    def fetch_file(self, full_name: str, path: str, ref: str) -> Optional[str]:
        """Text content of a file, or None if absent."""
