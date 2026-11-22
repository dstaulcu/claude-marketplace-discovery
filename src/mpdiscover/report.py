"""Render the analysis into one self-contained HTML report (no server, no CDN)."""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path


def render_report(analysis: dict) -> str:
    tpl = resources.files("mpdiscover").joinpath("templates/report.html").read_text(encoding="utf-8")
    payload = json.dumps(analysis, ensure_ascii=False, separators=(",", ":"))
    # keep third-party text from closing the <script> element or opening an HTML comment
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026") \
                     .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return tpl.replace("/*__DATA__*/", payload, 1)


def write_report(analysis: dict, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_report(analysis), encoding="utf-8", newline="\n")
