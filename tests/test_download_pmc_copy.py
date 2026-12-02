import http.client
import io
import json
from email.message import Message
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import download_pmc_copy as oa


DOI = "10.1234/example"
PDF = b"%PDF-1.6\ntest content\n%%EOF\n"
PMC = "PMC234567"


class Response(io.BytesIO):
    def __init__(self, data, mime="application/json", status=200, **headers):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = mime
        for key, value in headers.items():
            self.headers[key.replace("_", "-")] = str(value)
        self.status = status

    def geturl(self):
        return self.url


def error(code, url):
    return urllib.error.HTTPError(url, code, "", None, io.BytesIO())


def bucket_list(*versions):
    root = '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
    for version in versions:
        root += f"<Contents><Key>metadata/{PMC}.{version}.json</Key></Contents>"
    return Response((root + "</ListBucketResult>").encode(), "application/xml")


def bucket_meta(version, doi=DOI, pdf=True):
    prefix = f"{PMC}.{version}"
    data = {"doi": doi}
    if pdf:
        data["pdf_url"] = f"s3://pmc-oa-opendata/{prefix}/{prefix}.pdf?md5=999"
    return Response(data)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outdir = Path(tmp.name)
        self.calls = []
        self.expected = []

        def open_response(req, timeout):
            self.calls.append(req.full_url)
            self.assertTrue(self.expected, "unexpected request " + req.full_url)
            prefix, value = self.expected.pop(0)
            self.assertTrue(req.full_url.startswith(prefix), (req.full_url, prefix))
            if isinstance(value, BaseException):
                raise value
            value.url = req.full_url
            return value

        opener = Mock()
        opener.open.side_effect = open_response
        self.enter_patch(patch("download_pmc_copy.urllib.request.build_opener", return_value=opener))
        self.enter_patch(patch("download_pmc_copy.time.sleep"))

    def enter_patch(self, manager):
        value = manager.start()
        self.addCleanup(manager.stop)
        return value

    def start(self, locations, is_oa=True):
        self.expected.append((oa.original.UNPAYWALL_URL, Response({
            "is_oa": is_oa, "title": "example", "oa_locations": locations,
            "best_oa_location": locations[0] if locations else None,
        })))

    def absent_converter(self):
        self.expected.append((oa.PMC_CONVERTER, Response({"status": "ok", "records": [
            {"requested-id": DOI, "status": "error", "errmsg": "Identifier not found in PMC"}
        ]})))

    def run_recovery(self, retries=1):
        result = oa.recover_doi(DOI, "reader@example.test", self.outdir, Mock(), retries=retries)
        self.assertEqual(self.expected, [])
        self.assertNotIn("reader", json.dumps(result))
        return result

    def normal_download(self, mode="auto"):
        fallback = oa.original.FallbackConfig(mode, ["scihub-cli"], None, 60)
        return oa.original.process_doi(DOI, "test@example.org", self.outdir, 15, fallback)

    def test_normal_primary_success_skips_pmc_and_fallback(self):
        location = {"url_for_pdf": "https://publisher.example/paper"}
        self.enter_patch(patch.object(oa.original, "unpaywall_lookup", return_value={
            "is_oa": True, "best_oa_location": location}))
        self.enter_patch(patch.object(oa.original, "fetch_url_bytes", return_value=(
            PDF, "application/pdf", location["url_for_pdf"])))
        fallback = self.enter_patch(patch.object(oa.original, "attempt_scihub_fallback"))
        self.assertEqual(self.normal_download()["download_method"], "unpaywall")
        self.assertEqual(self.calls, [])
        fallback.assert_not_called()

    def test_normal_failed_pdf_uses_official_copy_before_scihub(self):
        self.enter_patch(patch.object(oa.original, "unpaywall_lookup", return_value={
            "is_oa": True, "best_oa_location": {"url_for_pdf": "https://publisher.example/pdf"}}))
        self.enter_patch(patch.object(oa.original, "fetch_url_bytes", return_value=(
            b"<html>access denied</html>", "application/pdf", "https://publisher.example/pdf")))
        fallback = self.enter_patch(patch.object(oa.original, "attempt_scihub_fallback"))
        self.expected.extend([
            (oa.PMC_CONVERTER, Response({"records": [{"doi": DOI, "pmcid": PMC}]})),
            (oa.PMC_BUCKET + "/?list-type", bucket_list(1)),
            (oa.PMC_BUCKET + "/metadata", bucket_meta(1)),
            (oa.PMC_BUCKET + "/" + PMC, Response(PDF, "application/pdf")),
        ])
        result = self.normal_download()
        self.assertEqual(result["download_method"], "pmc_cloud")
        self.assertEqual(Path(result["path"]).read_bytes(), PDF)
        self.assertEqual(self.expected, [])
        fallback.assert_not_called()

    def test_normal_pmc_page_retained_with_scihub_off_or_unsuccessful(self):
        self.enter_patch(patch.object(oa.original, "unpaywall_lookup", return_value={"is_oa": False}))
        fallback = self.enter_patch(patch.object(oa.original, "attempt_scihub_fallback",
                                                 return_value=(False, None, None, "no_pdf")))
        for mode in ["off", "auto"]:
            self.expected.extend([
                (oa.PMC_CONVERTER, Response({"records": [{"doi": DOI, "pmcid": PMC}]})),
                (oa.PMC_BUCKET + "/?list-type", bucket_list(1)),
                (oa.PMC_BUCKET + "/metadata", bucket_meta(1, pdf=False)),
            ])
            result = self.normal_download(mode)
            self.assertEqual(result["status"], "landing_page_only")
            self.assertIn(PMC, result["landing_urls"][0])
            self.assertEqual(fallback.call_count, int(mode == "auto"))

    def test_repository_preferred_and_distinct_landing_can_find_primary_pdf(self):
        landing = "https://university.example/article?id=432&token=secret"
        dead = "https://university.example/old"
        self.start([
            {"host_type": "publisher", "url": "https://publisher.example"},
            {"host_type": "repository", "url_for_pdf": dead, "url": dead, "url_for_landing_page": landing},
        ])
        self.expected.extend([
            (dead, error(403, dead)),
            (landing, Response(b"""<a href="/related.pdf">another paper</a>
              <a href="/appendix.pdf">Download PDF</a>
              <meta content="/primary" NAME="citation_pdf_url">""", "text/html")),
            ("https://university.example/primary", Response(PDF, "application/octet-stream")),
        ])
        result = self.run_recovery()
        self.assertEqual(result["status"], "downloaded")
        self.assertEqual(Path(result["path"]).read_bytes(), PDF)
        self.assertEqual(result["attempts"][1]["outcome"], "http_403")
        self.assertEqual(result["landing_urls"][0], "https://university.example/article?id=432")
        self.assertNotIn("secret", json.dumps(result))

    def test_static_pdfft_anchor_and_supplements_filtered(self):
        parser = oa.ArticleLinks()
        parser.feed("""<a href="/article/supplement.pdf">Download PDF</a>
                    <a href="/references.pdf">PDF</a><a href="/foreign.pdf">Another paper</a>
                    <a href="/article/pdfft"><span>Download PDF</span></a>""")
        self.assertEqual(parser.controls, ["/article/pdfft"])

    def test_temporary_dns_retries_and_protects_existing_pdf(self):
        url = "https://repository.example/paper.pdf"
        self.start([{"host_type": "repository", "url_for_pdf": url}])
        self.expected.extend([
            (url, urllib.error.URLError(socket.gaierror(socket.EAI_AGAIN, "dns"))),
            (url, Response(PDF, "application/pdf", Content_Length=len(PDF))),
        ])
        (self.outdir / "example.pdf").write_bytes(b"already present")
        result = self.run_recovery()
        self.assertEqual([a["outcome"] for a in result["attempts"]][1:], ["dns_temporary", "downloaded"])
        self.assertEqual(Path(result["path"]).name, "example_2.pdf")
        self.assertEqual((self.outdir / "example.pdf").read_bytes(), b"already present")

    def test_tls_is_not_retried_and_landing_not_counted_as_pdf(self):
        pdf = "https://publisher.example/document"
        page = "https://university.example/article"
        self.start([{"url_for_pdf": pdf, "url_for_landing_page": page}])
        self.expected.extend([
            (pdf, urllib.error.URLError(ssl.SSLCertVerificationError("certificate"))),
            (page, Response(b"<html>Open article</html>", "text/html")),
        ])
        self.absent_converter()
        r = self.run_recovery()
        self.assertEqual(r["status"], "landing_page_only")
        self.assertIsNone(r["path"])
        self.assertEqual(r["attempts"][1]["outcome"], "tls_certificate_verification_failed")
        self.assertEqual(list(self.outdir.iterdir()), [])

    def test_pmc_versions_match_doi_and_verify_pdf_metadata(self):
        self.start([{"url": f"https://pmc.ncbi.nlm.nih.gov/articles/{PMC}/"}])
        prefix = f"{oa.PMC_BUCKET}/metadata/{PMC}"
        pdf = f"{oa.PMC_BUCKET}/{PMC}.2/{PMC}.2.pdf"
        self.expected.extend([
            (oa.PMC_BUCKET + "/?list-type", bucket_list(2, 3, 4)),
            (prefix + ".4.json", bucket_meta(4, doi="10.1234/other")),
            (prefix + ".3.json", bucket_meta(3, pdf=False)),
            (prefix + ".2.json", bucket_meta(2)),
            (pdf, Response(PDF, "application/pdf")),
        ])
        result = self.run_recovery()
        outcomes = [attempt["outcome"] for attempt in result["attempts"]]
        self.assertIn("pmc_doi_mismatch", outcomes)
        self.assertIn("pmc_pdf_not_listed", outcomes)
        self.assertEqual(result["download_method"], "pmc_cloud")
        self.assertEqual(result["resolved_url"], pdf)

    def test_pmc_id_lookup_when_unpaywall_has_no_copies(self):
        self.start([], is_oa=False)
        self.expected.extend([
            (oa.PMC_CONVERTER, Response({"records": [{"doi": DOI, "pmcid": PMC}]})),
            (oa.PMC_BUCKET + "/?list-type", bucket_list(1)),
            (oa.PMC_BUCKET + "/metadata", bucket_meta(1, pdf=False)),
        ])
        result = self.run_recovery()
        self.assertEqual(result["status"], "landing_page_only")
        self.assertTrue(result["is_oa"])
        self.assertTrue(result["landing_urls"][0].endswith(f"/{PMC}/"))
        self.assertEqual(result["attempts"][-1]["outcome"], "pmc_pdf_not_listed")

    def test_no_oa_distinct_from_failed_metadata(self):
        self.start([], is_oa=False)
        self.absent_converter()
        self.assertEqual(self.run_recovery()["status"], "no_oa")
        self.start([], is_oa=False)
        self.expected.append((oa.PMC_CONVERTER, error(503, oa.PMC_CONVERTER)))
        self.assertEqual(self.run_recovery()["status"], "failed")
        self.start([], is_oa=False)
        self.expected.append((oa.PMC_CONVERTER, Response({"status": "error"})))
        self.assertEqual(self.run_recovery()["status"], "failed")

    def test_europe_pmc_browser_link_retained_for_reader_and_routed_to_cloud(self):
        url = f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={PMC}"
        urls = []
        candidates, pmcid = oa.location_candidates({"oa_locations": [{"url_for_pdf": url}]}, urls)
        self.assertEqual(candidates, [])
        self.assertEqual(pmcid, PMC)
        self.assertIn(f"https://europepmc.org/articles/{PMC}", urls)

    def test_partial_response_and_missing_eof_leave_no_files(self):
        for response, expected in [
            (Response(PDF, status=206, Content_Range="bytes 0-9/201"), "partial_pdf_response"),
            (Response(b"%PDF-1.6\ntruncated"), "pdf_missing_end_marker"),
        ]:
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(oa.RecoveryError, expected):
                    oa.save_pdf(response, response.read(8), self.outdir, "paper")
                self.assertEqual(list(self.outdir.iterdir()), [])
        response = Response(PDF, status=206, Content_Range=f"bytes 0-{len(PDF)-1}/{len(PDF)}")
        self.assertEqual(oa.save_pdf(response, response.read(8), self.outdir, "paper").read_bytes(), PDF)

    def test_truncated_known_length_http_read(self):
        response = Response(PDF, Content_Length=1000)
        with self.assertRaises(http.client.IncompleteRead):
            oa.save_pdf(response, response.read(8), self.outdir, "paper")
        self.assertEqual(list(self.outdir.iterdir()), [])

    def test_portable_publish_on_windows_volume_without_hardlinks(self):
        existing = self.outdir / "example.pdf"
        existing.write_bytes(b"existing")
        unsupported = OSError(22, "operation not supported")
        unsupported.winerror = 50
        response = Response(PDF, "application/pdf")
        with patch("download_pmc_copy.os.link", side_effect=unsupported):
            saved = oa.save_pdf(response, response.read(8), self.outdir, "example")
        self.assertEqual(saved.read_bytes(), PDF)
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual(len(list(self.outdir.iterdir())), 2)

    def test_ambiguous_windows_dns_and_timeout_have_retry_bound(self):
        url = "https://repository.example/p"
        self.start([{"url_for_pdf": url}])
        self.expected.extend([
            (url, socket.gaierror(11001, "unavailable")),
            (url, TimeoutError()),
        ])
        self.absent_converter()
        result = self.run_recovery()
        self.assertEqual([i["outcome"] for i in result["attempts"]][1:3], ["dns_error", "timeout"])

    def test_bundle_augments_secure_default_context(self):
        secure = Mock()
        with patch("download_pmc_copy.ssl.create_default_context", return_value=secure) as factory:
            self.assertIs(oa.make_context(Path("public.pem")), secure)
        factory.assert_called_once_with()
        secure.load_verify_locations.assert_called_once_with(cafile="public.pem")


if __name__ == "__main__":
    unittest.main()
