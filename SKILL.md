---
name: sci-papers-downloder
description: Search and download academic papers / 检索和下载论文. Search Scopus (Elsevier), Google Scholar (SerpAPI), Crossref and Springer Nature by default, or user-specified sources. Download by DOI via Unpaywall, then check PMC for an official PDF. Retry failed DOIs from previous reports / 重试上次失败的论文.
---

# sci papers downloder

## Overview

1. For a new topic, announce the selected sources and search them. Select Scopus (Elsevier), Google Scholar (SerpAPI), Crossref and Springer Nature by default. For existing DOIs or previous download reports, skip search.
2. Try Unpaywall first. After an unsuccessful attempt, check the official PMC record for the DOI and download its PDF when available. Then use the configured optional Sci-Hub fallback.
3. For “重试上次失败的论文”, follow [Retry failed downloads](#retry-failed-downloads).

## Start here: source selection and execution

This section controls source selection for the whole skill. The agent
coordinates search and hands DOI files to the selected downloader.
Read [references/multi-source-search.md](references/multi-source-search.md)
for the multi-source workflow, merging, bounded quantity handling and reporting.

- No source specified: select **all supported sources**, currently Scopus
  (Elsevier), Google Scholar (SerpAPI), Crossref and Springer Nature.
- A source or subset is explicitly specified: use only that selection. Respect
  exclusions such as "不要 Elsevier". Do not substitute another source silently.
- Before searching, tell the user which sources will be used, for example:
  "本次将使用 Scopus（Elsevier）、谷歌学术（SerpAPI）、Crossref 和 Springer Nature 搜索，合并去重 DOI 后使用原有下载流程。"
- Check credential presence without printing credential values. Report missing
  credentials and failed sources individually. Continue other selected sources
  when possible, and state clearly if the full selection could not be searched.
- For a multi-source topic request, search the selected sources before downloading,
  merge and deduplicate DOI candidates, then use the DOI downloader.
  Do not run the Scopus-only end-to-end script as the entire default workflow.
- For publisher- or journal-restricted requests, use Crossref with `--publisher` (member name or ID) or `--journal` (title or ISSN). Keep the topic in `--keywords` or `--title`. If a name is ambiguous, confirm the ISSN or member ID before searching. For scope-only requests omit the topic. Consult the [Crossref journal table](references/crossref-journals.csv) by specific title or ISSN when needed.
- For existing DOIs or a request to retry previous downloads, skip source searches.
  Use the DOI downloader for new requests and the retry entry point for failed items.
- Resolve script paths relative to this installed `SKILL.md`, not the shell's
  current directory. Write search files, DOI lists and downloads to the user's
  task directory. Use an available Python 3 interpreter.

The portable identity is `sci-papers-downloder` (`name` in this file).
`agents/openai.yaml` sets the same display name for hosts that read it. Skill
selectors, slash commands and installation are host features; this file does
not register a universal `/display_name` command. See the README for installation.

## One-time setup (persistent env, no per-command params)

Crossref works without credentials. Springer Nature Meta v2 requires SPRINGER_NATURE_API_KEY. An optional CROSSREF_MAILTO identifies requests to Crossref.

Add credentials to `~/.bashrc`:

```bash
# >>> sci papers downloder env >>>
export ELSEVIER_API_KEY="<your_elsevier_key>"
export SERPAPI_API_KEY="<your_serpapi_key>"
export SPRINGER_NATURE_API_KEY="<your_springer_nature_key>"
export UNPAYWALL_EMAIL="<your_unpaywall_email>"
# <<< sci papers downloder env <<<
```

For login/non-interactive shells (e.g. `bash -lc`), keep the same block in `~/.profile`.

Apply now:

```bash
source ~/.bashrc
source ~/.profile
```

Optional but recommended:

```bash
uv tool install git+https://github.com/Oxidane-bot/scihub-cli.git
```

## Intent mapping: quantity + freshness

This section is the **no-context deterministic policy** for quantity and freshness.
The Scopus sort expressions below apply to Scopus only. Use the Google Scholar
sort mapping in its section for that source; multi-source caps are shared across
sources, as described in the linked workflow.

### Quantity mapping (Chinese wording)

- "几篇" / "一些" / "几篇就行" -> `--quantity-mode few` (target 5)
- "一批" / "批量" -> `--quantity-mode batch` (target 20)
- "尽可能多" / "越多越好" -> `--quantity-mode max` (high caps, bounded runtime)
- explicit number (e.g. "12 篇") -> `--target 12` (overrides quantity mode)
- if quantity is not mentioned -> default `--quantity-mode batch`

### Freshness mapping (latest papers)

- "最新" / "近几年" / "最近" -> add `--latest`
  - auto adds year filter: last 3 years by default
  - auto switches sort to `-coverDate`
- "最近 N 年" -> `--latest --years-back N`
- explicit lower year (e.g. "2023年以来") -> `--from-year 2023`

### Combination rules

- "最新一批" -> `--quantity-mode batch --latest`
- "最新一些" -> `--quantity-mode few --latest`
- "最新尽可能多" -> `--quantity-mode max --latest`
- explicit number + latest (e.g. "最新 8 篇") -> `--target 8 --latest`

### Priority rules (must follow)

1. explicit number (`--target`) > quantity keywords
2. explicit year (`--from-year`) > years-back
3. latest keyword implies date-first ranking (`-coverDate`)
4. if latest is requested and no year is given, use 3-year window

## Original Scopus-only command (end-to-end)

Use `scripts/topic_batch_download.py` when the user requests Scopus alone. It uses the same automatic PMC check as direct DOI downloads.

### Standard batch

```bash
python3 scripts/topic_batch_download.py --keywords "pedestrian simulation" --quantity-mode batch --outdir ./downloads
```

### Latest batch (recommended for "最新")

```bash
python3 scripts/topic_batch_download.py --keywords "pedestrian simulation" --quantity-mode batch --latest --outdir ./downloads
```

### Latest with explicit window

```bash
python3 scripts/topic_batch_download.py --keywords "pedestrian simulation" --quantity-mode batch --latest --years-back 2 --outdir ./downloads
python3 scripts/topic_batch_download.py --keywords "pedestrian simulation" --quantity-mode batch --from-year 2023 --outdir ./downloads
```

### Explicit count

```bash
python3 scripts/topic_batch_download.py --keywords "pedestrian simulation" --target 12 --latest --outdir ./downloads
```

## Alternative split workflow

### Search only

```bash
python3 scripts/search_scopus.py --keywords "pedestrian evacuation simulation" --count 20 --sort=-citedby-count
python3 scripts/search_scopus.py --query 'TITLE-ABS-KEY("pedestrian simulation") AND PUBYEAR > 2022' --count 20 --sort=-coverDate
```

### Download by DOI only

```bash
python3 scripts/download_open_access.py --doi "10.2307/2392994" --outdir ./downloads --scihub-fallback auto
python3 scripts/download_open_access.py --doi-file ./dois.txt --outdir ./downloads --scihub-fallback auto
```

## Retry failed downloads

Use `scripts/retry_failed_downloads.py` for “重试上次失败的论文”. Read the download reports from the requested run. Pass each report with `--retry-report`
and save the new report separately. For a user-provided list, use `--doi-file`
(one DOI per line) or repeated `--doi`. If the run cannot be identified, ask
for its report or the failing DOIs. A retry uses no Scopus or SerpAPI quota.

```bash
python3 scripts/retry_failed_downloads.py --retry-report ./download-batch-1.json --outdir ./downloads --json --out ./retry-results.json
```

The retry command uses `UNPAYWALL_EMAIL` or `--email`. It checks open copies
with verified TLS and retries temporary network errors. Sci-Hub fallback is
off for retries unless the user asks to enable it (`--scihub-fallback auto`).
Report how many additional PDFs were saved, their paths and the per-DOI errors
for the rest. List any available article pages separately from downloaded PDFs.
For a retry, include the previously successful DOIs skipped and the total run
time in seconds (`elapsed_seconds`).

## Fallback command resolution

`download_open_access.py` chooses fallback command in order:

1. `--scihub-cmd`
2. local `scihub-cli` in `PATH`
3. `uvx --from git+https://github.com/Oxidane-bot/scihub-cli.git scihub-cli`

## Output contract

Include:

- query + sort + year filter (`from_year`)
- selected sources, actually searched sources, and missing/failed sources
- per-source hit/scan counts and the origins of each merged DOI
- total hits + scanned entries + candidate DOI count
- attempted DOI count + downloaded count
- per DOI status/method/path/error

## Resources

- `scripts/search_springer_nature.py`: Springer Nature Meta v2 keyword/title search and DOI export
- `scripts/search_crossref.py`: Crossref keyword or bibliographic title search and DOI export
- `scripts/search_scopus.py`: Scopus query + metadata extraction
- `scripts/download_open_access.py`: Unpaywall, official PMC copies and optional fallback
- `scripts/download_pmc_copy.py`: shared module for checking the official PMC record and downloading its PDF
- `scripts/topic_batch_download.py`: quantity-aware and latest-aware end-to-end runner

## Additional search source: Google Scholar via SerpAPI

When the user specifies Google Scholar / 谷歌学术 / SerpAPI, use
`scripts/search_google_scholar.py` to search and extract DOI metadata. If no
source is specified, search it alongside the other selected sources under the source-selection rule above.

Set `SERPAPI_API_KEY` (or use `--api-key`). Search does not require an Elsevier
key or Unpaywall email. No extra Python packages are needed.

For search followed by download, export DOIs with `--doi-out`. This example
passes that file to the default `download_open_access.py --doi-file` interface.

```bash
export SERPAPI_API_KEY="<your_serpapi_key>"
python3 scripts/search_google_scholar.py --keywords "pedestrian simulation" --count 20 --json --out scholar_results.json --doi-out scholar_dois.txt
python3 scripts/download_open_access.py --doi-file scholar_dois.txt --outdir ./downloads --scihub-fallback auto
```

The search script writes metadata and DOI output. The default workflow uses
the credentials, fallback, timeouts and result handling of the original downloader.

Search-specific details:

- `--query` uses Google Scholar syntax, not Scopus syntax. `--title` is a quoted
  title search, not a guaranteed exact match.
- DOI is extracted only from explicit DOI metadata or result/resource URLs,
  never invented from a title or snippet. Metadata retains missing DOI entries;
  the DOI file omits them and deduplicates case-insensitively, one DOI per line.
  An export with no DOI is empty; do not invoke the downloader for an empty file.
- `--count` bounds scanned results across pages, not successful downloads.
  Each page requests at most 20 results and can consume SerpAPI quota.
- `--latest` filters the last 3 years; `--from-year` takes precedence. Recent
  searches default to `--sort year`, ranking only the bounded fetched set by
  publication year. It does not guarantee globally newest results.
  `--sort relevance` keeps relevance order; `--sort date` also restricts to
  articles added in the last year. Scopus sort expressions do not apply.
- `--json --out` saves metadata; `--doi-out` independently saves the DOI list.
  Use different paths. JSON includes source, query, year filter, scanned count,
  API request count and approximate total hits (`null` if unavailable).

API reference: [SerpAPI Google Scholar API](https://serpapi.com/google-scholar-api).
