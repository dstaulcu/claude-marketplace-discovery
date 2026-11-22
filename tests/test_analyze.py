import json
import re

import pytest

pytest.importorskip("sklearn")

from mpdiscover.analyze import analyze  # noqa: E402
from mpdiscover.report import render_report  # noqa: E402

TOPICS = {
    "db": "postgres sql database query schema migration index",
    "sec": "security vulnerability scanning owasp audit compliance",
    "ui": "design frontend react css accessibility components",
    "ops": "kubernetes docker deploy monitoring observability incident",
}


def corpus():
    mk = []
    for mi in range(3):
        plugins = []
        for i in range(24):
            topic = list(TOPICS)[i % 4]
            plugins.append({"name": f"{topic}-tool-{mi}-{i}", "description": TOPICS[topic] + f" helper {i}",
                            "version": None, "category": None, "source": "./x", "source_kind": "relative",
                            "source_target": "./x", "author": None, "homepage": None, "keywords": [],
                            "components": {}, "mcp_servers": [], "metadata_depth": "marketplace-only",
                            "raw": {"name": "x", "description": "</script><b>"}})
        mk.append({"id": f"github.com/o/r{mi}", "repo_full_name": f"o/r{mi}", "repo_url": f"https://github.com/o/r{mi}",
                   "stars": 100 - mi, "marketplace_name": f"M{mi}", "owner": {"name": "O"}, "plugin_count": 24,
                   "plugins": plugins, "default_branch": "main", "topics": []})
    return {"generated_at": "t", "marketplaces": mk}


def test_analysis_groups_similar_plugins():
    a = analyze(corpus(), themes=4)
    assert len(a["plugins"]) == 72 and len(a["themes"]) == 4
    # a plugin's nearest neighbours share its topic prefix
    p = a["plugins"][0]
    assert all(a["plugins"][j]["n"].startswith(p["n"].split("-")[0]) for j, _ in p["nb"])
    assert "sql" in {t for q in a["plugins"] for t in q["tech"]}


def test_report_embeds_data_safely():
    a = analyze(corpus(), themes=4)
    a["plugins"][0]["d"] = "</script><img src=x onerror=alert(1)> <!-- x"
    html = render_report(a)
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    assert m and "<img" not in m.group(1)
    assert json.loads(m.group(1))["plugins"][0]["d"].startswith("</script>")
