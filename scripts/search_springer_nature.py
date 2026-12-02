#!/usr/bin/env python3
"""Search Springer Nature Meta v2 and export article DOIs."""

import json
import os
import sys

from publisher_search_common import entry, request, run_search, search_parser


SPRINGER = "https://api.springernature.com/meta/v2/json"


def springer_page(args, start, rows):
    term = (args.title or args.keywords).replace("\\", "\\\\").replace('"', '\\"')
    query = ('title:' if args.title else 'keyword:') + f'"{term}" AND type:Journal'
    params = {"q": query, "s": start + 1, "p": rows, "api_key": args.api_key}
    data = json.loads(request(SPRINGER, params, "application/json", args.timeout))
    if not isinstance(data.get("records"), list) or not data.get("result"):
        raise RuntimeError("Springer Nature returned an invalid metadata response")
    total = int(data["result"][0]["total"])
    entries = [entry("springer_nature", r.get("doi"), r.get("title"), r.get("publicationDate"),
                     r.get("publicationName") or r.get("journalTitle"),
                     [a.get("creator") for a in r.get("creators") or []]) for r in data["records"]]
    return entries, total, start + len(entries)


def main(argv=None):
    parser = search_parser(__doc__)
    parser.add_argument("--api-key", default=os.environ.get("SPRINGER_NATURE_API_KEY"))
    args = parser.parse_args(argv)
    if not args.api_key:
        parser.error("Missing SPRINGER_NATURE_API_KEY")
    return run_search(parser, args, "springer_nature", springer_page)


if __name__ == "__main__":
    sys.exit(main())
