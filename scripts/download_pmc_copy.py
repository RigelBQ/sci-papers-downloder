"""Download verified PMC article copies and resolve open copies for DOI retries."""

from collections import deque
import errno
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import download_open_access as original


PMC_BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
PMC_CONVERTER = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
MAX_CANDIDATES = 32
MAX_HTML = 1024 * 1024
MAX_METADATA = 4 * 1024 * 1024


def make_context(ca_bundle=None):
    """Augment the operating system / SSL_CERT_FILE roots, keeping verification on."""
    context = ssl.create_default_context()
    if ca_bundle:
        context.load_verify_locations(cafile=str(ca_bundle))
    return context


def web_url(value):
    if not isinstance(value, str):
        return None
    try:
        parts = urllib.parse.urlsplit(value.strip())
        if (parts.scheme.lower() in {"https", "http"} and parts.hostname
                and parts.username is None and parts.password is None):
            return parts._replace(fragment="").geturl()
    except ValueError:
        pass
    return None


def report_url(value):
    # Query parameters may contain the Unpaywall email or signed download tokens.
    parts = urllib.parse.urlsplit(value)
    safe = []
    for key, val in urllib.parse.parse_qsl(parts.query):
        if key.lower() in {"id", "pmid", "pmcid", "articleid"} and re.fullmatch(r"(?:PMC)?[0-9]+", val, re.I):
            safe.append((key, val))
        elif key.lower() == "doi" and re.fullmatch(r"10\.\d{4,9}/[\w.();:/-]+", val, re.I):
            safe.append((key, val))
        elif key.lower() == "pii" and re.fullmatch(r"[A-Z0-9]{12,20}", val, re.I):
            safe.append((key, val))
    return parts._replace(query=urllib.parse.urlencode(safe), fragment="").geturl()


def pmc_page(url):
    parts = urllib.parse.urlsplit(url)
    if parts.hostname == "pmc.ncbi.nlm.nih.gov":
        return not parts.path.startswith("/tools/idconv/api/")
    if parts.hostname in {"europepmc.org", "www.europepmc.org"}:
        # Browser pages/renderers aren't Europe PMC's bulk delivery services.
        return True
    return (parts.hostname in {"ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov"}
            and parts.path.lower().startswith("/pmc/"))


class RecoveryError(Exception):
    """Stable public error code without upstream headers or credentials."""


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not web_url(newurl) or pmc_page(newurl):
            fp.close()
            raise RecoveryError("unsupported_redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def failure_code(exc):
    if isinstance(exc, urllib.error.HTTPError):
        exc.close()
        return f"http_{exc.code}", False
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "tls_certificate_verification_failed", False
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout", True
    if isinstance(exc, socket.gaierror):
        if exc.errno in {socket.EAI_AGAIN, 11002}:
            return "dns_temporary", True
        # Windows sometimes returns HOST_NOT_FOUND during a short DNS outage.
        return "dns_error", exc.errno == 11001
    if isinstance(exc, http.client.IncompleteRead):
        return "incomplete_response", True
    if isinstance(exc, RecoveryError):
        return str(exc), False
    if isinstance(exc, ssl.SSLError):
        return "tls_error", False
    return "request_error", False


class RecoveryHTTP:
    def __init__(self, context, timeout, retries, attempts):
        self.opener = urllib.request.build_opener(
            PublicRedirect(), urllib.request.HTTPSHandler(context=context)
        )
        self.timeout = timeout
        self.retries = min(2, max(0, retries))
        self.attempts = attempts

    def fetch(self, url, source, accept, consume):
        """consume returns (value, outcome); only transient transport errors retry."""
        for number in range(1, self.retries + 2):
            event = {"source": source, "url": report_url(url), "try": number}
            try:
                request = urllib.request.Request(
                    url, headers={"User-Agent": original.USER_AGENT, "Accept": accept}
                )
                with self.opener.open(request, timeout=self.timeout) as response:
                    event["resolved_url"] = report_url(response.geturl())
                    value, event["outcome"] = consume(response)
                    self.attempts.append(event)
                    return value
            except (OSError, ValueError, http.client.HTTPException, RecoveryError) as exc:
                if isinstance(exc, urllib.error.HTTPError) and web_url(exc.geturl()):
                    event["resolved_url"] = report_url(exc.geturl())
                event["outcome"], transient = failure_code(exc)
                self.attempts.append(event)
                if not transient or number > self.retries:
                    return None
                time.sleep(0.5 * number)

    def metadata(self, url, source, xml=False):
        def parse(response):
            data = response.read(MAX_METADATA + 1)
            if len(data) > MAX_METADATA:
                raise RecoveryError("metadata_too_large")
            try:
                record = ET.fromstring(data) if xml else json.loads(data)
                if not xml and not isinstance(record, dict):
                    raise ValueError()
            except (ValueError, ET.ParseError):
                raise RecoveryError("invalid_metadata") from None
            return record, "metadata_received"

        return self.fetch(url, source, "application/xml" if xml else "application/json", parse)

    def describe_metadata(self, outcome):
        self.attempts[-1]["outcome"] = outcome


def location_candidates(record, landing_urls):
    locations = [place for place in [record.get("best_oa_location"),
                 *(record.get("oa_locations") or [])] if isinstance(place, dict)]
    locations.sort(key=lambda place: place.get("host_type") != "repository")
    candidates = []
    pmcid = None
    seen = set()
    for place in locations:
        source = "repository" if place.get("host_type") == "repository" else "publisher"
        pdf = web_url(place.get("url_for_pdf"))
        landing = web_url(place.get("url_for_landing_page")) or (
            web_url(place.get("url")) if place.get("url") != pdf else None
        )
        if landing and report_url(landing) not in landing_urls:
            landing_urls.append(report_url(landing))
        for url in (pdf, web_url(place.get("url")), landing):
            if not url or url in seen:
                continue
            seen.add(url)
            parts = urllib.parse.urlsplit(url)
            if pmc_page(url):
                match = re.search(r"\bPMC[0-9]+\b", parts.path + "?" + parts.query, re.I)
                if match:
                    pmcid = match.group().upper()
                    if parts.hostname in {"europepmc.org", "www.europepmc.org"}:
                        manual = f"https://europepmc.org/articles/{pmcid}"
                        if manual not in landing_urls:
                            landing_urls.append(manual)
                continue
            candidates.append((url, source, url == landing))
    return candidates, pmcid


def lookup_pmcid(doi, email, http):
    params = urllib.parse.urlencode({
        "ids": doi, "idtype": "doi", "format": "json",
        "tool": "sci-papers-downloder", "email": email,
    })
    data = http.metadata(PMC_CONVERTER + "?" + params, "pmc_id_converter")
    if data is None:
        return None
    records = data.get("records")
    if data.get("status") == "error" or not isinstance(records, list):
        http.describe_metadata("pmc_lookup_incomplete")
        return None
    not_found = not records and data.get("status") == "ok"
    for record in records:
        if not isinstance(record, dict):
            continue
        matched = str(record.get("doi") or record.get("requested-id") or "")
        if matched.casefold() != doi.casefold():
            continue
        pmcid = str(record.get("pmcid") or "")
        if re.fullmatch(r"PMC[0-9]+", pmcid):
            http.describe_metadata("pmc_id_matched")
            return pmcid
        if "not found" in str(record.get("errmsg") or "").lower():
            not_found = True
    http.describe_metadata("pmc_no_mapping" if not_found else "pmc_lookup_incomplete")
    return None


def pmc_pdf_urls(doi, pmcid, http):
    """Yield verified primary PDF URLs from PMC's current versioned S3 layout."""
    if not re.fullmatch(r"PMC[0-9]+", pmcid):
        return
    # Some articles have only a .2 (or higher) deposited version. List by exact prefix.
    params = urllib.parse.urlencode({
        "list-type": "2", "prefix": f"metadata/{pmcid}.", "max-keys": 100
    })
    listing = http.metadata(PMC_BUCKET + "/?" + params, "pmc_cloud_index", xml=True)
    if listing is None:
        return
    versions = []
    for entry in listing.iter():
        if entry.tag.rsplit("}", 1)[-1] != "Key":
            continue
        match = re.fullmatch(rf"metadata/({pmcid}\.([0-9]+))\.json", entry.text or "")
        if match:
            versions.append((int(match.group(2)), match.group(1)))
    if not versions:
        http.describe_metadata("pmc_no_cloud_record")
    for _, version in sorted(versions, reverse=True)[:10]:
        url = f"{PMC_BUCKET}/metadata/{version}.json"
        meta = http.metadata(url, "pmc_cloud_metadata")
        if meta is None:
            continue
        if str(meta.get("doi") or "").casefold() != doi.casefold():
            http.describe_metadata("pmc_doi_mismatch")
            continue
        # Only the metadata's article PDF qualifies. Never follow media/supplements.
        if not meta.get("pdf_url"):
            http.describe_metadata("pmc_pdf_not_listed")
            continue
        try:
            pdf = urllib.parse.urlsplit(str(meta["pdf_url"]))
        except ValueError:
            http.describe_metadata("pmc_invalid_pdf_url")
            continue
        if pdf.scheme == "s3":
            bucket_ok = pdf.netloc == "pmc-oa-opendata"
        else:
            bucket_ok = (pdf.scheme == "https" and pdf.hostname in {
                "pmc-oa-opendata.s3.amazonaws.com", "pmc-oa-opendata.s3.us-east-1.amazonaws.com"
            })
        if bucket_ok and pdf.path == f"/{version}/{version}.pdf":
            http.describe_metadata("pmc_pdf_listed")
            yield PMC_BUCKET + pdf.path
        else:
            http.describe_metadata("pmc_invalid_pdf_url")


class ArticleLinks(HTMLParser):
    """Follow article-level metadata or explicit primary PDF controls, one HTML hop."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.preferred = []
        self.controls = []
        self.anchor = None
        self.label = []

    def handle_starttag(self, tag, attrs):
        attrs = {k: v or "" for k, v in attrs}
        if tag == "meta" and attrs.get("name", "").lower() == "citation_pdf_url":
            self.preferred.append(attrs.get("content"))
        elif tag == "link" and attrs.get("type", "").lower() == "application/pdf" and (
            "alternate" in attrs.get("rel", "").lower().split()
        ):
            self.preferred.append(attrs.get("href"))
        elif tag == "a" and attrs.get("href"):
            self.anchor = attrs["href"]
            self.label = [attrs.get("aria-label", ""), attrs.get("title", "")]

    def handle_data(self, data):
        if self.anchor:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            label = " ".join(" ".join(self.label).lower().split())
            try:
                path = urllib.parse.urlsplit(self.anchor).path.lower()
            except ValueError:
                self.anchor = None
                return
            if (re.search(r"\b(?:download|view|read|full[- ]text)\s+(?:the\s+)?(?:article\s+)?pdf\b", label)
                    or label == "pdf" or (path.endswith("/pdfft") and "pdf" in label)):
                if not re.search(r"supp(?:l|ort)|appendix|references?|figure|correction", label + " " + path):
                    self.controls.append(self.anchor)
            self.anchor = None
            self.label = []


def save_pdf(response, first, outdir, filename):
    temp = None
    try:
        full_length = None
        if response.status == 206:
            match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", response.headers.get("Content-Range", ""), re.I)
            if not match or int(match.group(1)) + 1 != int(match.group(2)):
                raise RecoveryError("partial_pdf_response")
            full_length = int(match.group(2))
        with tempfile.NamedTemporaryFile(dir=outdir, suffix=".part", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(first)
            tail = first
            while True:
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                stream.write(chunk)
                tail = (tail + chunk)[-4096:]
            length = response.headers.get("Content-Length", "")
            if (length.isdigit() and stream.tell() != int(length)
                    or full_length is not None and stream.tell() != full_length):
                raise http.client.IncompleteRead(b"")
            if not re.search(rb"%%EOF[\x00\t\n\f\r ]{0,1024}\Z", tail):
                raise RecoveryError("pdf_missing_end_marker")
        base = outdir / (filename + ".pdf")
        while True:
            target = original.unique_path(base)
            try:
                # Publish a completed file atomically and never overwrite another run.
                os.link(temp, target)
                return target
            except FileExistsError:
                continue
            except OSError as exc:
                unsupported = {errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EOPNOTSUPP}
                if exc.errno not in unsupported and getattr(exc, "winerror", None) not in {1, 50}:
                    raise
                # FAT/network drives may not support hard links. Reserve the name first.
            try:
                with target.open("xb"):
                    pass
            except FileExistsError:
                continue
            try:
                os.replace(temp, target)
                temp = None
                return target
            except OSError:
                target.unlink()
                raise
    finally:
        if temp is not None:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass


def download_pmc_copy(doi, email, outdir, filename, http, result, pmcid=None):
    """Check the official DOI record and save a verified PMC article PDF."""
    mapped = pmcid is None
    if mapped:
        pmcid = lookup_pmcid(doi, email, http)
    if not pmcid:
        return False
    page = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
    before = len(http.attempts)
    for url in pmc_pdf_urls(doi, pmcid, http):
        def consume(response):
            first = response.read(8)
            if not first.startswith(b"%PDF-"):
                raise RecoveryError("not_a_pdf")
            return save_pdf(response, first, Path(outdir), filename), "downloaded"
        path = http.fetch(url, "pmc_cloud", "application/pdf", consume)
        if path:
            result.update(status="downloaded", path=str(path), resolved_url=url,
                          download_method="pmc_cloud", is_oa=True, error=None)
            return True
    verified = any(a["outcome"] in {"pmc_pdf_listed", "pmc_pdf_not_listed"}
                   for a in http.attempts[before:])
    if mapped or verified:
        if page not in result["landing_urls"]:
            result["landing_urls"].append(page)
        result.update(status="landing_page_only", error="pmc_pdf_unavailable")
        if verified:
            result["is_oa"] = True
    return False


def recover_doi(doi, email, outdir, context, timeout=15, retries=1):
    """Resolve and fetch one public PDF. No search quota or Sci-Hub is involved."""
    result = {
        "doi": doi, "status": "failed", "title": None, "is_oa": None, "path": None,
        "resolved_url": None, "landing_urls": [], "attempts": [], "download_method": None,
        "error": None,
    }
    http = RecoveryHTTP(context, timeout, retries, result["attempts"])
    lookup = (f"{original.UNPAYWALL_URL}/{original.quote_doi(doi)}?"
              + urllib.parse.urlencode({"email": email}))
    record = http.metadata(lookup, "unpaywall") or {}
    result["title"] = record.get("title")
    result["is_oa"] = record.get("is_oa")
    candidates, pmcid = location_candidates(record, result["landing_urls"])
    fallback_name = original.safe_filename(doi.replace("/", "_"), "paper")
    filename = original.safe_filename(result["title"], fallback_name)
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", filename):
        filename = "_" + filename
    seen = set()
    found_landing = False

    def download(options):
        nonlocal found_landing
        queue = deque(options)
        while queue:
            url, source, is_landing = queue.popleft()
            # Reserve the final slots for a repository copy discovered after Unpaywall.
            if len(seen) >= (MAX_CANDIDATES if source == "pmc_cloud" else MAX_CANDIDATES - 4):
                break
            if url in seen or pmc_page(url):
                continue
            seen.add(url)

            def consume(response):
                final_url = response.geturl()
                seen.add(final_url)
                first = response.read(8)
                if first.startswith(b"%PDF-"):
                    path = save_pdf(response, first, Path(outdir), filename)
                    return (path, final_url, []), "downloaded"
                mime = response.headers.get_content_type()
                if "html" not in mime:
                    raise RecoveryError("not_a_pdf")
                parser = ArticleLinks()
                parser.feed((first + response.read(MAX_HTML)).decode("utf-8", "replace"))
                parser.close()
                links = []
                for target in parser.preferred + parser.controls:
                    if target:
                        absolute = web_url(urllib.parse.urljoin(final_url, target))
                        if absolute and absolute not in links:
                            links.append(absolute)
                    if len(links) >= 4:
                        break
                return (None, final_url, links), "html_with_pdf_link" if links else "html_without_pdf_link"

            payload = http.fetch(url, source, "application/pdf, text/html;q=0.9", consume)
            if payload is None:
                continue
            path, final_url, links = payload
            if path:
                result.update(status="downloaded", path=str(path), resolved_url=report_url(final_url),
                              download_method=source, is_oa=True)
                return True
            if is_landing or report_url(final_url) in result["landing_urls"]:
                found_landing = True
                clean = report_url(final_url)
                if clean not in result["landing_urls"]:
                    result["landing_urls"].append(clean)
            if source != "article_pdf_link":
                for link in reversed(links):
                    queue.appendleft((link, "article_pdf_link", False))
        return False

    if download(candidates):
        return result
    if download_pmc_copy(doi, email, outdir, filename, http, result, pmcid):
        return result
    if result["status"] == "landing_page_only":
        return result
    if found_landing:
        result.update(status="landing_page_only", error="oa_landing_page_pdf_unavailable")
    elif (record.get("is_oa") is False and not result["landing_urls"]
          and http.attempts[-1]["outcome"] == "pmc_no_mapping"):
        result.update(status="no_oa", error="no_open_copy_found")
    else:
        result["error"] = "pdf_unavailable_see_attempts"
    return result
