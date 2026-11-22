from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def flatten_plugins(marketplaces: list[dict]) -> list[dict]:
    rows = []
    for m in marketplaces:
        for p in m["plugins"]:
            rows.append({"marketplace_id": m["id"], "marketplace_name": m["marketplace_name"],
                         "repo_url": m["repo_url"], **{k: v for k, v in p.items() if k != "raw"}})
    return rows  # preserves marketplace order (stars desc), plugin order within each
