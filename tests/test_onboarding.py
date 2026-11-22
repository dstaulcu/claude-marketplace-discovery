import json
import re

import jsonschema

from mpdiscover import onboarding
from mpdiscover.search import interests_text, parse_interests


def test_bundled_starter_interests_are_valid():
    text, source = interests_text(None)
    parsed = parse_interests(text)
    assert len(parsed) >= 15 and all(f in ("tool", "technique", "project") for f, _s, _r in parsed)
    for _f, _s, rx in parsed:
        re.compile(rx, re.I)  # every starter rule is a valid regex
    assert len({(f, s) for f, s, _r in parsed}) == len(parsed)  # no duplicate tags


def test_interests_prefers_local_file_then_falls_back(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert interests_text(None)[1] == "bundled starter interests"
    (tmp_path / "interests.txt").write_text("tool/x: x\n", encoding="utf-8")
    assert interests_text(None) == ("tool/x: x\n", "interests.txt")
    (tmp_path / "other.txt").write_text("tool/y: y\n", encoding="utf-8")
    assert interests_text("other.txt")[0] == "tool/y: y\n"


def test_sample_dataset_is_complete_and_schema_valid(tmp_path):
    onboarding._copy_sample(tmp_path)
    doc = json.loads((tmp_path / "marketplaces.json").read_text(encoding="utf-8"))
    from importlib import resources
    schema = json.loads(resources.files("mpdiscover").joinpath("schemas/marketplaces.schema.json").read_text(encoding="utf-8"))
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))
    assert not errs, errs[:3]
    assert doc["sample"] is True and len(doc["marketplaces"]) >= 100
    plugins = json.loads((tmp_path / "plugins.json").read_text(encoding="utf-8"))
    assert len(plugins) == sum(len(m["plugins"]) for m in doc["marketplaces"])
    enriched = [json.loads(line) for line in (tmp_path / "enrich.jsonl").read_text(encoding="utf-8").splitlines()]
    assert enriched and all(r["status"] == "ok" for r in enriched)
    assert all("raw" not in p for m in doc["marketplaces"] for p in m["plugins"])  # the sample carries no raw manifest copies


def test_public_data_files_carry_no_personal_markers():
    from importlib import resources
    base = resources.files("mpdiscover").joinpath("data")
    blobs = [base.joinpath("interests.example.txt").read_text(encoding="utf-8"),
             base.joinpath("sample/marketplaces.json").read_text(encoding="utf-8")]
    for blob in blobs:
        for needle in ("dstaulcu", "boosters", "obsidian-onprem", "splunkbase-catalog", "tag-registry-client"):
            assert needle not in blob.lower(), needle


def test_doctor_runs_without_network(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("mpdiscover.providers.github.resolve_token", lambda: None)
    class A:  # minimal argparse namespace
        out_dir = str(tmp_path)
    code = onboarding.cmd_doctor(A())
    out = capsys.readouterr().out
    assert "GitHub token" in out and "quickstart --sample" in out and code in (0, 1)
