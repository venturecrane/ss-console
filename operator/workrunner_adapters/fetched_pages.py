"""The text layer of a fetched file's pages, laid out as saved pages (2026-12-22).

A row the lead works from fetched files alone (``row_tools fetch``: ``case-files/files/<file id> <name>``) has no
prepared matter and, unless the lead ran ``row_tools read``, no saved page: every quote it cites is
``quote_unchecked`` and the checking agent has no page to read against. :func:`lay` is the one code that lays a fetched
PDF page's own text layer out as that page's reading (``pages/<file id>/<n>.txt``, its header naming the file), as
``row_tools read`` does when no prepare ran; :func:`lay_cited` lays out every page the result's claims and bills cite,
before the check reads them (result_check.py), marked as laid by the check: the checking agent reads them, and the
cite check counts a quote found on one as checked but never refuses a quote it does not find there (it stays
``quote_unchecked``, a note). Nothing is laid on a prepared row.
A page with no text layer (a scan, an image file) is never laid out: its reading stays the paid read's or the lead's
own (``row_tools save``), and the checker draws its picture (verify_pictures.py).

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import glob
import hashlib
import json
from pathlib import Path
from typing import Any

#: Where ``row_tools fetch`` lays the case's files out: ``<file id> <name>``.
FILES = Path("case-files") / "files"
#: Where a page's reading is saved (result_cites ``Saved``).
PAGES = "pages"
#: The sidecar naming the pages :func:`lay_cited` laid, beside them: ``{page: sha256 of its saved text}``.
LAID = "laid.json"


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


def lay(home: Path, fid: str, path: Path, pages: list[int]) -> tuple[list[Path], list[int]]:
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
        saved_page(home, fid, n).parent.mkdir(parents=True, exist_ok=True)
        write_whole(saved_page(home, fid, n), f"=== {name} | page {n} ===\n{text}\n")
        laid.append(saved_page(home, fid, n))
    return laid, [n for n in pages if not texts.get(n)]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _marks(home: Path, fid: str) -> dict[str, str]:
    try:
        got = json.loads((home / PAGES / fid / LAID).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def laid(home: Path) -> set[tuple[str, int]]:
    """Every (file id, page) whose saved text is still the one :func:`lay_cited` laid: its sidecar (``pages/<file
    id>/laid.json``, each page's digest) names it and the page holds those very words. A page a read or the lead
    saved over it is no longer one, whatever the sidecar says."""
    out: set[tuple[str, int]] = set()
    root = home / PAGES
    for folder in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        for n, digest in _marks(home, folder.name).items():
            try:
                text = saved_page(home, folder.name, int(n)).read_text(encoding="utf-8")
            except (OSError, ValueError):
                continue
            if _digest(text) == digest:
                out.add((folder.name, int(n)))
    return out


def lay_cited(home: Path, result: dict[str, Any], prepared: Any = None) -> int:
    """How many pages the result's claims and bills cite were laid out from their fetched files, each marked as laid
    by the check (:func:`laid`): only on a row prepare never laid out (a prepared row's pages are prepare's own, and
    a page prepare left blank goes to the checker as its picture), only a page no route saved, of a file the cite
    names by its file id or name. Such a page is the checking agent's to read, never grounds for a code refusal
    (result_cites ``Saved.laid``): a text layer over a scan, a word broken at a line, a quote across two pages."""
    from workrunner_adapters.result_check import CITED
    from workrunner_adapters.seat_home import write_whole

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
        made = lay(home, fid, path, todo)[0] if todo else []
        if made:
            marks = _marks(home, fid) | {p.stem: _digest(p.read_text(encoding="utf-8")) for p in made}
            write_whole(home / PAGES / fid / LAID, json.dumps(marks, sort_keys=True))
        count += len(made)
    return count


__all__ = ["FILES", "LAID", "PAGES", "found", "laid", "lay", "lay_cited", "saved_page"]
