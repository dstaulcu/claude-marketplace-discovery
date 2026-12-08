# Claude Code marketplace discovery

Find add-ons for Claude Code and explore them in one searchable report that opens on your own computer.

![Skill browser](docs/demo/steps/05-skills.jpg)

**See it first:** watch the [captioned two-minute tour](https://dstaulcu.github.io/claude-marketplace-discovery/demo/).

---

## For everyone: what it does and how to start

Claude Code can be extended with *plugins*: add-ons that teach it new skills, such as reviewing code or working with a
particular tool. Plugins are shared in public collections on GitHub called *marketplaces*. There are tens of thousands of them
and no easy way to look across all of them. This tool does that for you.

### What it does

- **Shows you what exists.** It finds public plugin collections and puts them in one report.
- **Helps you find the right add-on.** Type a word like "calendar" or "splunk", or pick a tool or topic, and the list narrows.
- **Tells you what each add-on does.** You can read the opening lines of its skills before you decide to use it.
- **Points out the interesting ones.** It lists fast-growing, small-but-active and unusual collections.
- **Stays on your computer.** The report is a single file you open in your browser. It doesn't download anyone's plugin code.

### Get started

You need Python 3.10 or newer and `git`. Then, in a terminal:

```
git clone https://github.com/dstaulcu/claude-marketplace-discovery
cd claude-marketplace-discovery
pip install -e ".[analysis]"
cc-marketplace-discover quickstart --sample
```

After about a minute your browser opens the report, built from a small sample. Press **Take the 2-minute tour** to see
around. No account or password is needed for the sample.

To see the real, current collections, follow [Use live data](#use-live-data) below. That needs a free GitHub sign-in.

---

## For administrators: install, settings, data and troubleshooting

### Install, update and remove

| Task | Steps |
|---|---|
| Install | `git clone https://github.com/dstaulcu/claude-marketplace-discovery`, then in that folder `pip install -e ".[analysis]"`. Requires Python 3.10 or newer; CI tests 3.11 and 3.12. |
| Check the machine | `cc-marketplace-discover doctor` checks Python, packages, your GitHub sign-in, rate limits and that the output folder is writable. |
| Update | `git pull`, then `pip install -e ".[analysis]"` again. Your `output/` folder is not touched. |
| Remove | `pip uninstall mpdiscover`, then delete the cloned folder and any `output/` or `output-sample/` folders it created. |

### Use live data

```
cc-marketplace-discover doctor          # is this machine ready?
cc-marketplace-discover quickstart      # looks at the first 150 marketplaces it finds, then opens the report
```

Live data needs a GitHub token, because GitHub's code search requires you to be signed in. Either run `gh auth login`
(GitHub CLI) or set the `GITHUB_TOKEN` (or `GH_TOKEN`) environment variable. Only public data is read.
`quickstart --count 400` looks at more marketplaces.

For the whole ecosystem (about 60,000 repositories, a few hours, safe to stop and restart), use the full crawl in
[docs/methodology.md](docs/methodology.md#full-crawl).

### Commands

| Command | What it does |
|---|---|
| `quickstart [--sample]` | One command from nothing to an open report |
| `doctor` | Check that this machine is ready |
| `discover` | Search GitHub and write `marketplaces.json`, `plugins.json`, `rejected.json` |
| `enrich` | Read small plugin files (skills, MCP servers) for the marketplaces you care about |
| `build-report` | Analyse and write `report.html` (`--registry URL` adds a tag registry; `--render-only` is fast) |
| `search` | Rank plugins for your interests from the command line; `--note` and `--eval-dir` write Markdown |
| `validate`, `merge` | Check or combine `marketplaces.json` files |

Run any command with `--help`.

### Settings and defaults

There is no settings file. Behaviour is set with command options. The ones most people change:

| Option | Default | Meaning |
|---|---|---|
| `discover --max-repos` | 10 | How many marketplaces to keep. `0` means all (a full crawl). |
| `discover --order` | `stars` | `stars` inspects the most-starred first; `discovery` stops early and is what `quickstart` uses. |
| `discover --include-forks`, `--include-archived` | off | Forks and archived repositories are left out unless you ask. |
| `discover --min-stars` | 0 | Skip repositories below this many stars. |
| `discover --resume-hours` | 24 | Reuse results from an interrupted run if they are newer than this. |
| `discover --no-topics` | topic search on | Topic search runs alongside code search; this turns it off. |
| `discover --seed-file` | none | A file of owners or `owner/repo` lines to include. |
| `enrich --top` | 2000 | Read plugin files for every plugin in this many top-starred marketplaces. |
| `enrich --max-plugins` | 150 | Cap on plugins read per marketplace. |
| `enrich --resume-hours` | 168 | Reuse stored plugin data newer than this. |
| `build-report --interests` | `./interests.txt`, else the bundled starter list | Your list of tools and topics (see below). |
| `build-report --registry` | none | A shared tag registry to follow. None is built in. |
| `build-report --top-stars` | 300 | How many most-starred marketplaces are in the report. The report is a *slice* of everything crawled. |
| `--out-dir` | `output` (`output-sample` for the sample) | Where files are written. |

**Off by default:** forks and archived repositories, any tag registry, and any personal interests list. Nothing is sent
anywhere except the requests described below.

**Interests** are a plain text file, one per line, in the form `tool/github: \bgithub\b`: a facet (`tool`, `technique` or
`project`), a name, and a pattern to match. Start from `src/mpdiscover/data/interests.example.txt`. A file called
`interests.txt` in the folder you run from is picked up automatically and is ignored by git.

### Permissions, data read and written, and what leaves the machine

**Reads (from GitHub, public data only, with your token):**
- Search results for `.claude-plugin/marketplace.json` files, plus repository details (stars, dates, license, topics).
- Each marketplace's `.claude-plugin/marketplace.json`.
- With `enrich`, inside plugin folders in the same repository: `.claude-plugin/plugin.json`, `.mcp.json`, the *names* of files in
  `skills/`, `commands/` and `agents/`, and each `SKILL.md`'s header and first few hundred characters.
- Never read: code, scripts, hooks or any other file. Nothing is cloned, installed or run. MCP arguments and environment values
  are not stored.

**Writes (all on your computer, in the output folder):** `marketplaces.json`, `plugins.json`, `rejected.json`,
`run-manifest.json`, `candidates.json`, `crawl.jsonl`, `seen.json`, `enrich.jsonl`, `analysis.json` and `report.html`. Files are
written atomically, so an interrupted run never leaves a half-written file. The report also keeps local tags and a "welcome seen"
flag in your browser's local storage. Nothing else is written.

**What leaves the machine:**
- Requests to `api.github.com`, carrying your token, for the reads above.
- Only if you pass `--registry`: requests to `raw.githubusercontent.com` (or the base URL you give) for that registry's notes,
  also when you press refresh in the report.
- Nothing else. The report makes no other network calls. Links in it open GitHub only when you click them.
- Your token is read from the environment or `gh` and is never written to output or logs.

Text from third-party repositories is treated as data. It is size-capped and shown as plain text, never run.

### Troubleshooting

| What you see | What to do |
|---|---|
| `No GitHub token found` | Run `gh auth login` or set `GITHUB_TOKEN`. Or use `quickstart --sample`, which needs no token. |
| `[rate-limit] sleeping 54s` | Normal. GitHub limits code search to 30 requests a minute and the tool waits. |
| `build-report needs scikit-learn` | `pip install -e ".[analysis]"`. `doctor` shows what is missing. |
| `Cannot build the report` (too few plugins) | The analysis needs at least 8 plugins. Look at more: `quickstart --count 150`, or use `--sample`. |
| A long crawl stopped, or the laptop went to sleep | Run the same command again. It resumes from `crawl.jsonl` if the results are newer than `--resume-hours`. |
| A marketplace you expected is missing | GitHub search indexes new repositories late, and forked or archived repositories are excluded by default. Add it with `--seed-file`. |
| The report is out of date | Run `discover` and `build-report` again, or `build-report --render-only` to reuse the last analysis. |
| `hash verification failed` for a registry | The registry's notes changed or do not match their recorded checksums. Nothing was applied. Check the registry; `--no-verify-registry` skips the check and is not recommended. |

---

## For developers: how it works, layout, tests and releases

```
discover  ->  enrich  ->  build-report  ->  report.html
GitHub search     plugin.json, .mcp.json,     themes, map, novelty signals,
+ marketplace.json  skills/ SKILL.md           your tags
```

- **discover** finds repositories with a valid manifest and writes JSON inventories. Crawl results are checkpointed to
  `crawl.jsonl`, and the accounting must balance: `ok + rejected + gone + unresolved + prefiltered + filtered + not_reached = candidates`.
- **enrich** reads small plugin metadata files through GitHub's GraphQL API, pinned to the commit that was crawled.
- **build-report** analyses names and descriptions (TF-IDF, SVD, k-means themes, t-SNE map, similarity) and writes one HTML file.

The sequence diagram for each flow is in [docs/how-it-works.md](docs/how-it-works.md). Definitions and limits are in
[docs/methodology.md](docs/methodology.md). Setup, tests and releases are in [docs/development.md](docs/development.md).

### Repo layout

```
src/mpdiscover/
  cli.py                                       commands and options
  providers/                                   GitHub client: search, GraphQL batches, rate limits
  discover.py, crawl.py, cache.py, seen.py     finding marketplaces; resumable crawl; run history
  enrich.py                                    plugin files and skills
  analyze.py, report.py, templates/report.html analysis and the single-file report
  registry.py                                  tag registry client
  onboarding.py                                doctor and quickstart
  data/                                        starter interests and the bundled sample
scripts/                                       make_sample.py, record_demo.py
docs/                                          methodology, how it works, development, demo (GitHub Pages)
tests/                                         unit tests and browser tests
```

### Build and test

```
pip install -e ".[dev,analysis]"
pytest                                    # browser tests skip unless Playwright and Edge are available
python scripts/make_sample.py             # refresh the bundled sample from a real crawl
python scripts/record_demo.py             # re-record docs/demo (needs: playwright install ffmpeg)
```

The tour steps are data in `src/mpdiscover/templates/report.html` (`tourSteps`). The in-report tour and the recorded demo
both read them, so editing the steps updates both. CI (`.github/workflows/ci.yml`) runs the tests and
`quickstart --sample --no-open` on Linux and Windows.

### Releases

See [docs/development.md](docs/development.md#releases) and [CHANGELOG.md](CHANGELOG.md).

---

## Privacy, etiquette and licence

Only public repositories and public metadata are read, with your own token, at GitHub's documented rate limits. The bundled
sample is public metadata copied from each repository's own `marketplace.json`; see each repository for its license.

MIT. See [LICENSE](LICENSE).
