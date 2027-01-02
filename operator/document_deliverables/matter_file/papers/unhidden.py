"""Whether a PDF about to be saved is the hidden copy or the paper it was made from. Asked of the very bytes to be saved,
each time: a fix may have made the file again after its places were hidden. A scan made smaller, turned or cut has no words
and looks otherwise: it is not known here, and the Checker sees it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from document_deliverables.matter_file.papers.asked import pdf
from document_deliverables.matter_file.papers.hidden import FOLDER, record_of
from document_deliverables.matter_file.papers.once_hidden import hashed, papers, places, salt, words

DARK = 24  # the lightest a dot of a bar may be (of 255), as a photograph's packing leaves it
WIDE = 204  # a page looked at to be known again: three points to the dot
SAME = 0.95  # two pages this alike are one, a line changed or not; one form filled in for two people is less so


def _seen(page: Any) -> np.ndarray:
    """The page as it shows, small and grey."""
    pix = page.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY, annots=True)
    dots = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w].astype(float)
    tall = max(round(WIDE * pix.h / pix.w), 1)
    rows, columns = np.arange(tall) * pix.h // tall, np.arange(WIDE) * pix.w // WIDE
    sums = np.add.reduceat(np.add.reduceat(dots, rows, axis=0), columns, axis=1)
    counts = np.outer(np.diff([*rows, pix.h]), np.diff([*columns, pix.w]))
    return np.asarray(sums / np.maximum(counts, 1))


def _alike(one: np.ndarray, other: np.ndarray, page: dict[str, Any]) -> bool:
    """Whether two pages are one and the same but for the hidden places of the first, moved by a little at most."""
    if abs(one.shape[0] - other.shape[0]) > 4:
        return False
    tall, (w, h) = min(one.shape[0], other.shape[0]), page["size"]
    left = np.ones((tall, WIDE), bool)
    for x0, y0, x1, y1 in (p["hidden"] for p in page["places"]):
        left[max(y0 * tall // h - 3, 0) : y1 * tall // h + 4, max(x0 * WIDE // w - 3, 0) : x1 * WIDE // w + 4] = False
    a = one[:tall][left]
    if a.size == 0 or a.std() < 1:
        return False  # nothing on it to be known by
    for down in (0, -1, 1):
        for along in (0, -1, 1):
            b = np.roll(other[:tall], (down, along), (0, 1))[left]
            if b.std() >= 1 and np.corrcoef(a, b)[0, 1] >= SAME:
                return True
    return False


def _says(doc: Any, pages: list[dict[str, Any]], grain: bytes) -> bool:
    """Whether the PDF has words that were hidden on one of ``pages`` on a page of its own, and half that page's other
    words on it or the next to it: lines may have moved, and a word have gone over the edge."""
    if not any(p["words"] for page in pages for p in page["places"]):
        return False
    said = [[w for w, _at, _line in words(page)] for page in doc]
    known = [{hashed(grain, w) for w in on} for on in said]
    for page in pages:
        hidden, rest = {tuple(w) for p in page["places"] for w in p["words"]}, set(page["words"])
        for n, on in enumerate(said):
            if len(rest & set().union(*known[max(n - 1, 0) : n + 2])) * 2 >= len(rest) and _in(on, hidden, grain):
                return True
    return False


def _in(on: list[str], hidden: set[tuple[int, str]], grain: bytes) -> bool:
    """Whether the words of a page, one after another however they are parted, hold any of ``hidden``."""
    long = {n for n, _h in hidden}
    for i in range(len(on)):
        run = ""
        for word in on[i:]:
            run += word
            if len(run) in long and (len(run), hashed(grain, run)) in hidden:
                return True
            if len(run) >= max(long):
                break
    return False


def opens(data: bytes) -> bool:
    try:
        pdf(data).close()
    except Exception:  # noqa: BLE001 - locked, broken, or no PDF: what is in it cannot be told
        return False
    return True


def holds(home: Path, data: bytes, record: dict[str, Any]) -> bool:
    """Whether a page of the PDF is one that ``record`` says something was hidden on, without it hidden: it looks the same,
    or it says the same and the hidden words too. Not so of a PDF that does not open: the Checker is told of that one."""
    pages = {int(n) - 1: p for n, p in record["pages"].items() if p["places"]}
    if not pages or not opens(data):
        return False
    with pymupdf.open(home / FOLDER / f"{record['file_sha256']}.pdf") as hid, pdf(data) as doc:
        if doc.is_form_pdf:
            doc.bake(annots=False, widgets=True)
        if _says(doc, list(pages.values()), salt(home)):
            return True
        known = [(_seen(hid[n]), p) for n, p in pages.items()]
        return any(_alike(one, seen, p) for page in doc for seen in [_seen(page)] for one, p in known)


def _barred(page: Any, known: dict[str, Any], grain: bytes) -> bool:
    """Whether the page is dark at each place of the ``known`` one, and says none of the words hidden there."""
    hidden = {tuple(w) for p in known["places"] for w in p["words"]}
    if hidden and _in([w for w, _at, _line in words(page)], hidden, grain):
        return False
    w, h = (page.rect.width / known["size"][0], page.rect.height / known["size"][1])
    for x0, y0, x1, y1 in (p["hidden"] for p in known["places"]):
        in_x, in_y = (x1 - x0) / 5, (y1 - y0) / 5
        mid = pymupdf.Rect((x0 + in_x) * w, (y0 + in_y) * h, (x1 - in_x) * w, (y1 - in_y) * h)
        dots = np.frombuffer(page.get_pixmap(clip=mid, dpi=100, colorspace=pymupdf.csGRAY).samples, np.uint8)
        if not dots.size or dots.mean() > 2 * DARK:
            return False
    return True


def _seems_hidden(home: Path, data: bytes, record: dict[str, Any]) -> bool:
    """Whether the PDF shows each page of ``record`` with its places dark and none of their words: the hidden copy
    written again by something else, as far as can be seen."""
    pages = {int(n) - 1: p for n, p in record["pages"].items() if p["places"]}
    if not opens(data):
        return False
    with pymupdf.open(home / FOLDER / f"{record['file_sha256']}.pdf") as hid, pdf(data) as doc:
        grain, seen = salt(home), [_seen(page) for page in doc]
        return all(
            any(_alike(_seen(hid[n]), s, p) and _barred(page, p, grain) for page, s in zip(doc, seen, strict=True))
            for n, p in pages.items()
        )


def unhidden(home: Path, path: Path, data: bytes, sha: str, over: str) -> str:
    """Why this PDF may not be saved; "" where nothing was hidden in the paper it is, or it is the hidden copy, whole."""
    from document_deliverables.matter_file.papers.hide import unproven

    known, mine = papers(home), record_of(home, data)
    if mine:
        last = next(r for r in known if r["source_path"] == mine["source_path"])
        if last["file_sha256"] != sha:
            return f"places were hidden in this paper again since: hand back {last['file']}."
        if over and places(mine):
            return (
                "places are hidden in it, and it would be saved over the client's own whole paper: hand it back as a new \
document under a name of its own, with no file_id."
            )
        no = unproven(data, mine)
        return f"what was hidden in it no longer is ({'; '.join(no)}): run `redact` again." if no else ""
    at = path.resolve()
    for r in known:
        if not places(r):
            continue
        named = Path(r["source_path"]).name == at.name or at == Path(r["file"]).resolve()
        if named or r["source_sha256"] == sha or holds(home, data, r):
            if _seems_hidden(home, data, r):
                return (
                    "this is not the file `redact` made: something else changed or saved it since its places were hidden, so "
                    f"they can no longer be confirmed. Hand back {r['file']} as `redact` made it. If that one is gone or "
                    f"changed, run `redact` again on {r['source_path']}."
                )
            return (
                f"places were hidden in this paper, and in this file they are not. Hand back {r['file']}, and not this one "
                "beside it. If the paper had to change, change the one `redact` was run on, run it again, and hand back the "
                "file it names. If nothing in this one is to be hidden (it is another paper, much like that one, or the "
                "whole one was asked for as well), copy it under a name of its own, run `redact` on that copy with one of "
                "its pages and [], and hand back the file that names."
            )
    return ""
