# Public CA certificates

`cacert.pem` is the unmodified Mozilla public CA bundle distributed by the curl project on 2026-11-05. It contains 118 public root certificates and is distributed under the Mozilla Public License 2.0. The license text is included in [LICENSE-MPL-2.0.txt](LICENSE-MPL-2.0.txt). [Upstream bundle](https://curl.se/ca/cacert-2026-11-05.pem) · [Mozilla source data](https://github.com/mozilla-firefox/firefox/blob/release/security/nss/lib/ckfw/builtins/certdata.txt)

The SHA-256 digest of the distributed file is `427c064216761a1e72a8b30f0d954d08cb6e4435a82091fb865afd20c8497285`. [Upstream checksum](https://curl.se/ca/cacert-2026-11-05.pem.sha256)

When preparing a new skill release, check for a newer bundle, verify its SHA-256 against the checksum published for that dated revision, and update this notice. [curl CA Extract](https://curl.se/docs/caextract.html)
