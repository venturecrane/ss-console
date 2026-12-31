"""Whether a PDF about to be saved is the hidden copy or the paper it was made from. Asked of the very bytes to be saved,
each time: a fix may have made the file again after its places were hidden."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from .asked import pdf
from .hidden import FOLDER, record_of
from .hide import unproven

WIDE = 204  # a page looked at to be known again: three points to the dot
SAME = 0.95  # two pages this alike are one, a line changed or not; one form filled in for two people is less so


def _newest(home: Path) -> list[dict[str, Any]]:
    """The last record of each paper something was hidden in."""
    out = dict[str, dict[str, Any]]()
    for at in sorted((home / FOLDER).glob("*.json"), key=lambda p: p.stat().st_mtime_ns):
        record = json.loads(at.read_text())
        out[record["source_path"]] = record
    return list(out.values())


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


def _holds(data: bytes, record: dict[str, Any]) -> bool:
    """Whether a page of the PDF is one that ``record`` says something was hidden on, without it hidden."""
    pages = {int(n) - 1: p for n, p in record["pages"].items() if p["places"]}
    with pymupdf.open(record["file"]) as hid, pdf(data) as doc:
        known = [(_seen(hid[n]), p) for n, p in pages.items()]
        return any(_alike(one, seen, p) for page in doc for seen in [_seen(page)] for one, p in known)


def unhidden(home: Path, path: Path, data: bytes, sha: str, over: str) -> str:
    """Why this PDF may not be saved; "" where nothing was hidden in the paper it is, or it is the hidden copy, whole."""
    newest, mine = _newest(home), record_of(home, data)
    if mine:
        last = next(r for r in newest if r["source_path"] == mine["source_path"])
        if last["file_sha256"] != sha:
            return f"places were hidden in this paper again since: hand back {last['file']}."
        if over and any(p["places"] for p in mine["pages"].values()):
            return (
                "places are hidden in it, and it would be saved over the client's own whole paper: hand it back as a new \
document under a name of its own, with no file_id."
            )
        no = unproven(data, mine)
        return f"what was hidden in it no longer is ({'; '.join(no)}): run `redact` again." if no else ""
    at = path.resolve()
    for r in newest:
        if not any(p["places"] for p in r["pages"].values()):
            continue
        named = Path(r["source_path"]).name == at.name or at == Path(r["file"]).resolve()
        if named or r["source_sha256"] == sha or _holds(data, r):
            return (
                f"places were hidden in this paper, and in this file they are not. Hand back {r['file']}, and not this one "
                "beside it. If the paper had to change, change the one `redact` was run on, run it again, and hand back the "
                "file it names. If nothing in this one is to be hidden (it is another paper, much like that one), run "
                "`redact` on it with one of its pages and [], and hand back the file that names."
            )
    return ""
