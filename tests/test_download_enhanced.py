"""Regression tests for the user-facing retry and reporting entry point."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import retry_failed_downloads as cli


class EnhancedDownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "retry.json"

    def invoke(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main([str(arg) for arg in args])

    def report(self, name, rows):
        path = self.root / name
        path.write_text(json.dumps({"results": rows}), encoding="utf-8-sig")
        return path

    def test_retry_fifteen_papers_skips_four_and_requires_no_search_keys(self):
        dois = [f"10.1234/paper-{index}" for index in range(15)]
        report = self.report("original.json", [
            {"doi": doi, "status": "downloaded" if i < 4 else "failed"}
            for i, doi in enumerate(dois)
        ])
        def receive(doi, email, outdir, context, timeout):
            self.assertEqual(email, "reader@example.org")
            return {"doi": doi, "status": "landing_page_only", "attempts": [],
                    "landing_urls": ["https://example.org/article"]}
        with patch.dict(os.environ, {}, clear=True), patch.object(
            cli, "recover_doi", side_effect=receive
        ) as recover, patch.object(cli, "resolve_scihub_command") as fallback:
            code = self.invoke("--email", "reader@example.org", "--retry-report", report,
                               "--outdir", self.root, "--out", self.out)
        self.assertEqual(code, 1)
        self.assertEqual([call.args[0] for call in recover.call_args_list], dois[4:])
        fallback.assert_not_called()
        summary = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(summary["downloaded_count"], 0)
        self.assertEqual(summary["failed_count"], 11)
        self.assertEqual(summary["previously_downloaded_count"], 4)
        self.assertEqual(len(summary["results"]), 11)
        self.assertNotIn("reader@example.org", self.out.read_text(encoding="utf-8"))

    def test_retry_across_reports_and_doi_file_prefers_any_success(self):
        first = self.report("first.json", [{"doi": "10.1234/a", "status": "failed"}])
        second = self.report("second.json", [{"doi": "https://doi.org/10.1234/A", "status": "downloaded"}])
        doi_file = self.root / "dois.txt"
        doi_file.write_text("# Prior failures\n10.1234/a\ndoi:10.1234/B\n", encoding="utf-16")
        result = {"doi": "10.1234/B", "status": "downloaded", "path": "b.pdf"}
        with patch.object(cli, "recover_doi", return_value=result) as recover:
            code = self.invoke("--doi-file", doi_file, "--doi", "https://doi.org/10.1234/B",
                               "--retry-report", first, "--retry-report", second, "--out", self.out,
                               "--email", "reader@example.org", "--outdir", self.root)
        self.assertEqual(code, 0)
        self.assertEqual(recover.call_count, 1)
        self.assertEqual(recover.call_args.args[0], "10.1234/B")

    def test_nothing_to_retry_can_run_without_email_or_network(self):
        report = self.report("original.json", [{"doi": "10.1234/a", "status": "downloaded"}])
        with patch.dict(os.environ, {}, clear=True), patch.object(cli, "make_context") as context:
            self.assertEqual(self.invoke("--retry-report", report, "--out", self.out), 0)
        context.assert_not_called()
        self.assertEqual(json.loads(self.out.read_text())["results"], [])

    def test_input_is_preserved_when_output_aliases_it(self):
        report = self.report("original.json", [{"doi": "10.1234/a", "status": "failed"}])
        before = report.read_bytes()
        with self.assertRaises(SystemExit) as caught:
            self.invoke("--retry-report", report, "--out", report)
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(report.read_bytes(), before)

    def test_rejects_search_report_and_malformed_download_report(self):
        path = self.root / "bad.json"
        for content in [{"entries": []}, {"results": [{"doi": "10.1234/a"}]}]:
            with self.subTest(content=content):
                path.write_text(json.dumps(content))
                with self.assertRaises(SystemExit) as caught:
                    self.invoke("--retry-report", path)
                self.assertEqual(caught.exception.code, 2)

    def test_explicit_fallback_does_not_expose_external_client_output(self):
        error = "scihub_cli_no_pdf_exit_1: network details including reader@example.org"
        common = {"doi": "10.1234/paper", "status": "no_oa", "error": "no_open_copy"}
        with patch.object(cli, "resolve_scihub_command", return_value=(["scihub-cli"], None)), \
             patch.object(cli, "recover_doi", return_value=common), \
             patch.object(cli, "attempt_scihub_fallback", return_value=(False, None, None, error)):
            code = self.invoke("--doi", "10.1234/paper", "--scihub-fallback", "auto",
                               "--email", "reader@example.org", "--outdir", self.root, "--out", self.out)
        self.assertEqual(code, 1)
        row = json.loads(self.out.read_text())["results"][0]
        self.assertTrue(row["fallback_attempted"])
        self.assertEqual(row["fallback_error"], "scihub_cli_no_pdf_exit_1")
        self.assertNotIn("reader@example.org", self.out.read_text())


if __name__ == "__main__":
    unittest.main()
