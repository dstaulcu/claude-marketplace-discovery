"""Small helpers for writing third-party text into Markdown notes safely."""
from __future__ import annotations

import json
import re


def safe_text(s) -> str:
    """Neutralize third-party text so it cannot open code fences, comments, wikilinks or math blocks."""
    if not s:
        return ""
    s = str(s).replace("\r", "")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return s.replace("`", "'").replace("[[", "[ [").replace("]]", "] ]").replace("%%", "% %").replace("$$", "$ $")


def one_line(s, n: int = 140) -> str:
    t = " ".join(safe_text(s).split())
    return t if len(t) <= n else t[: n - 1] + "…"


def frontmatter(d: dict) -> str:
    """YAML front matter; values are JSON, which is valid YAML."""
    return "\n".join(["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in d.items()] + ["---"]) + "\n"
