import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import search_crossref as crossref
from download_open_access import load_dois


class CrossrefTests(unittest.TestCase):
    def run_search(self, pages, *options):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            report, dois = folder / "results.json", folder / "doi.txt"
            dois.write_text("stale", encoding="utf-8")
            calls = []

            def fetch(params, timeout):
                calls.append(dict(params))
                value = pages[len(calls) - 1]
                if isinstance(value, Exception):
                    raise value
                return value

            with patch.object(crossref, "fetch_page", side_effect=fetch), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = crossref.main([*options, "--json", "--out", str(report), "--doi-out", str(dois)])
            exported = load_dois(argparse.Namespace(doi=[], doi_file=str(dois)))
            return code, json.loads(report.read_text(encoding="utf-8")), exported, calls

    def test_pagination_budget_metadata_and_download_handoff(self):
        paper = {"DOI": "10.1234/A", "title": ["Example"], "published": {"date-parts": [[2025]]},
                 "container-title": ["Journal"], "author": [{"given": "A", "family": "Li"}]}
        pages = [{"items": [paper, {"DOI": "10.1234/a"}], "total-results": 8},
                 {"items": [{"DOI": "10.1234/B"}], "total-results": 8}]
        code, result, dois, calls = self.run_search(pages, "--keywords", "solar", "--count", "3",
                                                  "--page-size", "2", "--from-year", "2024")
        self.assertEqual(code, 0)
        self.assertEqual([(p["offset"], p["rows"]) for p in calls], [(0, 2), (2, 1)])
        self.assertIn("from-pub-date:2024-01-01", calls[0]["filter"])
        self.assertEqual(calls[0]["sort"], "score")
        self.assertIn("until-pub-date:", calls[0]["filter"])
        self.assertEqual(dois, ["10.1234/A", "10.1234/B"])
        self.assertEqual(result["next_start"], 3)
        self.assertEqual(result["entries"][0]["authors"], "A Li")
        self.assertEqual(result["entries"][0]["search_source"], "crossref")

    def test_missing_doi_never_uses_cited_doi(self):
        code, result, dois, calls = self.run_search([{"items": [{"reference": [{"DOI": "10.1234/cited"}]}]}],
                                                   "--title", "Paper", "--start", "3")
        self.assertEqual(code, 0)
        self.assertEqual(dois, [])
        self.assertEqual(result["entries"][0]["doi"], "N/A")
        self.assertEqual(calls[0]["query.bibliographic"], "Paper")
        self.assertIsNone(result["next_start"])

    def test_partial_failure_reports_error_and_keeps_prior_dois(self):
        pages = [{"items": [{"DOI": "10.1234/a"}]}, RuntimeError("Crossref HTTP 429")]
        code, result, dois, _ = self.run_search(pages, "--keywords", "solar", "--page-size", "1")
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "Crossref HTTP 429")
        self.assertEqual(dois, ["10.1234/a"])

    def test_empty_success(self):
        code, result, dois, _ = self.run_search([{"items": [], "total-results": 0}], "--keywords", "solar")
        self.assertEqual((code, result["count"], dois), (0, 0, []))

    def test_scoped_search(self):
        for option, value, scope in [("--journal", "Science", "issn:0036-8075"),
                                     ("--publisher", "RSC", "member:292"),
                                     ("--publisher", "16", "member:16")]:
            with self.subTest(value=value):
                code, result, _, calls = self.run_search([{"items": []}], option, value)
                self.assertEqual((code, result["scope"]), (0, scope))
                self.assertEqual(calls[0]["filter"], "type:journal-article," + scope)

    def test_catalog_requires_unique_exact_match(self):
        args = argparse.Namespace(publisher=None, journal="Example", mailto=None, timeout=10)
        items = [{"title": "Example", "ISSN": ["1234-0000"]}]
        with patch.object(crossref, "fetch_page", return_value={"items": items}):
            self.assertEqual(crossref.resolve_scope(args), ("issn:1234-0000", 1))
            items.append({"title": "Example", "ISSN": ["1234-0001"]})
            with self.assertRaises(RuntimeError):
                crossref.resolve_scope(args)
