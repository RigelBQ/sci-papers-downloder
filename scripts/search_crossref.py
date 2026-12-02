#!/usr/bin/env python3
"""Find paper DOIs in Crossref's public Works API."""

import argparse
from datetime import date
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from search_google_scholar import emit_output, positive_int, resolve_from_year, write_doi_file


ENDPOINT = "https://api.crossref.org/works"
PAPER_TYPES = "type:journal-article,type:proceedings-article,type:posted-content"


def fetch_page(params, timeout, endpoint=ENDPOINT):
    request = urllib.request.Request(endpoint + "?" + urllib.parse.urlencode(params),
                                     headers={"User-Agent": "sci-papers-downloder/crossref",
                                              "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise RuntimeError(f"Crossref HTTP {exc.code}") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError("Crossref network or response error") from None
    message = data.get("message") if isinstance(data, dict) and data.get("status") == "ok" else None
    if not isinstance(message, dict) or not isinstance(message.get("items"), list):
        raise RuntimeError("Invalid Crossref Works response")
    return message


def parse_work(item):
    doi = (item.get("DOI") or "").strip()
    dates = (item.get("published") or item.get("issued") or {}).get("date-parts") or [[]]
    authors = []
    for author in item.get("author") or []:
        name = author.get("name") or " ".join(filter(None, [author.get("given"), author.get("family")]))
        if name:
            authors.append(name)
    return {
        "doi": doi if re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi) else "N/A",
        "title": (item.get("title") or [""])[0],
        "year": str(dates[0][0]) if dates[0] and dates[0][0] else "N/A",
        "source": (item.get("container-title") or [""])[0],
        "cited_by": item.get("is-referenced-by-count") or 0, "authors": ", ".join(authors),
        "link": item.get("URL") or "", "type": item.get("type"), "search_source": "crossref",
    }


MEMBERS = {"wiley": "311", "acs": "316", "rsc": "292", "aaas": "221"}


def resolve_scope(args):
    value = (args.publisher or args.journal or "").strip()
    if args.publisher:
        member = MEMBERS.get(value.casefold(), value)
        if re.fullmatch(r"[1-9][0-9]*", member):
            return "member:" + member, 0
        catalog = "members"
    else:
        if value.casefold() == "science":
            value = "0036-8075"
        if re.fullmatch(r"[0-9]{4}-?[0-9]{3}[0-9Xx]", value):
            issn = value.replace("-", "").upper()
            return "issn:" + issn[:4] + "-" + issn[4:], 0
        catalog = "journals"
    params = {"query": value, "rows": 50}
    if args.mailto:
        params["mailto"] = args.mailto
    items = fetch_page(params, args.timeout, "https://api.crossref.org/" + catalog)["items"]
    matches = set()
    for item in items:
        if args.publisher:
            names = [item["primary-name"], *item.get("names", [])]
            scope = "member:" + str(item["id"])
        else:
            names = [item["title"]]
            if not item.get("ISSN"):
                continue
            scope = ",".join("issn:" + issn for issn in sorted(item["ISSN"]))
        if any(value.casefold() == name.strip().casefold() for name in names):
            matches.add(scope)
    if len(matches) != 1:
        raise RuntimeError(f"Cannot uniquely resolve {value!r}. Supply a Crossref member ID or journal ISSN.")
    return matches.pop(), 1


def search(args):
    year = resolve_from_year(args)
    query = args.title or args.keywords
    params = {"filter": PAPER_TYPES, "offset": args.start,
              "sort": "score" if query else "published", "order": "desc"}
    if query:
        params["query.bibliographic" if args.title else "query"] = query
    if year:
        params["filter"] += f",from-pub-date:{year:04d}-01-01,until-pub-date:{date.today().isoformat()}"
    if args.mailto:
        params["mailto"] = args.mailto
    result = {"search_source": "crossref", "query": query, "from_year": year, "sort": params["sort"],
              "entries": [], "total": None, "scanned": 0, "api_requests": 0, "next_start": None}
    seen = set()
    if args.publisher or args.journal:
        try:
            scope, requests = resolve_scope(args)
        except RuntimeError as exc:
            result.update(error=str(exc), count=0, api_requests=1)
            return result
        params["filter"] = params["filter"].replace(PAPER_TYPES, "type:journal-article," + scope)
        result.update(scope=scope, api_requests=requests)
    while result["scanned"] < args.count:
        rows = min(args.page_size, 1000, args.count - result["scanned"])
        params["rows"] = rows
        result["api_requests"] += 1
        try:
            page = fetch_page(params, args.timeout)
        except RuntimeError as exc:
            result["error"] = str(exc)
            break
        items = page["items"][:rows]
        result["total"] = page.get("total-results")
        result["scanned"] += len(items)
        for item in items:
            entry = parse_work(item)
            key = entry["doi"].casefold()
            if key != "n/a" and key in seen:
                continue
            seen.add(key)
            result["entries"].append(entry)
        offset = args.start + result["scanned"]
        more = len(items) == rows and (result["total"] is None or offset < result["total"])
        result["next_start"] = offset if more and offset < 10000 else None
        if result["next_start"] is None:
            break
        params["offset"] = result["next_start"]
    if year:
        result["entries"].sort(key=lambda e: int(e["year"]) if e["year"].isdigit() else 0, reverse=True)
        result["sort"] = "year_within_relevance_results"
    result["count"] = len(result["entries"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keywords")
    mode.add_argument("--title", help="Bibliographic title search, ranked by relevance")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--publisher", help="Crossref member name, ID, or Wiley/ACS/RSC/AAAS")
    scope.add_argument("--journal", help="Journal title or ISSN")
    parser.add_argument("--count", type=positive_int, default=20)
    parser.add_argument("--page-size", type=positive_int, default=50)
    parser.add_argument("--start", type=int, default=0, help="Result offset for a bounded search")
    parser.add_argument("--timeout", type=positive_int, default=30)
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--years-back", type=positive_int, default=3)
    parser.add_argument("--from-year", type=positive_int)
    parser.add_argument("--mailto", default=os.environ.get("CROSSREF_MAILTO"), help="Optional contact for Crossref")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--doi-out", type=Path)
    args = parser.parse_args(argv)
    if not any((args.keywords, args.title, args.publisher, args.journal)):
        parser.error("Provide a topic, title, publisher or journal")
    if any(value is not None and not value.strip() for value in (args.publisher, args.journal)):
        parser.error("Provide a publisher or journal identifier")
    if args.start < 0 or args.start + args.count > 10000:
        parser.error("Use a nonnegative start and a bounded search within the first 10000 results")
    if args.out and not args.json:
        parser.error("--out requires --json")
    if args.out and args.doi_out and args.out.resolve() == args.doi_out.resolve():
        parser.error("--out and --doi-out must differ")
    result = search(args)
    if args.doi_out:
        write_doi_file(result["entries"], args.doi_out)
    emit_output(result, args)
    if "error" in result:
        print(result["error"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
