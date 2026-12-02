# Changelog

All notable changes to this project will be documented in this file.

## [1.3] - 2026-12-02

- Document Crossref journal and publisher filters and link both READMEs to the shared journal ISSN catalog (Crossref snapshot retrieved 2026-12-02).

- Add Crossref and Springer Nature Meta v2 for DOI discovery. Announce all four sources by default and honor explicit selections.

## [1.2]

- After Unpaywall, automatically check official PMC copies before the optional Sci-Hub fallback.
- Use `retry_failed_downloads.py` to retry failed DOIs without spending search quota.
- Record per-address retry results and use the bundled public CA certificates.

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
