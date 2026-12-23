"""The text layer of a fetched file's pages, laid out as saved pages (2026-12-22).

A row the lead works from fetched files alone (``row_tools fetch``: ``case-files/files/<file id> <name>``) has no
prepared matter and, unless the lead ran ``row_tools read``, no saved page: every quote it cites is
``quote_unchecked`` and the checking agent has no page to read against. :func:`lay` is the one code that lays a fetched
PDF page's own text layer out as that page's reading (``pages/<file id>/<n>.txt``, its header naming the file), for
``row_tools read`` when no prepare ran and for :func:`lay_cited`, which lays out every page the result's claims and
bills cite before the check reads them (result_check.py). Every page it lays is marked as a raw text layer
(:func:`laid`): the checking agent reads it, and the cite check counts a quote found on one as checked but never
refuses a quote it does not find there (it stays ``quote_unchecked``, a note). So on a row with no prepare a page's
raw text layer is never grounds for a code refusal, hit or miss: a layer over a scan, a word broken at a line and a
quote across two pages all miss there, and the checking agent judges those statements. A page the lead saved with
its own reading (``row_tools save``) or a paid read gave is its own, refusals and all. Nothing is laid on a prepared
row by the check.
A page with no text layer (a scan, an image file) is never laid out: its reading stays the paid read's or the lead's
own (``row_tools save``), and the checker draws its picture (verify_pictures.py).

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import glob
import hashlib
from pathlib import Path
from typing import Any

#: Where ``row_tools fetch`` lays the case's files out: ``<file id> <name>``.
FILES = Path("case-files") / "files"
#: Where a page's reading is saved (result_cites ``Saved``).
PAGES = "pages"
#: The mark beside a page :func:`lay` laid, ``pages/<file id>/<n>.laid``: the sha256 of the text it laid. One small
#: file per page, so two checks laying pages of one row at once never drop each other's marks.
LAID = ".laid"
#: Who laid a page, the mark's first word: the check itself (:func:`lay_cited`; on main that page did not exist, so a
#: miss on it is a note, always) or the lead's own ``row_tools read`` (a miss is a note only where the checking agent
#: reads the statement: cite_cover.py).
BY_CHECK, BY_READ = "check", "read"


def found(home: Path, key: str) -> Path | None:
    """The one fetched file a cite names, by its file id or its name; None when none or more than one is."""
    files = home / FILES
    if not key or not files.is_dir():
        return None
    by_id = [p for p in files.glob(f"{glob.escape(key)} *") if p.is_file()]
    by_name = [p for p in files.iterdir() if p.is_file() and p.name.partition(" ")[2] == key]
    hits = sorted(set(by_id or by_name))
    return hits[0] if len(hits) == 1 else None


def saved_page(home: Path, fid: str, page: int) -> Path:
    return home / PAGES / fid / f"{page}.txt"


def lay(home: Path, fid: str, path: Path, pages: list[int], by: str = BY_READ) -> tuple[list[Path], list[int]]:
    """(each page laid out, the pages still not read): each page's own text layer, read by the jobs venv's PDF
    library; none for a file that is no PDF, or when the library is missing."""
    from workrunner_adapters.chron_records import is_pdf
    from workrunner_adapters.seat_home import write_whole

    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        sheets = PdfReader(str(path)).pages if is_pdf(path) else []
        texts = {n: (sheets[n - 1].extract_text() or "").strip() for n in pages if 1 <= n <= len(sheets)}
    except Exception:  # noqa: BLE001 - ImportError, an image or an unreadable PDF: no text layer is read
        texts = {}
    name, laid = path.name.partition(" ")[2], []
    for n, text in sorted((n, t) for n, t in texts.items() if t):
        page, body = saved_page(home, fid, n), f"=== {name} | page {n} ===\n{text}\n"
        page.parent.mkdir(parents=True, exist_ok=True)
        # The mark first: a lay cut off between the two leaves a mark with no page (nothing), never an unmarked page.
        write_whole(page.with_suffix(LAID), f"{by} {_digest(body)}")
        write_whole(page, body)
        laid.append(page)
    return laid, [n for n in pages if not texts.get(n)]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def laid(home: Path) -> dict[tuple[str, int], str]:
    """Who laid each (file id, page) whose saved text is still the raw text layer :func:`lay` laid (:data:`BY_CHECK`
    or :data:`BY_READ`): its mark names that text's digest. A page a read or the lead saved over it is no longer
    one, whatever the mark says."""
    out: dict[tuple[str, int], str] = {}
    for mark in sorted((home / PAGES).glob(f"*/*{LAID}")) if (home / PAGES).is_dir() else []:
        if not mark.stem.isdigit():
            continue
        try:
            by, _, digest = mark.read_text().strip().partition(" ")
            same = _digest(mark.with_suffix(".txt").read_text(encoding="utf-8")) == digest
        except OSError:
            continue
        if same and by in (BY_CHECK, BY_READ):
            out[(mark.parent.name, int(mark.stem))] = by
    return out


def lay_cited(home: Path, result: dict[str, Any], prepared: Any = None) -> int:
    """How many pages the result's claims and bills cite were laid out from their fetched files, each marked as a raw
    text layer (:func:`laid`): only on a row prepare never laid out (a prepared row's pages are prepare's own, and
    a page prepare left blank goes to the checker as its picture), only a page no route saved, of a file the cite
    names by its file id or name. Such a page is the checking agent's to read, never grounds for a code refusal
    (result_cites ``Saved.laid``): a text layer over a scan, a word broken at a line, a quote across two pages."""
    from workrunner_adapters.result_check import CITED

    if prepared is not None:
        return 0
    want: dict[Path, set[int]] = {}
    for key, _kind, _value in CITED:
        for item in result.get(key) or []:
            if not isinstance(item, dict) or not isinstance(item.get("file"), str) or type(item.get("page")) is not int:
                continue
            if (path := found(home, item["file"])) is not None:
                want.setdefault(path, set()).add(item["page"])
    count = 0
    for path, pages in sorted(want.items()):
        fid = path.name.partition(" ")[0]
        todo = sorted(n for n in pages if n >= 1 and not saved_page(home, fid, n).is_file())
        count += len(lay(home, fid, path, todo, BY_CHECK)[0]) if todo else 0
    return count


__all__ = ["BY_CHECK", "BY_READ", "FILES", "LAID", "PAGES", "found", "laid", "lay", "lay_cited", "saved_page"]
