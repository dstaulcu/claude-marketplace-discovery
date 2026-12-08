# Development

For contributors and maintainers. Start with the [README](../README.md) and [how it works](how-it-works.md).

## Set up

```
git clone https://github.com/dstaulcu/claude-marketplace-discovery
cd claude-marketplace-discovery
pip install -e ".[dev,analysis]"
```

Python 3.10 or newer is required (`pyproject.toml`). CI runs 3.11 and 3.12.

## Test

```
pytest
```

- Unit tests (`tests/test_core.py`, `test_analyze.py`, `test_onboarding.py`) need no network and no token.
- Browser tests (`tests/test_ui.py`) use Playwright with Microsoft Edge and a built sample report. They skip when either is
  missing. They cover the welcome banner, filters, chips, the skill browser and the tour: every step is visible and each
  highlight covers its target.
- CI (`.github/workflows/ci.yml`) runs `pytest` and `cc-marketplace-discover quickstart --sample --no-open` on Ubuntu and
  Windows with Python 3.11 and 3.12.

## Refresh the sample and the demo

```
python scripts/make_sample.py      # rebuild src/mpdiscover/data/sample from a real crawl in ./output
python scripts/record_demo.py      # re-record docs/demo; needs: playwright install ffmpeg
```

`docs/` is served by GitHub Pages, so `docs/demo/index.html` is the public tour page. The sample and the demo contain public
metadata only. Do not point either script at output that includes personal interests.

## Where things are

See "Repo layout" in the [README](../README.md#repo-layout). The report is one template file,
`src/mpdiscover/templates/report.html`, with data inserted at build time by `report.py`.

## Releases

No release has been tagged yet. The version number is in two places and must match: `version` in `pyproject.toml` and
`__version__` in `src/mpdiscover/__init__.py`. The output files carry their own `SCHEMA_VERSION` in the same file.

Checklist for a release:

1. Compare the README, `docs/how-it-works.md` and the diagrams with the changes since the last release tag. Fix anything that
   is now wrong or missing.
2. Add an entry to [CHANGELOG.md](../CHANGELOG.md). Start it with a one-line summary for users, then the technical detail.
3. Bump the version in both places.
4. Run `pytest` and `cc-marketplace-discover quickstart --sample --no-open`.
5. Open a pull request. Put the proposed GitHub repository description in the pull request body, and list anything you were
   unsure about.
6. After it merges, tag the merge commit `vX.Y.Z`.
