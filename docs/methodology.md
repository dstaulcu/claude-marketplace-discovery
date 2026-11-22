# Methodology

How the tool finds marketplaces, what it reads, how it scores them, and where the numbers can mislead.

## What counts as a marketplace

A repository matches when `.claude-plugin/marketplace.json` exists on the default branch and has a `name`, an `owner.name`
and a `plugins` array whose entries have `name` and `source`. The presence of `plugin.json` or `plugins.json` is recorded as
metadata only (`plugins.json` is not part of the Claude Code spec). Repositories that fail validation are written to
`rejected.json` with the reason. Forks and archived repositories are excluded unless you ask for them.

## Discovery

GitHub code search is the source of candidates. It returns at most 1,000 results per query, so queries are split adaptively by
file size until each part fits, and results are de-duplicated by repository. Code search indexes brand-new repositories with
a delay, so the very newest marketplaces can be missing.

<a id="full-crawl"></a>
### Full crawl

```
cc-marketplace-discover discover --max-repos 0 --refresh-candidates -v   # search, then inspect everything
cc-marketplace-discover discover --max-repos 0 -v                        # later: reuse candidates, refresh data
```

- Candidates are inspected in batches of 30 with GraphQL (about one rate-limit point per batch) and checkpointed to
  `output/crawl.jsonl`; interrupted runs resume. Transient failures retry and split the batch; a failure is never recorded as
  "gone".
- The end-of-run accounting must balance: `ok + rejected + gone + unresolved + prefiltered + filtered + not_reached = candidates`.
- Only **full** crawls (`--max-repos 0`) are recorded in `output/seen.json`. The first is the baseline; later full crawls mark
  marketplaces first seen in that run as **new** and keep a star-snapshot trail.
- Order: `--order stars` (default) gathers all candidates, sorts by stars and inspects the most-starred first.
  `--order discovery` stops early and is what `quickstart` uses for a fast first look.

## Enrichment: what is read, and what is not

`enrich` reads, for plugins whose source is a folder inside the marketplace repository: `.claude-plugin/plugin.json`,
`.mcp.json`, directory listings of `skills/`, `commands/` and `agents/`, and each `SKILL.md`'s frontmatter plus its first
~300-600 characters. All reads go through the GitHub API at the commit that was crawled.

- **Not read:** any code, scripts, hooks or other files. Nothing is cloned or executed.
- **Not stored:** MCP arguments and environment values (only server names, transport, command name and URL host).
- Plugins hosted in other repositories, URLs or npm packages are skipped.
- Everything fetched is third-party text: it is stored as data, size-capped, and rendered with `textContent` / escaped
  Markdown, so it cannot inject markup or links.

## Analysis

`build-report` works on the whole corpus and shows a **slice** (default: top 300 by stars, plus rising, unusual and hidden-gem
marketplaces, plus the best matches for each of your interests, at most 120 plugins per marketplace on the map).

- **Themes:** TF-IDF over names, descriptions and keywords, reduced with SVD, clustered with k-means; the map is a t-SNE of
  the same space. Theme labels are the most distinctive terms of each cluster.
- **Rising:** stars divided by max(age in days, 30), for repositories under a year old with at least 3 stars and recent
  activity, excluding mirrors.
- **Hidden gems:** at most 100 stars, active in the last 90 days, under 18 months old, complete descriptions, not a mirror,
  ranked by unusualness.
- **Unusual:** one minus the highest cosine similarity to any plugin in a *different* marketplace, over the whole corpus.
  The score saturates for many small repositories, so lists are sorted by it and shown with stars.
- **Mirrors:** marketplaces where at least 60% of plugins are nearly identical to another marketplace's are flagged and kept out
  of rising and unusual.
- **Technology mentions** are keyword matches in names and descriptions. They are not verified dependencies.

## Tags and interests

An interest is a tag `facet/name` with a regular expression (`tool/github: \bgithub\b`). `interests.txt` is the baseline; the
report lets you add, edit and export local tags. Facets follow the [tag registry](https://github.com/dstaulcu/tag-registry)
(`area`, `with`, `objective`, `project`, `technique`, `tool`). Rules run at build time against the full file-level metadata, and
again in the browser against what the report carries (name, description, keywords, skill text), so a rule edited in the browser
can match fewer plugins than the same rule at build time.

The report is a **client** of a registry and follows its client rules: no registry is built in, unknown manifest versions are
refused, paths are validated, every note is verified against its SHA-256 and one mismatch aborts the refresh, facet and source are
read from the manifest, earlier sources win, and example teams are hidden by default.

## Known limits

- Stars measure a repository's popularity, not a plugin's quality. A one-plugin repository with no stars can be the best fit.
- Plugins without file-level data are searchable by marketplace metadata only.
- The sample and the report are snapshots; run the crawl again to refresh them.
- Matching is keyword-based. Absence of a match is not evidence that a plugin does not support something.
