"""The same file twice, and the same page twice, in an exhibit (exhibit_tool.py).

WHY (a delivered set, 2026-12-16): its exhibits held 24 exact duplicate pages, 21 of them from files saved twice under
two names. The same set held 28 pairs that look alike and are not copies, a signed and an unsigned copy of one paper
among them. Three answers, in this order:

1. IDENTICAL FILES ARE ONE FILE (:func:`identical`), settled before any page of them is decided: the same bytes, or
   every page the same page and the same attached files. The exhibit then knows one file, with one set of readings.
2. A file wholly INSIDE another, every page of it the same page as one of the other's, in order, leaves
   (:func:`inside`). A file that carries attached files never does.
3. Any other page held twice STAYS and is named (:func:`repeats`): the firm's own hand-corrected sets kept repeated
   pages (exhibit_pages_rules ``duplicates``, 2026-12-02), and the same printed back on two bills is part of both. An
   extra page does no harm; a missing one changes a record. A look-alike (:func:`alike`) stays and is named too.

THE SAME PAGE is one thing (:meth:`Pages.same`): it says the same (its text layer, its comments, its form answers) and
it is drawn the same, its file drawing the same objects or the two pictures equal pixel for pixel at :data:`DPI` in
colour. A page with almost no ink, or one MuPDF could not draw without a warning (a picture it could not decode leaves
two different pages looking the same), is the same only when its file draws the same objects. Ids and page numbers only.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

DPI = 150
Page = tuple[str, int]


class Pages:
    """Each file opened once and its pages looked at once, drawn small; a page is drawn at :data:`DPI` only to settle a
    small picture that matches."""

    def __init__(self, files: dict[str, Path]) -> None:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv's
        from jobs.medchron.update import pageid  # pyright: ignore[reportMissingImports] - the jobs runner

        self.files = files
        self.docs: dict[str, Any] = {}
        self.sigs: dict[str, list[Any]] = {}
        self.said: dict[str, list[tuple[Any, ...]]] = {}
        self.attached: dict[str, tuple[Any, ...]] = {}
        self._unsure: set[Page] = set()
        self._keys: dict[Page, str] = {}
        self._prints: dict[str, list[str]] = {}
        for fid, path in files.items():
            try:
                doc = pymupdf.open(str(path))
                self.sigs[fid] = []
                for n, page in enumerate(doc, 1):
                    pymupdf.TOOLS.reset_mupdf_warnings()
                    self.sigs[fid].append(pageid.signature(page))
                    if pymupdf.TOOLS.mupdf_warnings():  # said the first time only: the open file keeps what it decoded
                        self._unsure.add((fid, n))
                self.said[fid] = [_said(p) for p in doc]
                self.attached[fid] = _attached(doc)
                self.docs[fid] = doc
            except Exception:  # noqa: BLE001 - a file that does not open has no page to compare; it is refused by name
                self.sigs[fid], self.said[fid], self.attached[fid] = [], [], ()

    def of(self, fid: str) -> list[Page]:
        return [(fid, n) for n in range(1, len(self.sigs.get(fid) or []) + 1)]

    def small(self, at: Page) -> str | None:
        sigs = self.sigs.get(at[0]) or []
        return sigs[at[1] - 1].exact if 1 <= at[1] <= len(sigs) else None

    def same(self, a: Page, b: Page) -> bool:
        small = self.small(a)
        if small is None or small != self.small(b) or self._says(a) != self._says(b):
            return False
        if not self._says(a)[1] and self._print(a) == self._print(b):
            return True  # the same objects drawn, and nothing laid over them
        return self._drawn(a) == self._drawn(b)

    def _says(self, at: Page) -> tuple[Any, ...]:
        return self.said[at[0]][at[1] - 1]

    def _print(self, at: Page) -> str:
        from jobs.matter import pdf  # pyright: ignore[reportMissingImports] - the jobs runner

        if at[0] not in self._prints:
            self._prints[at[0]] = pdf.page_prints(self.files[at[0]])
        return self._prints[at[0]][at[1] - 1]

    def _drawn(self, at: Page) -> str:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv's

        if at not in self._keys:
            pymupdf.TOOLS.reset_mupdf_warnings()
            pix = self.docs[at[0]][at[1] - 1].get_pixmap(dpi=DPI, alpha=False)
            warned = at in self._unsure or pymupdf.TOOLS.mupdf_warnings()
            sure = self.sigs[at[0]][at[1] - 1].inked and not warned
            drawn = hashlib.sha256(f"{pix.width}x{pix.height}:".encode() + pix.samples).hexdigest()
            self._keys[at] = drawn if sure else f"not sure: {self._print(at)} {self._says(at)[1]}"
        return self._keys[at]

    def close(self) -> None:
        for doc in self.docs.values():
            doc.close()


def _said(page: Any) -> tuple[Any, ...]:
    """(the page's text layer, what is laid over it: each comment's words and each form answer)."""
    over = [(a.type[0], str(a.info.get("content") or "")) for a in page.annots() or []]
    over += [(w.field_name, str(w.field_value or "")) for w in page.widgets() or []]
    return page.get_text(), tuple(over)


def _attached(doc: Any) -> tuple[Any, ...]:
    """The files a PDF carries inside it, which are no page of it, each by its name and bytes."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv's

    held = [(n, hashlib.sha256(doc.embfile_get(n)).hexdigest()) for n in doc.embfile_names()]
    held += [("", hashlib.sha256(a.get_file()).hexdigest()) for p in doc for a in p.annots() or []
             if a.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT]  # fmt: skip
    return tuple(sorted(held))


def same_bytes(files: dict[str, Path]) -> dict[str, str]:
    """Each file with the same bytes as an earlier one: that one. Nothing is opened as a document."""
    first: dict[str, str] = {}
    out: dict[str, str] = {}
    for fid, path in files.items():
        with Path(path).open("rb") as fh:
            sha = hashlib.file_digest(fh, "sha256").hexdigest()
        if first.setdefault(sha, fid) != fid:
            out[fid] = first[sha]
    return out


def identical(pages: Pages) -> dict[str, str]:
    """Each file that is an earlier one page for page, with the same attached files: that one."""
    out: dict[str, str] = {}
    kept: list[str] = []
    for fid in pages.files:
        mine = pages.of(fid)
        twin = next((k for k in kept if mine and len(pages.of(k)) == len(mine) and pages.attached[k] == pages.attached[fid]
                     and all(pages.same(a, b) for a, b in zip(mine, pages.of(k), strict=True))), None)  # fmt: skip
        if twin is None:
            kept.append(fid)
        else:
            out[fid] = twin
    return out


def inside(pages: Pages, live: set[Page]) -> dict[Page, Page]:
    """Every page of each file wholly inside one other that stays, in order: the page it is. ``live``: the pages going
    in the exhibit; a page that is only ever leaves for one that does too, so leaving a page out never loses it."""
    out: dict[Page, Page] = {}
    kept: list[str] = []
    for fid in sorted(pages.files, key=lambda f: len(pages.of(f)), reverse=True):  # the longest first
        mine = pages.of(fid)
        got = None
        if mine and not pages.attached[fid] and live & set(mine):
            got = next((x for host in kept if (x := _in_order(mine, pages.of(host), live, pages)) is not None), None)
        if got is None:
            kept.append(fid)
        else:
            out |= got
    return out


def _in_order(mine: list[Page], host: list[Page], live: set[Page], pages: Pages) -> dict[Page, Page] | None:
    out: dict[Page, Page] = {}
    at = iter(host)
    for page in mine:
        hit = next((h for h in at if (h in live or page not in live) and pages.same(page, h)), None)
        if hit is None:
            return None
        out[page] = hit
    return out


def repeats(held: Iterable[Page], pages: Pages) -> dict[Page, Page]:
    """Each page that is the same page as an earlier one of ``held``: that page."""
    first: dict[str, list[Page]] = {}
    out: dict[Page, Page] = {}
    for at in held:
        small = pages.small(at)
        if small is None:
            continue
        seen = first.setdefault(small, [])
        hit = next((x for x in seen if pages.same(x, at)), None)
        if hit is None:
            seen.append(at)
        else:
            out[at] = hit
    return out


def alike(held: list[Page], pages: Pages, words: dict[Page, str]) -> dict[Page, Page]:
    """Each page that looks like an earlier one of ``held``: the same words on another picture (``matter/page_sig``),
    or a re-scan (``medchron/update/pageid``'s measured rule)."""
    from jobs.matter.page_sig import text_sig  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.medchron.update import pageid  # pyright: ignore[reportMissingImports] - the jobs runner

    out: dict[Page, Page] = {}
    first: dict[str, Page] = {}
    for at in held:
        sig = text_sig(words.get(at, ""))
        if sig is not None and first.setdefault(sig, at) != at:
            out[at] = first[sig]
    kept, ids = set(held), list(dict.fromkeys(fid for fid, _n in held))
    for i, fid in enumerate(ids):
        for other in ids[:i]:
            for n, (m, _exact) in pageid.pair_pages(pages.sigs[fid], pages.sigs[other]).items():
                if (fid, n) in kept and (other, m) in kept:
                    out.setdefault((fid, n), (other, m))
    return out


def runs(pairs: dict[Page, Page]) -> list[tuple[str, str, str, str]]:
    """(file, its pages, the other file, its pages), consecutive pages that pair in step as one range."""
    out: list[list[Any]] = []
    for (fid, n), (other, m) in pairs.items():
        last = out[-1] if out else None
        if last and last[0] == fid and last[3] == other and n == last[2] + 1 and m == last[5] + 1:
            last[2], last[5] = n, m
        else:
            out.append([fid, n, n, other, m, m])
    return [(a, _span(b, c), d, _span(e, f)) for a, b, c, d, e, f in out]


def _span(a: int, b: int) -> str:
    return str(a) if a == b else f"{a}-{b}"


__all__ = ["DPI", "Pages", "alike", "identical", "inside", "repeats", "runs", "same_bytes"]
