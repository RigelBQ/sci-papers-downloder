#!/usr/bin/env python3
"""Search Google Scholar via SerpAPI, without third-party dependencies."""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional

SEARCH_URL = "https://serpapi.com/search.json"
DOI_PATTERN = re.compile(r"10\.\d{4,9}/[^\s\"<>?#]+", re.IGNORECASE)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def add_search_arguments(parser: argparse.ArgumentParser) -> None:
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keywords", help="Google Scholar keywords")
    mode.add_argument("--title", help="Quoted title search (not guaranteed exact)")
    mode.add_argument("--doi", help="DOI search")
    mode.add_argument("--query", help="Raw Google Scholar query; not Scopus syntax")
    parser.add_argument("--api-key", help="SerpAPI key; defaults to SERPAPI_API_KEY")
    parser.add_argument("--language", default="en", help="Scholar interface language (default: en)")
    parser.add_argument("--latest", action="store_true", help="Recent-year filter and local year ranking")
    parser.add_argument("--years-back", type=positive_int, default=3)
    parser.add_argument("--from-year", type=positive_int, help="Inclusive lower year; overrides years-back")
    parser.add_argument(
        "--sort", choices=["relevance", "year", "date"],
        help="Default: relevance, or year for recent searches. date restricts to additions in the last year.",
    )
    parser.add_argument("--page-size", type=positive_int, default=20, help="Results per API call; capped at 20")
    parser.add_argument("--timeout", type=positive_int, default=45)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="Output file path (requires --json)")


def build_query(args: argparse.Namespace) -> str:
    if args.query:
        return args.query
    if args.doi:
        return args.doi
    if args.title:
        return '"' + args.title.replace('"', ' ') + '"'
    return args.keywords


def resolve_sort(args: argparse.Namespace) -> str:
    return args.sort or ("year" if args.latest or args.from_year else "relevance")


def resolve_from_year(args: argparse.Namespace) -> Optional[int]:
    if args.from_year:
        return args.from_year
    if args.latest:
        return date.today().year - args.years_back + 1
    return None


def scholar_request(
    api_key: str, query: str, count: int = 20, start: int = 0,
    sort: str = "relevance", from_year: Optional[int] = None,
    language: str = "en", timeout: int = 45,
) -> Dict[str, Any]:
    params = {
        "engine": "google_scholar", "api_key": api_key, "q": query,
        "num": min(20, max(1, count)), "start": start, "hl": language,
    }
    if from_year is not None:
        params["as_ylo"] = from_year
    if sort == "date":
        # SerpAPI's date order also restricts results to additions in the last year.
        params["scisbd"] = 2
    req = urllib.request.Request(
        SEARCH_URL + "?" + urllib.parse.urlencode(params),
        headers={"Accept": "application/json", "User-Agent": "sci-papers-downloder/scholar"},
    )
    # URLs contain the key; never echo request URLs or raw responses in errors.
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"SerpAPI HTTP {exc.code}; check the key, quota and request parameters.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("SerpAPI network request failed; check connectivity or increase --timeout.") from None
    except (ValueError, UnicodeError):
        raise RuntimeError("SerpAPI returned invalid JSON.") from None

    if not isinstance(raw, dict):
        raise RuntimeError("SerpAPI returned an unexpected response format.")
    error = raw.get("error")
    if error:
        # Scholar may report an empty successful search through this field.
        if (raw.get("search_metadata", {}).get("status") == "Success"
                and "hasn't returned any results" in str(error) and not raw.get("organic_results")):
            return raw
        raise RuntimeError("SerpAPI reported a search error; check the key, quota and query.")
    if raw.get("search_metadata", {}).get("status") in {"Error", "Processing"}:
        raise RuntimeError("SerpAPI search did not complete successfully.")
    return raw


def extract_doi(item: Dict[str, Any]) -> str:
    # Only explicit DOI metadata and this result's URLs, never the snippet:
    # snippets can mention a different paper's DOI.
    values = [item.get("doi"), item.get("link")]
    values.extend(resource.get("link") for resource in item.get("resources") or [])
    for value in values:
        if not value:
            continue
        match = DOI_PATTERN.search(urllib.parse.unquote(str(value)))
        if match:
            doi = match.group(0).rstrip(".,;")
            if doi.lower().endswith(".pdf"):
                doi = doi[:-4]
            # Remove unmatched closing punctuation but preserve valid DOI parentheses.
            while doi.endswith(")") and doi.count(")") > doi.count("("):
                doi = doi[:-1]
            return doi
    return "N/A"


def extract_entries(raw: Dict[str, Any]) -> Dict[str, Any]:
    entries = []
    for item in raw.get("organic_results") or []:
        publication = item.get("publication_info") or {}
        summary = publication.get("summary") or ""
        year = re.search(r"\b(?:19|20)\d{2}\b", summary)
        cited = ((item.get("inline_links") or {}).get("cited_by") or {}).get("total") or 0
        entries.append({
            "title": item.get("title") or "", "doi": extract_doi(item),
            "year": year.group(0) if year else "N/A", "source": summary,
            "cited_by": int(cited),
            "authors": ", ".join(a.get("name", "") for a in publication.get("authors") or []),
            "result_id": item.get("result_id") or "", "link": item.get("link") or "",
            "snippet": item.get("snippet") or "", "resources": item.get("resources") or [],
            "search_source": "google_scholar",
        })
    total = (raw.get("search_information") or {}).get("total_results")
    return {"total": int(total) if total is not None else None, "entries": entries}


def collect_entries(
    api_key: str, query: str, limit: int, page_size: int = 20, start: int = 0,
    sort: str = "relevance", from_year: Optional[int] = None,
    language: str = "en", timeout: int = 45,
) -> Dict[str, Any]:
    entries = []
    seen = set()
    scanned = 0
    total = None
    requests = 0
    offset = start
    while scanned < limit:
        count = min(20, max(1, page_size), limit - scanned)
        raw = scholar_request(api_key, query, count, offset, sort, from_year, language, timeout)
        requests += 1
        parsed = extract_entries(raw)
        if total is None:
            total = parsed["total"]
        page = parsed["entries"][:count]
        scanned += len(page)
        added = 0
        for entry in page:
            identity = entry["result_id"] or (entry["title"], entry["link"], entry["doi"].lower())
            if identity not in seen:
                seen.add(identity)
                entries.append(entry)
                added += 1
        if not page or not added:
            break
        # Follow only the next offset, rebuilding our request with the same options.
        # Hit counts are approximate, and a short page can still have a next page.
        pagination = raw.get("serpapi_pagination") or raw.get("pagination") or {}
        next_url = pagination.get("next") or pagination.get("next_link")
        if not next_url:
            break
        try:
            next_offset = int(urllib.parse.parse_qs(urllib.parse.urlsplit(next_url).query)["start"][0])
        except (KeyError, ValueError, TypeError):
            raise RuntimeError("SerpAPI returned an invalid pagination offset.") from None
        if next_offset <= offset:
            break
        offset = next_offset
    if sort == "year":
        # Sorting applies to this bounded fetched set, not all Scholar hits.
        entries.sort(key=lambda entry: int(entry["year"]) if entry["year"].isdigit() else 0, reverse=True)
    return {
        "search_source": "google_scholar", "query": query, "sort": sort,
        "from_year": from_year, "total": total, "scanned": scanned,
        "api_requests": requests, "count": len(entries), "entries": entries,
    }


def write_doi_file(entries: list, path: Path) -> None:
    """Export one DOI per line for the original downloader's --doi-file option."""
    dois = []
    seen = set()
    for entry in entries:
        doi = (entry.get("doi") or "").strip()
        if not doi or doi.upper() == "N/A" or doi.lower() in seen:
            continue
        seen.add(doi.lower())
        dois.append(doi)
    path.write_text("\n".join(dois) + ("\n" if dois else ""), encoding="utf-8")


def emit_output(payload: Dict[str, Any], args: argparse.Namespace) -> None:
    if args.json:
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(args.out)
        else:
            print(text)
        return
    print(f"Query: {payload['query']} | Sort: {payload['sort']} | From year: {payload['from_year']}")
    print(f"Total hits (approximate): {payload['total']} | Scanned: {payload['scanned']} | API requests: {payload['api_requests']}")
    for idx, entry in enumerate(payload["entries"], 1):
        print(f"{idx}. {entry['title']}\n   DOI: {entry['doi']} | Year: {entry['year']} | Cited by: {entry['cited_by']}")
        print(f"   Source: {entry['source']}\n   Link: {entry['link']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_search_arguments(parser)
    parser.add_argument("--count", type=positive_int, default=20, help="Maximum entries to scan across pages")
    parser.add_argument("--start", type=int, default=0, help="First result offset")
    parser.add_argument("--doi-out", help="Write unique DOIs, one per line, for download_open_access.py --doi-file")
    args = parser.parse_args()
    if args.start < 0:
        parser.error("--start must be non-negative")
    if args.out and not args.json:
        parser.error("--out requires --json")
    if args.out and args.doi_out and Path(args.out).resolve() == Path(args.doi_out).resolve():
        parser.error("--out and --doi-out must use different paths")
    api_key = args.api_key or os.environ.get("SERPAPI_API_KEY")
    if not api_key:
        print("Missing API key. Set SERPAPI_API_KEY or use --api-key.", file=sys.stderr)
        return 2
    try:
        payload = collect_entries(
            api_key, build_query(args), args.count, args.page_size, args.start,
            resolve_sort(args), resolve_from_year(args), args.language, args.timeout,
        )
        if args.doi_out:
            write_doi_file(payload["entries"], Path(args.doi_out))
        emit_output(payload, args)
    except (RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
