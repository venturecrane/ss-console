"""A claim cited to the law itself (result_check, CHECK): ``{"text", "url", "quote"}`` in place of a file and page,
for a figure a statute fixes that no matter document prints (a benefit limit, a fee cap). Code fetches the page
itself, only from an official government law source (:data:`OFFICIAL`), keeps its text under the row's home
(``law/<sha256 of the url>.txt``, the url beside it in ``.url``) so a row fetches each page once, and the claim's
quote must be on that text as any quote on a matter page is (records_contract.order ``on_page``). A page that
cannot be fetched, or a source not on the list, is a finding, never a pass."""

from __future__ import annotations

import hashlib
import html
import re
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

#: The official sources of statute text code fetches from: legislatures' and revisors' own sites, and the federal
#: government's. A host is one of these or a subdomain of one. The only list here: where the law is published.
OFFICIAL = (
    "revisor.mn.gov",
    "leginfo.legislature.ca.gov",
    "uscode.house.gov",
    "ecfr.gov",
    "govinfo.gov",
)
#: Where a row keeps each fetched page's text.
LAW = "law"
TIMEOUT, MAX_BYTES = 20, 8_000_000
_DROP = re.compile(r"(?is)<(script|style|noscript)\b.*?</\1\s*>|<!--.*?-->")
_TAG = re.compile(r"(?s)<[^>]+>")


def official(url: str) -> bool:
    """An https url on an official law source."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    return parts.scheme == "https" and any(host == d or host.endswith("." + d) for d in OFFICIAL)


def text_of(page: str) -> str:
    """A fetched page's words: scripts, styles and tags taken out, entities read."""
    return html.unescape(_TAG.sub(" ", _DROP.sub(" ", page)))


def fetch_text(url: str) -> str:
    """The page at ``url`` as text; raises on any failure, and on a redirect off the official sources."""
    if not official(url):
        raise ValueError("not an official law source")
    req = urllib.request.Request(url, headers={"User-Agent": "result-check/1"})  # noqa: S310 - https on an OFFICIAL host, checked above
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected — the url is checked just above: https only, on a host of the module-constant OFFICIAL list, so no file:// or other scheme reaches urlopen; a redirect off the list is refused below.
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 - https on an OFFICIAL host only
        if not official(resp.geturl()):
            raise ValueError("redirected off the official sources")
        data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("page too large")
        return text_of(data.decode(resp.headers.get_content_charset() or "utf-8", errors="replace"))


class Law:
    """The law pages a row's claims cite, each fetched once and kept under ``<home>/law/``."""

    def __init__(self, home: Path, fetch: Callable[[str], str] | None = None) -> None:
        self.folder, self.fetch, self.got = home / LAW, fetch, {}

    def text(self, url: str) -> str | None:
        """The page's text, or None when it is no official source or could not be fetched."""
        if not official(url):
            return None
        if url not in self.got:
            key = hashlib.sha256(url.encode()).hexdigest()
            kept = self.folder / f"{key}.txt"
            if kept.is_file():
                self.got[url] = kept.read_text(encoding="utf-8")
            else:
                try:
                    got = (self.fetch or fetch_text)(url)
                except Exception:  # noqa: BLE001 - any failure to fetch is a finding, never a pass
                    return None
                self.folder.mkdir(parents=True, exist_ok=True)
                kept.write_text(got, encoding="utf-8")
                (self.folder / f"{key}.url").write_text(url, encoding="utf-8")
                self.got[url] = got
        return self.got[url]


__all__ = ["LAW", "OFFICIAL", "Law", "fetch_text", "official", "text_of"]
