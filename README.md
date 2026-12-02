# 📚 Academic Paper Downloader Skill

[中文说明 (README.zh-CN.md)](./README.zh-CN.md)

A practical AI skill for **searching papers from Elsevier/Scopus, Google Scholar via SerpAPI, Crossref and Springer Nature** and then **downloading full text by DOI/title** with this strategy:

1. Announce and search Scopus, Google Scholar, Crossref and Springer Nature by default, or only explicitly selected sources, then merge and deduplicate DOI candidates.
2. Try legal OA download via Unpaywall first.
3. Downloads try Unpaywall first, then check PMC for an official PDF. An article page is reported separately. The optional Sci-Hub fallback runs last.

> Designed for conversational AI use ("download a batch", "download latest papers") and automated agent workflows.

## ✨ Features

- 🔎 Scopus search by keywords/title/raw query
- 🔎 SerpAPI Google Scholar search and DOI extraction, with all four sources used by default
- 🧾 Structured metadata output (DOI/title/year/source/cited_by)
- ⬇️ Auto download by DOI
- 🟢 Unpaywall first (open-access priority)
- 🛟 Optional Sci-Hub fallback
- 🧠 Intent mapping for natural language:
  - `few` / "some" / "a few"
  - `batch`
  - `as many as possible`
  - `latest` / recent-year mode

## 🧩 Repository Structure

- `SKILL.md` - skill behavior and policy mapping
- `agents/openai.yaml` - agent UI metadata
- `scripts/search_crossref.py` - Crossref metadata search and DOI export (no API key)
- `scripts/search_scopus.py` - Scopus search utility
- `scripts/search_google_scholar.py` - SerpAPI Google Scholar search and DOI export
- `references/multi-source-search.md` - agent procedure for source selection, merging and original download handoff
- `scripts/download_open_access.py` - DOI downloader (Unpaywall + fallback)
- `scripts/retry_failed_downloads.py` - retry failed DOIs from a previous report
- `scripts/topic_batch_download.py` - end-to-end topic search + quantity/latest-aware download

## 🚀 Quick Start

### 1) Get API access

#### Springer Nature

Springer Nature Meta v2 requires `SPRINGER_NATURE_API_KEY`.

#### Crossref

For publisher- or journal-restricted requests, use Crossref with `--publisher` (member name or ID) or `--journal` (title or ISSN). Keep the topic in `--keywords` or `--title`. If a name is ambiguous, confirm the identifier before searching.

For individual journals see the [journal and ISSN table (CSV)](references/crossref-journals.csv). These shortcuts select publishers.

| `--publisher` | Crossref member ID |
| --- | --- |
| Wiley | 311 |
| ACS | 316 |
| RSC | 292 |
| AAAS | 221 |


Search Crossref alone by asking “Use only Crossref to find papers on perovskite solar cells.” Search requires no key. Optionally set `CROSSREF_MAILTO` to provide a contact email to Crossref. [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)

#### Elsevier / Scopus API key

1. Create an account on Elsevier Developer Portal: <https://dev.elsevier.com/>
2. Create an API key in your profile.
3. Make sure your key/account has access to Scopus Search API (depends on institutional entitlement).

#### SerpAPI key

Get a key from <https://serpapi.com/> for Google Scholar. Crossref can run without search credentials.

#### Unpaywall email

Unpaywall API requires an email parameter. A real or virtual email can be used.

### 2) Configure environment variables

```bash
export ELSEVIER_API_KEY="your_elsevier_api_key"
export SERPAPI_API_KEY="your_serpapi_api_key"
export UNPAYWALL_EMAIL="your_email_or_virtual_email@example.com"
```

### 3) Run via script or AI conversation

#### Option A: Original Scopus-only script

The `topic_batch_download.py` commands below still search Scopus only. The agent follows `SKILL.md` and the linked procedure for default multi-source tasks, then calls the original DOI downloader.

```bash
# Download a latest batch in a topic
python3 scripts/topic_batch_download.py \
  --keywords "pedestrian simulation" \
  --quantity-mode batch \
  --latest \
  --outdir ./downloads
```

```bash
# Download exactly 5 latest papers
python3 scripts/topic_batch_download.py \
  --keywords "pedestrian simulation" \
  --latest \
  --target 5 \
  --outdir ./downloads_latest_5
```

#### Option B: Ask your AI agent (example prompts)

- "Download a batch of pedestrian simulation papers."
- "Download 5 latest papers in building evacuation simulation."
- "Download as many latest crowd simulation papers as possible."

The skill maps these words into concrete CLI behavior (`few`/`batch`/`max` + `latest` filters).

## 🤖 Automated Agent Workflow

Use the original Scopus-only script's JSON output for pipelines:

```bash
python3 scripts/topic_batch_download.py \
  --keywords "building pedestrian evacuation simulation" \
  --latest \
  --quantity-mode batch \
  --json --out ./summary.json \
  --outdir ./downloads
```

Then parse `summary.json` for downloaded paths, statuses, and DOI lists.

## Retry failed papers

Attach the previous download JSON and ask **“Retry the failed papers.”** The retry skips previous successes and uses no search quota. It also accepts a list of failed DOIs. Retries default to open copies only.

```bash
python3 scripts/retry_failed_downloads.py --retry-report ./summary.json --outdir ./downloads --json --out ./retry-results.json
```

Repeat `--retry-report` for multiple download reports from one run, or use `--doi-file ./dois.txt` for a text file with one DOI per line. Give the new report its own filename so you can compare it with the original.

## 🧷 Optional: Install Sci-Hub CLI fallback

```bash
uv tool install git+https://github.com/Oxidane-bot/scihub-cli.git
```

`download_open_access.py` fallback resolution order:

1. custom `--scihub-cmd`
2. local `scihub-cli` in PATH
3. `uvx --from git+https://github.com/Oxidane-bot/scihub-cli.git scihub-cli`

## 🔌 Package, install and invoke

The release ZIP has `SKILL.md` at its root, along with the scripts, references, agent metadata, public CA bundle and licenses.

**WorkBuddy:** Use Skills → Add skill → Upload skill, select the ZIP and enable it. Select the installed skill using the host's skill picker, then enter your paper request. Exact slash-command names depend on the host; `openai.yaml` does not register a universal slash command. [Official installation guide](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market).

**Codex:** Extract the ZIP contents into `~/.agents/skills/sci-papers-downloder/`, with `SKILL.md` directly inside that directory. An attachment-capable host can instead be asked to extract and install the archive; merely attaching a ZIP does not install it. In CLI/IDE select it with `/skills` or mention it:

```text
$sci-papers-downloder Download a batch of pedestrian simulation papers.
```

Both skill identity and configured display name are `sci-papers-downloder`. `agents/openai.yaml` configures hosts that read it; `SKILL.md` contains the portable behavior. [Official skills documentation](https://learn.chatgpt.com/docs/build-skills).

First use requires Python 3. Topic searches use the selected providers' API keys. Downloads use the Unpaywall email. On Windows PowerShell:

```powershell
$env:ELSEVIER_API_KEY = "your_elsevier_api_key"
$env:SERPAPI_API_KEY = "your_serpapi_api_key"
$env:SPRINGER_NATURE_API_KEY = "<your_springer_nature_key>"
$env:UNPAYWALL_EMAIL = "your_email@example.com"
```

Credentials must reach the environment in which the agent runs scripts. Setting them in a separate terminal may not update an already-running host. Missing/failed sources are reported individually; other selected sources can continue, with partial coverage disclosed. Existing optional Sci-Hub fallback behavior stays unchanged.

## ⚖️ Legal & Ethics

- Unpaywall is used as the primary legal OA source.
- If you enable fallback sources, ensure your usage complies with local laws, institutional policy, and publisher terms.
- This repository is provided for research workflow automation only.

## 📄 License

The skill source is MIT-licensed. Attribution and licensing information for the public CA bundle ships with the skill. [Source license](./LICENSE) · [CA bundle notice](./certificates/NOTICE.md).

## Additional source: Google Scholar search and DOI extraction

`scripts/search_google_scholar.py` adds SerpAPI search and DOI extraction only.
The default multi-source search passes its DOI list to the original downloader.

Set `SERPAPI_API_KEY` using a key from [SerpAPI](https://serpapi.com/).
Search needs no Elsevier key or Unpaywall email, and no extra Python packages.
Download configuration remains as described above.

```bash
export SERPAPI_API_KEY="your_serpapi_api_key"
# Search, save metadata, and export one DOI per line
python3 scripts/search_google_scholar.py --keywords "pedestrian simulation" --count 20 --json --out scholar_results.json --doi-out scholar_dois.txt
# Feed that file directly into the original download flow
python3 scripts/download_open_access.py --doi-file scholar_dois.txt --outdir ./downloads --scihub-fallback auto
```

On Windows PowerShell use `$env:SERPAPI_API_KEY = "your_serpapi_api_key"`
and your available Python 3 command. Explicitly request Google Scholar to use
only this source; otherwise search all four sources and follow `references/multi-source-search.md` to merge DOIs and invoke the original downloader with shared task limits.

- `--doi-out` omits missing DOIs and deduplicates case-insensitively. Metadata
  still includes entries without DOI. Skip downloading if the DOI file is empty.
  DOI extraction uses explicit metadata or result/resource URLs, with no extra
  resolution requests or direct resource downloads.
- Search accepts keywords, quoted titles, DOI, or raw Scholar `--query` syntax.
  Quoted title matching is not guaranteed exact. `--count` caps scanned results,
  not successful downloads. Pages request at most 20 results and can consume quota.
- `--latest` filters the last 3 years; `--from-year` overrides it. Recent searches
  rank the bounded fetched set by year locally, without guaranteeing globally
  newest results. Regular searches use relevance. `--sort date` additionally
  restricts to articles added in the last year. Scopus sort syntax does not apply.
- `--doi-out` works independently of `--json`; its path must differ from `--out`.
  JSON includes the provider, filters, scanned count, API request count and
  approximate hit count (`null` if unavailable).

Offline checks: `python3 -m unittest discover -s tests -v`.
See the [official API documentation](https://serpapi.com/google-scholar-api).
