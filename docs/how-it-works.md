# How it works

One diagram per key flow. Actor names match the code: `cli.py` is the `cc-marketplace-discover` command, `GitHubProvider` is
`providers/github.py`, and the file names are the files written to the output folder. For definitions and limits see
[methodology.md](methodology.md).

## 1. Quickstart with the bundled sample

No GitHub token and no network are needed.

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli.py
    participant Onboarding as onboarding.py
    participant Sample as data/sample
    participant Analyze as analyze.py
    participant Out as output-sample/
    participant Browser

    User->>CLI: quickstart --sample
    CLI->>Onboarding: cmd_quickstart
    Onboarding->>Sample: read marketplaces.json, enrich.jsonl
    Onboarding->>Out: copy sample, write plugins.json
    Onboarding->>CLI: build-report with the starter interests
    CLI->>Analyze: analyze(sample, interests)
    Analyze-->>CLI: analysis
    CLI->>Out: write analysis.json, report.html
    Onboarding->>Browser: open report.html
    Browser-->>User: welcome banner, "Take the tour"
```

## 2. Discover: find marketplaces and write the inventory

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli.py
    participant Provider as GitHubProvider
    participant GitHub as api.github.com
    participant Out as output folder

    User->>CLI: discover --max-repos 0
    CLI->>Provider: search_candidates
    Provider->>GitHub: code search for marketplace.json, split by file size
    GitHub-->>Provider: repository names (and topic-search names)
    CLI->>Out: candidates.json
    CLI->>Provider: batch_inspect, 30 repositories per GraphQL query
    Provider->>GitHub: stars, dates, license, commit, marketplace.json text
    GitHub-->>Provider: results, or a rate-limit reply
    Provider->>Provider: wait for the reset, retry, split a failed batch
    CLI->>Out: append every result to crawl.jsonl
    CLI->>Out: seen.json (full crawls only)
    CLI->>Out: marketplaces.json, plugins.json, rejected.json, run-manifest.json
```

`validate.py` accepts or rejects each manifest while the entries are built. A repository that cannot be read is recorded as
`unresolved` and retried on the next run. It is never recorded as `gone`.

## 3. Enrich: read small plugin files

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli.py
    participant Enrich as enrich.py
    participant Provider as GitHubProvider
    participant GitHub as api.github.com
    participant Store as enrich.jsonl

    User->>CLI: enrich --top 2000
    CLI->>Enrich: run_enrich(marketplaces.json)
    Enrich->>Enrich: select plugins inside their own repository
    Enrich->>Store: load earlier results (resume)
    Enrich->>Provider: stage 1, up to 6 repositories and 30 plugins per query
    Provider->>GitHub: plugin.json, .mcp.json, skills/commands/agents listings
    GitHub-->>Provider: text and file names, pinned to the crawled commit
    Enrich->>Provider: stage 2, SKILL.md for each listed skill folder
    Provider->>GitHub: SKILL.md files
    Enrich->>Enrich: parse, cap sizes, drop MCP arguments and env values
    Enrich->>Store: append one record per marketplace
```

## 4. Build the report

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli.py
    participant Registry as registry.py
    participant Host as raw.githubusercontent.com
    participant Analyze as analyze.py
    participant Report as report.py
    participant Out as output folder

    User->>CLI: build-report --registry URL --interests interests.txt
    CLI->>Out: read marketplaces.json, enrich.jsonl, seen.json
    CLI->>Registry: fetch_registry(URL)
    Registry->>Host: registry.json, then each tag note
    Registry->>Registry: check the version, paths and SHA-256 of every note
    Registry-->>CLI: snapshot (or stop: nothing is applied)
    CLI->>Analyze: analyze(corpus, interests, registry)
    Analyze-->>CLI: themes, map, rising, gems, unusual, slice
    CLI->>Out: analysis.json
    CLI->>Report: write_report(analysis)
    Report->>Out: report.html (data, script and style in one file)
```

## 5. Reading the report (offline)

```mermaid
sequenceDiagram
    actor User
    participant Browser
    participant Report as report.html
    participant Storage as localStorage

    User->>Browser: open report.html from disk
    Browser->>Report: load embedded data
    Report->>Storage: read local tags and the welcome flag
    Report-->>User: counts, filters, quick views
    User->>Report: type a search or pick a tag
    Report->>Report: filter plugins, update chips, write the URL hash
    Report-->>User: matching plugins and skills, best matches first
    User->>Report: open a plugin
    Report-->>User: description, skills, link to the full SKILL.md on GitHub
    User->>Report: copy the address bar
    Note over Browser,Report: the same address restores the same view
```

If you add a registry in the report and press refresh, the page fetches that registry and checks every note's SHA-256 before it
uses any of it. That is the only network use in the report.

## 6. Recording the guided tour (maintainers)

```mermaid
sequenceDiagram
    actor Maintainer
    participant Script as scripts/record_demo.py
    participant CLI as cli.py
    participant Edge as Edge via Playwright
    participant Report as report.html (window.__tour)
    participant Ffmpeg as ffmpeg
    participant Docs as docs/demo

    Maintainer->>Script: python scripts/record_demo.py
    Script->>CLI: quickstart --sample --no-open
    Script->>Edge: open the report, recording video
    Script->>Report: click "Take the 2-minute tour"
    Report-->>Script: a tour-step event for each step
    Script->>Edge: screenshot each step
    Edge-->>Script: video file
    Script->>Ffmpeg: compress to WebM
    Script->>Docs: demo.webm, demo.vtt, steps/*.jpg, index.html
```

The steps come from `tourSteps()` in `templates/report.html`, so the in-report tour and the recording always match.
