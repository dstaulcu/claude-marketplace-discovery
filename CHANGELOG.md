# Changelog

## 0.1.0 (unreleased)

**For users:** find Claude Code plugins you didn't know existed, and explore them in one searchable report that opens from your
own computer.

Technical detail:

- `discover` finds public repositories with a valid `.claude-plugin/marketplace.json` through GitHub code search (split by file
  size to pass the 1,000-result cap) and topic search, inspects them in GraphQL batches of 30, and writes `marketplaces.json`,
  `plugins.json`, `rejected.json` and `run-manifest.json`. Results are checkpointed to `crawl.jsonl` and the crawl accounting
  must balance. Full crawls (`--max-repos 0`) are recorded in `seen.json`; the first is the baseline.
- `enrich` reads `plugin.json`, `.mcp.json`, `skills/`, `commands/` and `agents/` listings and each `SKILL.md`'s header and
  opening text through the GitHub API. No plugin code is downloaded.
- `build-report` writes one self-contained `report.html`: search, tag filters, skill browser, themes, a 2-D map, and rising,
  hidden-gem, unusual and new-this-run views. Interests come from `interests.txt` or the bundled starter list. An optional tag
  registry can be followed with `--registry`; every note is checked against its SHA-256.
- `search` ranks plugins for interests from the command line and can write Markdown notes.
- `quickstart [--sample]` and `doctor` for first-time use; a bundled sample needs no GitHub token.
- A two-minute guided tour in the report, and a recorded, captioned version in `docs/demo` (GitHub Pages).
- Documentation is layered for users, administrators and developers, with sequence diagrams in `docs/how-it-works.md`.
