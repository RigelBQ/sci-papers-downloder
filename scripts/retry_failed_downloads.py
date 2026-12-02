#!/usr/bin/env python3
"""Download open copies of known DOIs, or retry failed rows in previous reports."""

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

from download_open_access import (
    FallbackConfig,
    attempt_scihub_fallback,
    resolve_scihub_command,
    safe_filename,
)
from download_pmc_copy import make_context, recover_doi


CA_BUNDLE = Path(__file__).resolve().parents[1] / "certificates" / "cacert.pem"
RETRY_STATUSES = {"failed", "no_oa", "no_download_url", "landing_page_only"}


def normalize_doi(value):
    if not isinstance(value, str):
        raise ValueError("Expected a DOI.")
    doi = value.strip()
    if re.match(r"^https?://(?:dx\.)?doi\.org/", doi, re.I):
        doi = urllib.parse.unquote(urllib.parse.urlsplit(doi).path[1:])
    else:
        doi = re.sub(r"^doi:\s*", "", doi, flags=re.I)
    if not re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi):
        raise ValueError("Expected a DOI such as 10.1234/example.")
    return doi


def collect_dois(args):
    candidates = {}
    completed = set()

    def add(value):
        doi = normalize_doi(value)
        candidates.setdefault(doi.casefold(), doi)

    for value in args.doi:
        add(value)
    if args.doi_file:
        raw = args.doi_file.read_bytes()
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        for number, line in enumerate(raw.decode(encoding).splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                try:
                    add(line)
                except ValueError as exc:
                    raise ValueError(f"{args.doi_file}, line {number}: {exc}") from exc

    for path in args.retry_report:
        report = json.loads(path.read_bytes())
        rows = report.get("results") if isinstance(report, dict) else None
        if not isinstance(rows, list):
            raise ValueError(f"{path}: expected a download report with a 'results' list.")
        for number, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise ValueError(f"{path}, result {number}: expected a DOI and status.")
            try:
                doi = normalize_doi(row.get("doi"))
            except ValueError as exc:
                raise ValueError(f"{path}, result {number}: {exc}") from exc
            status = row.get("status")
            if status == "downloaded":
                completed.add(doi.casefold())
            elif isinstance(status, str) and status in RETRY_STATUSES:
                add(doi)
            else:
                raise ValueError(f"{path}, result {number}: unrecognized download status.")
    return [doi for key, doi in candidates.items() if key not in completed], len(completed)


def try_original_fallback(result, outdir, fallback):
    result["fallback_attempted"] = False
    if result["status"] == "downloaded" or fallback is None:
        return
    if fallback.command is None:
        result["fallback_error"] = "scihub_cli_not_available"
        return

    result["fallback_attempted"] = True
    base = safe_filename(result.get("title") or result["doi"], "paper")
    try:
        ok, path, _, error = attempt_scihub_fallback(result["doi"], outdir, base, fallback)
    except OSError:
        result["fallback_error"] = "scihub_cli_io_error"
        return
    if ok:
        result.update(status="downloaded", path=path, error=None,
                      resolved_url=None, download_method="scihub_fallback")
    else:
        # The original CLI appends raw subprocess logs. Only expose the category.
        result["fallback_error"] = (error or "scihub_cli_failed").split(":", 1)[0]


def write_report(path, summary):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as output:
            temp_path = Path(output.name)
            json.dump(summary, output, indent=2, ensure_ascii=False)
            output.write("\n")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def main(argv=None):
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doi", action="append", default=[], help="DOI or DOI URL (repeatable)")
    parser.add_argument("--doi-file", type=Path, help="One DOI per line")
    parser.add_argument("--retry-report", type=Path, action="append", default=[],
                        help="Retry unsuccessful DOIs from a previous download JSON (repeatable)")
    parser.add_argument("--outdir", type=Path, default=Path("downloads"))
    parser.add_argument("--email", help="Unpaywall contact email (default: UNPAYWALL_EMAIL)")
    parser.add_argument("--timeout", type=int, default=15, help="Per-request network timeout in seconds")
    parser.add_argument("--scihub-fallback", choices=["off", "auto"], default="off",
                        help="Enable the original fallback only after open copies are exhausted")
    parser.add_argument("--json", action="store_true", help="Print the JSON report")
    parser.add_argument("--out", type=Path, help="Write a JSON report to this path")
    args = parser.parse_args(argv)
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    if not (args.doi or args.doi_file or args.retry_report):
        parser.error("Provide --doi, --doi-file, or --retry-report")
    inputs = [p for p in [args.doi_file, *args.retry_report] if p is not None]
    if args.out and args.out.resolve() in {p.resolve() for p in inputs}:
        parser.error("--out must differ from the input file and original reports")
    try:
        dois, previous_successes = collect_dois(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    results = []
    if dois:
        email = (args.email or os.environ.get("UNPAYWALL_EMAIL") or "").strip()
        if not email:
            parser.error("Set UNPAYWALL_EMAIL or provide --email for DOI lookup.")
        try:
            context = make_context(CA_BUNDLE)
            args.outdir.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as exc:
            parser.error(f"Unable to prepare secure downloads: {exc}")
        fallback = None
        if args.scihub_fallback == "auto":
            command, error = resolve_scihub_command(None)
            fallback = FallbackConfig("auto", command, email, 180, error)
        for doi in dois:
            result = recover_doi(doi, email, args.outdir, context, timeout=args.timeout)
            try_original_fallback(result, args.outdir, fallback)
            results.append(result)

    downloaded = sum(item["status"] == "downloaded" for item in results)
    summary = {
        "attempted_count": len(results), "downloaded_count": downloaded,
        "failed_count": len(results) - downloaded,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "previously_downloaded_count": previous_successes,
        "scihub_fallback_mode": args.scihub_fallback, "results": results,
    }
    if args.out:
        try:
            write_report(args.out, summary)
        except OSError as exc:
            print(f"Could not write report: {exc}", file=sys.stderr)
            print(json.dumps(summary, ensure_ascii=True))
            return 2
    if args.json and not args.out:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(f"Downloaded {downloaded} / attempted {len(results)}. "
              f"Previously downloaded: {previous_successes}.")
        if args.out:
            print(args.out)
        else:
            for item in results:
                print(item["doi"], item["status"], item.get("path") or item.get("error") or "")
                for url in item.get("landing_urls", []):
                    print(f"  {url}")
    return 0 if downloaded or not dois else 1


if __name__ == "__main__":
    sys.exit(main())
