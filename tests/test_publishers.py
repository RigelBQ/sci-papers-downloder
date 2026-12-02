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
import search_springer_nature
from download_open_access import load_dois


class PublisherSearchTests(unittest.TestCase):
    def search(self, provider, pages, *options):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "results.json"
            dois = Path(folder) / "dois.txt"
            with patch.object(provider, "request", side_effect=pages) as fetch, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = provider.main(["--json", "--out", str(report),
                                        "--doi-out", str(dois), *options])
            return (code, json.loads(report.read_text(encoding="utf-8")),
                    load_dois(argparse.Namespace(doi=[], doi_file=dois)), fetch.call_args_list)

    def test_springer_pagination_filter_and_export(self):
        def page(*records):
            return json.dumps({"result": [{"total": "8"}], "records": records})
        def article(doi, year):
            return {"doi": doi, "publicationDate": year, "creators": [{"creator": "Li"}]}
        pages = [page(article("10.1234/A", "2024"), article("10.1234/b", "2018")),
                 page(article("10.1234/a", "2024"), article("https://doi.org/10.1234/C", "2025"))]
        code, result, dois, calls = self.search(search_springer_nature, pages, "--keywords", "solar",
                                                "--from-year", "2020", "--count", "4",
                                                "--page-size", "2", "--api-key", "test-value")
        self.assertEqual((code, dois), (0, ["10.1234/C", "10.1234/A"]))
        self.assertEqual((result["scanned"], result["next_start"]), (4, 4))
        self.assertEqual([c.args[1]["s"] for c in calls], [1, 3])
        self.assertEqual(calls[0].args[1]["q"], 'keyword:"solar" AND type:Journal')
        self.assertNotIn("test-value", json.dumps(result))

    def test_springer_requires_key_before_network(self):
        with patch.dict(search_springer_nature.os.environ, {}, clear=True), patch.object(search_springer_nature, "request") as fetch, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
            search_springer_nature.main(["--keywords", "solar"])
        self.assertEqual(failure.exception.code, 2)
        fetch.assert_not_called()
