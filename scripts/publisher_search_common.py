"""Shared CLI, paging and DOI output for publisher searches."""

import argparse
from datetime import date
import http.client
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from search_google_scholar import emit_output, positive_int, resolve_from_year, write_doi_file


def request(endpoint, params, accept, timeout):
    url = endpoint + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "sci-papers-downloder/1.3"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        raise RuntimeError(f"HTTP {exc.code}") from None
    except (OSError, http.client.HTTPException):
        # A Springer request URL contains the user's key.
        raise RuntimeError("Publisher network request failed") from None


def entry(provider, doi, title, published, journal, authors):
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (doi or "").strip(), flags=re.I)
    valid = bool(re.fullmatch(r"10\.\d{4,9}/\S+", doi))
    year = re.match(r"\d{4}", published or "")
    return {"doi": doi if valid else "N/A", "title": title or "", "source": journal or "",
            "year": year.group() if year else "N/A", "authors": ", ".join(filter(None, authors)),
            "cited_by": None, "search_source": provider, "link": "https://doi.org/" + doi if valid else ""}


def search_parser(description):
    parser = argparse.ArgumentParser(description=description)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--title")
    mode.add_argument("--keywords")
    parser.add_argument("--count", type=positive_int, default=20)
    parser.add_argument("--page-size", type=positive_int, default=10)
    parser.add_argument("--start", type=int, default=0, help="Zero-based result offset")
    parser.add_argument("--timeout", type=positive_int, default=30)
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--years-back", type=positive_int, default=3)
    parser.add_argument("--from-year", type=positive_int)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--doi-out", type=Path)
    return parser


def validate_search_args(parser, args):
    if args.start < 0 or (args.out and not args.json):
        parser.error("--start must be non-negative and --out requires --json")
    if args.out and args.doi_out and args.out.resolve() == args.doi_out.resolve():
        parser.error("--out and --doi-out must differ")


def run_search(parser, args, source, fetch):
    validate_search_args(parser, args)
    year = resolve_from_year(args)
    result = {"search_source": source, "query": args.title or args.keywords, "from_year": year,
              "sort": "year_within_fetched_results" if year else "provider_default", "total": None,
              "scanned": 0, "api_requests": 0, "entries": [], "next_start": None}
    seen = set()
    start = args.start
    while result["scanned"] < args.count:
        rows = min(args.count - result["scanned"], args.page_size, 10)
        result["api_requests"] += 1
        try:
            entries, total, following = fetch(args, start, rows)
        except (RuntimeError, ValueError, ET.ParseError, AttributeError, KeyError, TypeError, IndexError) as exc:
            result["error"] = str(exc) if isinstance(exc, RuntimeError) else "Invalid publisher response"
            break
        result["total"] = total
        if len(entries) > rows:
            following = start + rows
        for row in entries[:rows]:
            if year and (not row["year"].isdigit() or not year <= int(row["year"]) <= date.today().year):
                continue
            doi = row["doi"].casefold()
            if doi != "n/a" and doi in seen:
                continue
            seen.add(doi)
            result["entries"].append(row)
        result["scanned"] += min(rows, len(entries))
        result["next_start"] = following if entries and start < following < total else None
        if result["next_start"] is None:
            break
        start = following
    if year:
        result["entries"].sort(key=lambda row: row["year"], reverse=True)
    result["count"] = len(result["entries"])
    return output_search(result, args)


def output_search(result, args):
    if args.doi_out:
        write_doi_file(result["entries"], args.doi_out)
    emit_output(result, args)
    if "error" in result:
        print(result["error"], file=sys.stderr)
        return 1
    return 0
