# Changelog

All notable changes to this project will be documented in this file.

## [1.2.1] - 2026-12-02

- Automatically check official PMC copies after Unpaywall and before optional Sci-Hub.
- Retry previous failures with `retry_failed_downloads.py`.

## [1.2.0] - User test build

- Added an opt-in enhanced DOI downloader. It can retry failed items from a
  download report without another Scopus or Google Scholar search.
- Enhanced mode checks open copies, retries temporary network errors and
  reports the outcome of individual addresses. It defaults to open access only.

## [0.1.0] - 2026-02-09

### Added
- Initial public release of `sci-papers-downloder` as an academic paper download Skill.
- Scopus search workflow (`scripts/search_scopus.py`) for DOI/title metadata retrieval.
- DOI download workflow (`scripts/download_open_access.py`) with Unpaywall-first strategy.
- Optional Sci-Hub fallback integration via `scihub-cli`.
- End-to-end quantity and freshness runner (`scripts/topic_batch_download.py`).
- Intent mapping policy for terms like "some", "batch", "as many as possible", and "latest".
- Bilingual documentation: English `README.md` and Chinese `README.zh-CN.md`.
- MIT license and public GitHub repository packaging.
