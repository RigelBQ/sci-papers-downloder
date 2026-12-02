# Agent workflow: selected sources to the original DOI downloader

Use this workflow for new topics with all sources or an explicit source
selection. For Scopus-only requests, `topic_batch_download.py` also provides an end-to-end shortcut.

## 1. Select and announce sources

Supported sources:

| Source | Search entry point | Credential |
| --- | --- | --- |
| Scopus / Elsevier | `scripts/search_scopus.py` | `ELSEVIER_API_KEY` |
| Google Scholar / 谷歌学术 / SerpAPI | `scripts/search_google_scholar.py` | `SERPAPI_API_KEY` |
| Springer Nature | `scripts/search_springer_nature.py` | `SPRINGER_NATURE_API_KEY` for Meta v2 |
| Crossref | `scripts/search_crossref.py` | Public API, no key required |

When unspecified, select all four. Honor a user's explicit subset and exclusions.
Before any search, list the selected sources in the user's language. For a
routine default request, announce the selection and proceed without asking the
user to choose a source.

Check that Python 3 and selected credentials are available, without exposing
secrets. Missing keys must be reported as unavailable, not zero hits. Continue
available selected sources and disclose partial coverage; if none are usable,
request the missing configuration and stop before downloading. Do not use an
unselected provider to work around a missing key. Do not save keys in the skill
package or search reports. Set credentials in the environment inherited by the
agent's shell; user-level host configuration may require a new session.

## 2. Bound search and download quantity

Map quantity and freshness using `SKILL.md`. Reuse the numerical plan in the
original `scripts/topic_batch_download.py:decide_plan` (read the function or
import it with a populated Namespace). This reuses planning, not downloading.

Without explicit overrides:

| Intent | Target successes | Search cap | Attempt cap | Success cap |
| --- | --- | --- | --- | --- |
| few | 5 | 30 | 20 | 5 |
| batch / unspecified | 20 | 120 | 80 | 20 |
| max | no target | 300 | 300 | 100 |

Explicit target and cap overrides follow that original function. Treat the
search, attempt and success caps as **one task's aggregate caps**, not caps per
source. Initially split the search budget evenly across usable selected sources,
giving each at least one scan slot when the budget permits. Reassign unused
budget when one source is exhausted or unavailable. If a user-supplied cap is
too small to search every source, explain this limit instead of claiming that
all were searched.

Search count is not successful download count. Count downloads only from the
selected downloader's actual `status == "downloaded"` results. Do not expand
caps automatically to promise an exact success count.
The quantity/target/cap options are planning inputs, not arguments accepted by
the source-specific search scripts; pass their allocated scan
limits with `--count` and enforce download limits through DOI batch sizes.

## 3. Search each selected source

Resolve `scripts/` relative to the installed skill; choose a task output
directory outside the installed skill. The following commands show argument
shapes, not a fixed task budget. Use the user's topic, computed limits and
source-specific query syntax. Preserve the original metadata JSON for each
source/page. A raw query supplied for one provider must not be passed unchanged
to a provider with a different query grammar.

Scopus, one page (page size at most 25):

```bash
python3 <skill-dir>/scripts/search_scopus.py --keywords "pedestrian simulation" --count 25 --start 0 --sort=-citedby-count --json --out <task-dir>/scopus-page-1.json
```

For additional pages, increase `--start` by returned entry count, decrease the
remaining scan budget and stop at empty/exhausted/repeated pages or the cap.
Use a smaller `--count` for the last allocated page. For recent searches, build
a Scopus query with the inclusive year filter (`PUBYEAR > from_year - 1`) and
use `--sort=-coverDate`. Quoting/escaping follows the original Scopus script.

Google Scholar, with built-in bounded pagination:

```bash
python3 <skill-dir>/scripts/search_google_scholar.py --keywords "pedestrian simulation" --count 60 --json --out <task-dir>/scholar-results.json --doi-out <task-dir>/scholar-dois.txt
```

Replace 60 with that source's allocated scan budget. Add `--latest`,
`--years-back` or `--from-year` as requested. Recent searches rank the fetched
set by year locally; they do not guarantee the globally newest results.
Do not translate a multi-year search into `--sort date`, which also restricts
to articles added in the last year. `--start` supports a continuation if unused
task budget is reassigned; keep request/query options consistent.

Crossref, with built-in bounded pagination:
    
```bash
python3 <skill-dir>/scripts/search_crossref.py --keywords "pedestrian simulation" --count 40 --json --out <task-dir>/crossref-results.json --doi-out <task-dir>/crossref-dois.txt
```

Use the allocated scan budget for `--count`. Search journal articles, proceedings
articles and posted content by keyword or `--title` (bibliographic match).
Use `--latest`, `--years-back` or `--from-year` for publication dates through today.
Crossref returns relevant works first; recent searches sort the fetched set by year.
To continue with extra budget, pass the returned `next_start` to `--start`.
A nonzero exit with an error can include earlier pages: retain these entries and
report partial coverage. Crossref can run without keys.
Use only the work's own DOI field. References in the record are other works.

For publisher- or journal-restricted requests, use Crossref with `--publisher` (member name or ID) or `--journal` (title or ISSN). Keep the topic in `--keywords` or `--title`. If a name is ambiguous, confirm the identifier before searching. Example: `search_crossref.py --publisher AAAS --keywords perovskite` covers AAAS journals; `--journal Science` limits that search to Science.

Use the print, electronic or additional ISSN from the [journal table](crossref-journals.csv). For new titles, query the live Crossref catalog. For a scope-only request omit the topic to list articles by publication date. The `--publisher` shortcuts are Wiley (311), ACS (316), RSC (292) and AAAS (221).

Springer Nature Meta v2 accepts keywords or a title:

```bash
python3 <skill-dir>/scripts/search_springer_nature.py --keywords "perovskite" --count 10 --json --out <task-dir>/springer.json --doi-out <task-dir>/springer-dois.txt
```

Replace 10 with each source's allocated budget. Use `--title` for title matching.
For `--latest` or `--from-year`, the script filters and sorts only the records scanned
within that budget. Use the zero-based `next_start` for continuation.
Retain partial results and report errors if a later page fails.

Try every usable selected source before downloading. If a source fails, retain
other results and record the error; a failed request is not a zero-hit search.
Track per-source query, sort, year, total hits (approximate for Scholar), scanned
entries and API request count when available. Do not add hit counts together
and present the sum as a unique-paper count.

## 4. Merge DOI candidates

Read the `entries` arrays from the source JSON files. Merge in a balanced order
(round-robin across selected sources in relevance mode; rank the fetched union by known year in
recent mode, keeping unknown years last). Skip empty or `N/A` DOIs and count
missing DOIs per source. Normalize a DOI by trimming whitespace and removing an
explicit `https://doi.org/`, `http://doi.org/`, `https://dx.doi.org/` or `doi:`
prefix if present. Deduplicate case-insensitively, preserving one DOI spelling
and recording **all** providers where it occurred. Do not invent DOI values or
perform extra DOI-resolution requests.

Save metadata with provenance, for example:

```json
{"doi": "10.1234/example", "search_sources": ["scopus", "google_scholar", "crossref"]}
```

Write the unique DOI candidates as UTF-8 text, one DOI per line, for the original
`download_open_access.py --doi-file` interface. Keep metadata and provenance in
a separate search report. A DOI supplied by multiple sources is attempted once.

## 5. Hand off to the existing download flow

For ordinary requests, use the original DOI download entry point with its
existing credentials, fallback resolution, timeouts and output handling:

```bash
python3 <skill-dir>/scripts/download_open_access.py --doi-file <task-dir>/doi-batch-1.txt --outdir <task-dir>/downloads --json --out <task-dir>/download-batch-1.json
```

Pass through the user's download options. The original entry point defaults to
`--scihub-fallback auto`. The downloader automatically checks PMC before Sci-Hub. For a previous report, follow [Retry failed downloads](../SKILL.md#retry-failed-downloads).
Both entry points use an Unpaywall email.

To honor a success target without changing the downloader, feed it batches no
larger than the remaining success allowance or attempt allowance. Inspect each
JSON result, then feed the next unattempted candidates when failures leave the
target unmet. Stop at target, success cap, attempt cap or candidate exhaustion.
The original CLI may return 1 when all items in a batch fail; read its JSON
results to distinguish completed failed attempts from configuration failures.
An exit code 2/configuration failure needs correction before another batch.
Do not invoke the downloader for an empty DOI file. Never count a duplicate DOI
twice or restart the attempt budget for another source or batch.

## 6. Report to the user

List selected sources, searched sources, missing/failed sources with reasons,
per-source scans/hits, unique DOI count, missing and duplicate DOI counts,
attempts and successes, output paths and per-DOI results. Include provenance in
the search report. Clearly state when fewer papers were downloadable than the
requested target, or when credential/API limits prevented full source coverage.
