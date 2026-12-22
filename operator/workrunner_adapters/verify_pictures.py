"""The pages the independent read shows as pictures (result_verify.py): a placed page whose only text is the lead's
own reading, or that has no text at all, is read by the two readers from its picture, never from that reading.

WHY (2026-12-22, counted at $0 on a filed letter): of 38 distinct pages its statements were placed on, 10 were scans
whose only text was the lead's own saved reading (``row_tools save``, its header ``| read by the lead``) and one had
no text. The readers were handed the writer's own transcription, which is no independent read, or skipped the page.

WHICH PAGES. A placed (file, page) is a picture page when
- ``lead_only``: the file's folder under ``pages/`` holds that page with the lead's header (:data:`LEAD_MARK`, the
  one constant ``row_tools save`` writes) and the text the readers would get is that saved file's whole text (a
  prepared or a read page's text took precedence: then it is no picture);
- ``blank``: the readers would get no text for it.
Its picture is rendered from the fetched source file (``case-files/files/<file id> <name>``): every hit of the
file's names must hold one set of bytes, and those of prepare's index where it names one. A folder of a PDF the
lead will file (``filed-``) is never a picture. A page whose text layer is a header over a scan (``thin_layer``) is
counted by the dry run only (:func:`thin_layer`), not shown yet.

WHEN NO PICTURE CAN BE HAD (no source file, bytes that disagree or cannot be read, a file that is no PDF or image, the
PDF library missing, a PDF that needs a password, a page past the end) the page is read as before; a render that
fails when the reader is called (one over the API's limit) is answered ``silent`` and never cached. The note
``picture_not_shown`` carries how many pages the readers could not be shown (:func:`notes`); never a finding, never a
hold. Nothing is rendered while the plan is made: a page is only checked to open (:class:`Renderer`).

THE TOKEN. A picture page's text in the read (:func:`shown`) is a token naming the method, the file's bytes, the page
and the kind: it is the page string the cache keys on, so a second check reads nothing again.
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: The mark ``row_tools save`` puts in the header of a page the lead read itself.
LEAD_MARK = "read by the lead"
LEAD_HEAD = re.compile(rf"\A=== (?P<name>.*) \| page (?P<page>\d+) \| {re.escape(LEAD_MARK)} ===[ \t]*$", re.M)
#: The start of a picture page's token: no page text begins so.
MARK = "<<picture>>"
#: How the picture is made; part of the token, so a change reads every picture again.
METHOD = "render-v1"
#: What one picture costs a reader in input tokens, at most (a page image at the render's caps).
PICTURE_TOKENS = 4800
FILED = "filed-"
NOT_SHOWN = "picture_not_shown"
SAY = (
    "The readers read the picture of this page, not your saved reading. Open the page again; correct the sentence "
    "to what it prints, cite the page that states it, or take it out."
)
_IMAGES = ((b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpeg"), (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"),
           (b"GIF8", "gif"), (b"BM", "bmp"))  # fmt: skip


@dataclass(frozen=True)
class Picture:
    path: Path
    page: int
    sha: str
    kind: str  # "lead_only" or "blank"
    at: frozenset[tuple[str, int]] = frozenset()  # the (source, page) places this picture stands for


def is_token(page: str) -> bool:
    return page.startswith(MARK)


def _version() -> str:
    from workrunner_adapters.verify_reader import PICTURE_BRIEF_VERSION

    return PICTURE_BRIEF_VERSION


def token(sha: str, page: int, kind: str) -> str:
    return f"{MARK} {_version()} {METHOD} {sha} {page} {kind}"


def filetype(path: Path) -> str | None:
    """ "pdf", an image kind, or None for a file no picture is made of (Word, anything else, unreadable)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(1024)
    except OSError:
        return None
    if b"%PDF-" in head:
        return "pdf"
    return next((kind for magic, kind in _IMAGES if head.startswith(magic)), None)


def _quiet(_line: str) -> None:
    return None


class Renderer:
    """The pictures of one read: each source file opened once from its path and kept open until :meth:`close`, every
    open and render under the jobs runner's one render lock (jobs.stages.page_images ``RENDER_LOCK``: rendering under
    concurrency once returned no picture for 166 cited pages), so the read's four threads may render."""

    def __init__(self) -> None:
        self.docs: dict[Path, Any] = {}

    def _doc(self, path: Path) -> Any:
        """The open document (None for one that cannot be opened), the lock held by the caller."""
        if path not in self.docs:
            try:
                import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

                pymupdf.TOOLS.mupdf_display_errors(False)
                kind = filetype(path)
                self.docs[path] = pymupdf.open(str(path), filetype=kind) if kind else None
            except Exception:  # noqa: BLE001 - no PDF library, or MuPDF raises many types: no picture of this file
                self.docs[path] = None
        return self.docs[path]

    @staticmethod
    def _lock() -> Any:
        try:
            from jobs.stages.page_images import RENDER_LOCK  # pyright: ignore[reportMissingImports] - the jobs runner
        except ImportError:
            return None
        return RENDER_LOCK

    def shows(self, path: Path, page: int) -> bool:
        """Whether the page can be drawn: the file opens, needs no password and has the page. Nothing is rendered."""
        lock = self._lock()
        if lock is None:
            return False
        with lock:
            doc = self._doc(path)
            return doc is not None and not doc.needs_pass and 1 <= page <= len(doc)

    def render(self, path: Path, page: int) -> str | None:
        """The page's picture as base64 PNG (jobs.stages.vision ``render_page``), or None: it cannot be drawn, or its
        render is over the API's limit."""
        lock = self._lock()
        if lock is None:
            return None
        from jobs.stages.vision import IMAGE_B64_LIMIT  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages.vision import render_page as draw  # pyright: ignore[reportMissingImports] - the jobs runner

        with lock:
            doc = self._doc(path)
            if doc is None or doc.needs_pass or not 1 <= page <= len(doc):
                return None
            try:
                b64 = draw(doc[page - 1], _quiet, path.name, page)
            except Exception:  # noqa: BLE001 - MuPDF raises many types: no picture, the page is answered silent
                return None
        return b64 if b64 and len(b64) <= IMAGE_B64_LIMIT else None

    def close(self) -> None:
        with self._lock() or contextlib.nullcontext():
            for doc in self.docs.values():
                if doc is not None:
                    doc.close()
            self.docs = {}


def render(picture: Picture, docs: Renderer) -> str | None:
    return docs.render(picture.path, picture.page)


def _lead_text(home: Path, key: str, page: int) -> str | None:
    """The whole saved text of a page the lead read itself, under folder ``key``; None for any other."""
    path = home / "pages" / key / f"{page}.txt"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text if LEAD_HEAD.match(text) else None


def _sha(path: Path, seen: dict[Path, str | None]) -> str | None:
    """The file's sha256, read in pieces and once per file (a 300-page scan cited on many pages); None unreadable."""
    if path not in seen:
        try:
            with open(path, "rb") as fh:
                seen[path] = hashlib.file_digest(fh, "sha256").hexdigest()
        except OSError:
            seen[path] = None
    return seen[path]


def _hits(files: Path, keys: Iterable[str]) -> list[Path]:
    """The fetched files under any of ``keys`` (``<key> <name>``): files only, never a folder so named."""
    if not files.is_dir():
        return []
    return sorted({p for k in keys for p in files.glob(f"{glob.escape(k)} *") if p.is_file()})


def find(home: Path, saved: Any, pages: dict[str, list[str]], alias: dict[str, str],
         places: Iterable[tuple[str, int]], docs: Renderer) -> tuple[dict[str, Picture], Counter[str]]:  # fmt: skip
    """(each picture by its token, the counts the dry run prints) of the placed pages (module doc). Nothing is
    rendered here: each page is checked to open, need no password and exist (``docs.shows``)."""
    files = home / "case-files" / "files"
    digests: dict[Path, str | None] = {}
    out: dict[str, Picture] = {}
    counts: Counter[str] = Counter()
    for source, n in sorted(set(places)):
        texts = pages.get(source, [])
        text = texts[n - 1] if 1 <= n <= len(texts) else ""
        keys = sorted(k for k, v in alias.items() if v == source and not k.startswith(FILED))
        if source.startswith(FILED) or not keys:
            continue
        look = keys if not text.strip() else [k for k in keys if _lead_text(home, k, n) == text]
        if not look:
            continue
        kind = "blank" if not text.strip() else "lead_only"
        counts[kind] += 1
        hits = _hits(files, look)
        shas = {_sha(p, digests) for p in hits}
        want = ((saved.prep.files.get(source) or {}) if saved.prep is not None else {}).get("sha256")
        if len(shas) != 1 or None in shas or (want and want not in shas):
            counts["no_source_file"] += 1
        elif filetype(hits[0]) is None:
            counts["non_pdf"] += 1
        elif not docs.shows(hits[0], n):  # a page that cannot be drawn is read as before
            counts["unrendered"] += 1
        else:
            sha = str(shas.pop())
            key = token(sha, n, kind)
            was = out[key].at if key in out else frozenset()
            out[key] = Picture(hits[0], n, sha, kind, was | {(source, n)})
    return out, counts


def shown(pages: dict[str, list[str]], pictures: dict[str, Picture]) -> dict[str, list[str]]:
    """A copy of ``pages`` with each picture page's text replaced by its token."""
    out = {k: list(v) for k, v in pages.items()}
    for key, picture in pictures.items():
        for source, n in picture.at:
            got = out.setdefault(source, [])
            got += [""] * (n - len(got))
            got[n - 1] = key
    return out


def notes(counts: Counter[str], later: int = 0) -> list[dict[str, Any]]:
    """One ``picture_not_shown`` note with how many picture pages the readers could not be shown (no source file,
    one that is no PDF or image, one that cannot be drawn, and ``later``: those whose render failed at call time),
    else none."""
    missed = counts["no_source_file"] + counts["non_pdf"] + counts["unrendered"] + later
    return [{"code": NOT_SHOWN, "count": missed}] if missed else []


def thin_layer(home: Path, pages: dict[str, list[str]], alias: dict[str, str], places: Iterable[tuple[str, int]],
               pictures: dict[str, Picture]) -> int:  # fmt: skip
    """How many placed pages with text are a thin text layer over a scan (page_reading ``from_image``): counted for
    the dry run, never shown as pictures yet."""
    from workrunner_adapters.chron_records import pdf_inks
    from workrunner_adapters.page_reading import from_image

    taken = {at for p in pictures.values() for at in p.at}
    files, count = home / "case-files" / "files", 0
    for source, n in sorted(set(places) - taken):
        texts = pages.get(source, [])
        text = texts[n - 1] if 1 <= n <= len(texts) else ""
        keys = [k for k, v in alias.items() if v == source and not k.startswith(FILED)]
        hits = _hits(files, keys)
        if text.strip() and hits and filetype(hits[0]) == "pdf":
            count += from_image(text, pdf_inks(hits[0], [n]).get(n))
    return count


__all__ = [
    "LEAD_HEAD",
    "LEAD_MARK",
    "MARK",
    "NOT_SHOWN",
    "PICTURE_TOKENS",
    "SAY",
    "Picture",
    "filetype",
    "find",
    "is_token",
    "notes",
    "Renderer",
    "render",
    "shown",
    "thin_layer",
    "token",
]
