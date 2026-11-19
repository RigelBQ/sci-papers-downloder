"""Offline behavioral tests; no API quota or real downloads required."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import search_google_scholar as search
from download_open_access import load_dois


def result(identifier, doi=None, year=2025):
    return {
        "result_id": identifier, "title": "Paper " + identifier,
        "link": "https://doi.org/" + doi if doi else "https://example.org/" + identifier,
        "publication_info": {"summary": f"A Author - Journal, {year} - publisher.org",
                             "authors": [{"name": "A Author"}]},
        "inline_links": {"cited_by": {"total": 42}},
    }


def page(items, next_offset=None, total=None):
    payload = {"organic_results": items, "search_metadata": {"status": "Success"}}
    if total is not None:
        payload["search_information"] = {"total_results": total}
    if next_offset is not None:
        payload["serpapi_pagination"] = {"next": f"https://serpapi.com/search.json?start={next_offset}"}
    return payload


class ScholarSearchTests(unittest.TestCase):
    def test_metadata_and_missing_doi_are_preserved(self):
        parsed = search.extract_entries(page([result("a", "10.1234/example"), result("b")], total=2))
        self.assertEqual(parsed["total"], 2)
        self.assertEqual(parsed["entries"][0]["cited_by"], 42)
        self.assertEqual(parsed["entries"][0]["authors"], "A Author")
        self.assertEqual(parsed["entries"][0]["year"], "2025")
        self.assertEqual(parsed["entries"][1]["doi"], "N/A")

    def test_doi_url_decoding_resources_and_balanced_parentheses(self):
        self.assertEqual(search.extract_doi({"link": "https://doi.org/10.1234%2Fabc(1)?x=2"}), "10.1234/abc(1)")
        self.assertEqual(search.extract_doi({"resources": [{"link": "https://example.org/10.1234/abc.pdf"}]}), "10.1234/abc")
        self.assertEqual(search.extract_doi({"doi": "10.1234/abc)."}), "10.1234/abc")
        self.assertEqual(search.extract_doi({"snippet": "Also see 10.1234/another-paper"}), "N/A")

    def test_empty_and_missing_metadata(self):
        self.assertEqual(search.extract_entries({})["entries"], [])
        entry = search.extract_entries({"organic_results": [{"title": "Citation only"}]})["entries"][0]
        self.assertEqual((entry["doi"], entry["year"], entry["cited_by"]), ("N/A", "N/A", 0))

    @patch.object(search, "scholar_request")
    def test_short_pages_follow_offset_even_with_inaccurate_total(self, request):
        request.side_effect = [page([result("a")], 20, total=1), page([result("b")])]
        output = search.collect_entries("key", "topic", limit=30)
        self.assertEqual(output["scanned"], 2)
        self.assertEqual(output["count"], 2)
        self.assertEqual(request.call_args_list[1].args[3], 20)

    @patch.object(search, "scholar_request")
    def test_cap_and_local_year_ranking(self, request):
        request.side_effect = [page([result("a", year=2024), result("b", year=2026)], 2),
                               page([result("c", year=2025)], 3)]
        output = search.collect_entries("key", "topic", limit=3, page_size=2, sort="year")
        self.assertEqual(output["scanned"], 3)
        self.assertEqual([entry["result_id"] for entry in output["entries"]], ["b", "c", "a"])
        self.assertEqual(request.call_args_list[1].args[2], 1)

    @patch.object(search, "scholar_request")
    def test_repeated_page_stops_with_deduplicated_results(self, request):
        request.side_effect = [page([result("a")], 20), page([result("a")], 40)]
        output = search.collect_entries("key", "topic", limit=100)
        self.assertEqual(output["count"], 1)
        self.assertEqual(output["api_requests"], 2)

    @patch.object(search.urllib.request, "urlopen")
    def test_request_parameters_and_page_size_clamping(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"organic_results": []}'
        search.scholar_request("secret", "quantum materials", count=50, start=20,
                               sort="date", from_year=2023, language="zh-cn", timeout=17)
        req = urlopen.call_args.args[0]
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
        self.assertEqual(params["engine"], ["google_scholar"])
        self.assertEqual(params["num"], ["20"])
        self.assertEqual(params["q"], ["quantum materials"])
        self.assertEqual(params["api_key"], ["secret"])
        self.assertEqual(params["scisbd"], ["2"])
        self.assertEqual(params["as_ylo"], ["2023"])
        self.assertEqual(params["hl"], ["zh-cn"])
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 17)

    @patch.object(search.urllib.request, "urlopen")
    def test_year_order_does_not_enable_one_year_api_filter(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = b'{}'
        search.scholar_request("secret", "topic", sort="year", from_year=2024)
        self.assertNotIn("scisbd", urlopen.call_args.args[0].full_url)

    @patch.object(search.urllib.request, "urlopen")
    def test_errors_do_not_echo_credentials(self, urlopen):
        errors = [urllib.error.HTTPError("https://example.org/?api_key=secret", 401, "secret", None, None),
                  urllib.error.URLError("https://example.org/?api_key=secret"), TimeoutError("secret")]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                urlopen.side_effect = error
                with self.assertRaises(RuntimeError) as caught:
                    search.scholar_request("secret", "topic")
                self.assertNotIn("secret", str(caught.exception))

    @patch.object(search.urllib.request, "urlopen")
    def test_api_error_and_invalid_json(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        for body in (b'{"error": "Invalid key secret"}', b'not JSON', b'[]',
                     b'{"search_metadata": {"status": "Error"}}'):
            response.read.return_value = body
            with self.assertRaises(RuntimeError) as caught:
                search.scholar_request("secret", "topic")
            self.assertNotIn("secret", str(caught.exception))

    @patch.object(search.urllib.request, "urlopen")
    def test_successful_no_results_message(self, urlopen):
        payload = {"search_metadata": {"status": "Success"},
                   "error": "Google Scholar hasn't returned any results for this query."}
        urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        self.assertEqual(search.extract_entries(search.scholar_request("key", "topic"))["entries"], [])

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_key_fails_before_network(self):
        with patch.object(sys, "argv", ["search", "--keywords", "topic"]), patch.object(search, "scholar_request") as request:
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(search.main(), 2)
            self.assertIn("SERPAPI_API_KEY", stderr.getvalue())
            request.assert_not_called()

    @patch.dict(os.environ, {"SERPAPI_API_KEY": "secret"}, clear=True)
    @patch.object(search, "scholar_request", return_value=page([result("a")]))
    def test_search_cli_writes_json_without_elsevier_or_email(self, request):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.json"
            with patch.object(sys, "argv", ["search", "--keywords", "主题", "--latest", "--json", "--out", str(output)]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(search.main(), 0)
            payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["query"], "主题")
        self.assertEqual(payload["from_year"], date.today().year - 2)
        self.assertEqual(payload["sort"], "year")
        self.assertNotIn("secret", json.dumps(payload))


    @patch.dict(os.environ, {"SERPAPI_API_KEY": "key"}, clear=True)
    @patch.object(search, "scholar_request")
    def test_exported_dois_feed_original_downloader(self, request):
        request.return_value = page([result("a", "10.1234/ABC"), result("b", "10.1234/abc"),
                                    result("c"), result("d", "10.1234/def")])
        with tempfile.TemporaryDirectory() as directory:
            doi_file = Path(directory) / "dois.txt"
            argv = ["search", "--keywords", "topic", "--doi-out", str(doi_file), "--json"]
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(search.main(), 0)
            # The actual original loader reads the export without any adaptation.
            import argparse
            dois = load_dois(argparse.Namespace(doi=[], doi_file=str(doi_file)))
            self.assertEqual(dois, ["10.1234/ABC", "10.1234/def"])
            self.assertEqual(len(json.loads(stdout.getvalue())["entries"]), 4)

    @patch.dict(os.environ, {"SERPAPI_API_KEY": "key"}, clear=True)
    @patch.object(search, "scholar_request", return_value=page([result("a")]))
    def test_no_doi_clears_previous_export(self, request):
        with tempfile.TemporaryDirectory() as directory:
            doi_file = Path(directory) / "dois.txt"
            doi_file.write_text("10.1234/stale\n", encoding="utf-8")
            with patch.object(sys, "argv", ["search", "--keywords", "topic", "--doi-out", str(doi_file)]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(search.main(), 0)
            self.assertEqual(doi_file.read_text(encoding="utf-8"), "")

    def test_json_and_doi_outputs_cannot_overwrite_each_other(self):
        with patch.object(sys, "argv", ["search", "--keywords", "topic", "--json", "--out", "same.txt", "--doi-out", "./same.txt"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                search.main()
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
