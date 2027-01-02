"""What was hidden in each paper of a request, which only grows: a later run of :mod:`.hide` starts from it. A place that
is no longer hidden is in it too, as one that is not. What was hidden is kept as salted hashes only."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from document_deliverables.matter_file.papers.asked import No
from document_deliverables.matter_file.papers.hidden import FOLDER, record_of
from document_deliverables.matter_file.papers.pdf import words_on

SALT = "salt"
Word = tuple[str, tuple[float, float, float, float], tuple[int, int]]  # its letters and digits, its place, its line


def papers(home: Path) -> list[dict[str, Any]]:
    """The last record of each paper ``redact`` was run on."""
    out = dict[str, dict[str, Any]]()
    for at in sorted((home / FOLDER).glob("*.json"), key=lambda p: p.stat().st_mtime_ns):
        record = json.loads(at.read_text())
        out[record["source_path"]] = record
    return list(out.values())


def places(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for page in record["pages"].values() for p in page["places"]]


def earlier(home: Path, source: Path, data: bytes) -> tuple[dict[str, Any] | None, bool]:
    """The last record of the paper ``source`` is, and whether it is the very hidden copy made of it then."""
    copy, known = record_of(home, data), papers(home)
    if copy:
        last = next(r for r in known if r["source_path"] == copy["source_path"])
        if last["file_sha256"] != copy["file_sha256"]:
            raise No(f"this is an older hidden copy. Run it on {last['source_path']}, or on {last['file']}.")
        return last, True
    at = source.resolve()
    return next((r for r in known if at in (Path(r["source_path"]), Path(r["file"]).resolve())), None), False


def salt(home: Path) -> bytes:
    """The request's own: a new one, not yet written, where it has none."""
    at = home / FOLDER / SALT
    return at.read_bytes() if at.is_file() else os.urandom(16)


def hashed(grain: bytes, what: bytes | str) -> str:
    return hashlib.sha256(grain + (what.encode() if isinstance(what, str) else what)).hexdigest()[:16]


def dots_at(grain: bytes, dots: np.ndarray, box: list[int]) -> str:
    """What the page shows at ``box``: the same again only where nothing there changed or moved."""
    x0, y0, x1, y1 = box
    return hashed(grain, repr((dots.shape, box)).encode() + dots[y0:y1, x0:x1].tobytes())


def words(page: Any) -> list[Word]:
    """The page's words that can be copied out, each in shares of the page as it is shown."""
    import pymupdf

    w, h, out = page.rect.width, page.rect.height, list[Word]()
    for x0, y0, x1, y1, text, block, line, _n in words_on(page):
        if said := "".join(c for c in text.casefold() if c.isalnum()):
            r = (pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix).normalize()
            out.append((said, (r.x0 / w, r.y0 / h, r.x1 / w, r.y1 / h), (block, line)))
    return out


def words_under(grain: bytes, on: list[Word], box: tuple[float, float, float, float]) -> list[list[Any]]:
    """The words a good part of which is under ``box``, a line of them together: how long each is, and its hash."""
    lines = dict[tuple[int, int], str]()
    for said, (x0, y0, x1, y1), line in on:
        across, down = min(x1, box[2]) - max(x0, box[0]), min(y1, box[3]) - max(y0, box[1])
        if across > (x1 - x0) / 5 and down > (y1 - y0) / 3:
            lines[line] = lines.get(line, "") + said
    return [[len(said), hashed(grain, said)] for said in lines.values()]


def unsettled(once: list[dict[str, Any]], fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Of the places hidden ``once`` and since lost or taken back, those no place hidden in this run (``fresh``) stands
    for: it has the same dots, or the same words, and stands for one of them once."""
    out, has = [], [(p["under"], [w[1] for w in p["words"]]) for p in fresh]
    for p in once:
        want = [w[1] for w in p["words"]]
        for under, said in has:
            if under == p["under"] or (want and all(said.count(w) >= want.count(w) for w in want)):
                for w in want:
                    if w in said:
                        said.remove(w)
                break
        else:
            out.append(p)
    return out
