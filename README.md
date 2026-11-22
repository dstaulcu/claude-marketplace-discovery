# Claude Code marketplace discovery

Find what is out there in the Claude Code plugin ecosystem. This tool discovers public GitHub repositories that host a
Claude Code marketplace (a valid `.claude-plugin/marketplace.json`), reads small metadata files from their plugins, and turns
the result into **one interactive report** you can open from disk: search plugins, filter by tag, read what each skill does,
and spot rising, unusual and hidden-gem marketplaces.

![Skill browser](docs/demo/steps/05-skills.jpg)

**See it first:** watch the [captioned two-minute tour](https://dstaulcu.github.io/claude-marketplace-discovery/demo/)
(or run the quickstart below and press *Take the tour* in the report). After cloning, `docs/demo/index.html` also opens offline.

## Try it in two minutes (no GitHub token needed)

```
pip install -e ".[analysis]"
cc-marketplace-discover quickstart --sample
```

That copies a small bundled sample (about 120 marketplaces of real public metadata), builds the report and opens it.
In the report, press **Take the 2-minute tour**.

## Use live data

```
cc-marketplace-discover doctor          # checks python, packages, your GitHub token and rate limits
cc-marketplace-discover quickstart      # looks at the first 150 marketplaces it finds, then builds the report
```

You need a GitHub token (GitHub code search requires one): run `gh auth login`, or set `GITHUB_TOKEN`.
`quickstart --count 400` looks at more. For the whole ecosystem (tens of thousands of repositories, a few hours,
resumable) see [Full crawl](docs/methodology.md#full-crawl).

## What you can do in the report

- **Search** names, descriptions, keywords and the opening lines of every skill.
- **Pick a tag** (a tool such as `github`, a technique such as `code-review`) to narrow everything at once, then read the
  matching skills, best matches first, with a link to the full `SKILL.md`.
- **Quick views:** rising marketplaces (stars per day of age), hidden gems (small but active), unusual plugins
  (unlike anything else), plugins that ship skills or MCP servers.
- **Make it yours:** edit `interests.txt` (start from the bundled starter list), or define local tags in the report and
  export them. Optionally connect a [tag registry](https://github.com/dstaulcu/tag-registry) so your tags match a shared vocabulary.

## How it works

```
discover  ->  enrich  ->  build-report  ->  report.html
GitHub search     plugin.json, .mcp.json,     themes, map, novelty signals,
+ marketplace.json  skills/ SKILL.md           your tags
```

- **discover** finds repositories with a valid `.claude-plugin/marketplace.json` and writes JSON inventories.
- **enrich** reads small metadata files inside each plugin folder through the GitHub API. **No plugin code is downloaded or run.**
- **build-report** analyses names and descriptions (themes, similarity, a 2-D map) and writes a single self-contained HTML file.

Details, definitions and limits are in [docs/methodology.md](docs/methodology.md).

## Commands

| Command | What it does |
|---|---|
| `quickstart [--sample]` | One command from nothing to an open report |
| `doctor` | Check that this machine is ready |
| `discover` | Search GitHub and write `marketplaces.json`, `plugins.json`, `rejected.json` |
| `enrich` | Read plugin files (skills, MCP servers) for the marketplaces you care about |
| `build-report` | Analyse and write `report.html` (`--registry URL` adds a tag registry; `--render-only` is fast) |
| `search` | Rank plugins for your interests from the command line; `--note` and `--eval-dir` write Markdown |
| `validate`, `merge` | Check or combine `marketplaces.json` files |

Run any command with `--help`. Outputs go to `output/` (gitignored) and are written atomically.

## Development

```
pip install -e ".[dev,analysis]"
pytest                                    # unit tests; the browser tests skip unless Playwright and Edge are available
python scripts/make_sample.py             # refresh the bundled sample from a real crawl
python scripts/record_demo.py             # re-record docs/demo (needs: playwright install ffmpeg)
```

The tour steps are data in `src/mpdiscover/templates/report.html` (`tourSteps`); the in-report tour and the recorded
demo both read them, so editing the steps updates both.

## Privacy and etiquette

Only public repositories and public metadata are read, with your own token, at GitHub's documented rate limits. Plugin code is
never downloaded. Text from third-party repositories (descriptions, short skill excerpts) is stored locally as data, shown with
safe DOM methods, and never executed. Tokens are never written to output or logs. The bundled sample is public metadata copied
from each repository's own `marketplace.json`; see each repository for its license.

## License

MIT. See [LICENSE](LICENSE).
