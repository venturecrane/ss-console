"""What was hidden in a PDF, as :mod:`.hide` wrote it down, and the way to it. Nothing that opens a PDF is imported until
one is: this module is read on every request."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

FOLDER = "hidden"  # in the request's home: the files made, their records and their close-ups


def record_of(home: Path, data: bytes) -> dict[str, Any] | None:
    """What :mod:`.hide` wrote of these very bytes when it made them."""
    at = home / FOLDER / f"{hashlib.sha256(data).hexdigest()}.json"
    return json.loads(at.read_text()) if at.is_file() else None


def redact(home: Path, source: Path, places: Path, say: Callable[[str], object]) -> bool:
    """:func:`.hide.hide`, the one way a detail is hidden."""
    from document_deliverables.matter_file.papers.hide import hide

    return hide(home, source, places, say)


def look(home: Path, source: Path, places: Path, say: Callable[[str], object]) -> bool:
    """:func:`.close_up.look`: named places of any PDF, as it prints and as the file holds them."""
    from document_deliverables.matter_file.papers.close_up import look as looked

    return looked(home, source, places, say)


def _pdf(path: Path, data: bytes) -> bool:
    """Whether a reader may open it as a PDF: bytes before its header stop none."""
    return b"%PDF" in data[:1024] or path.suffix.lower() == ".pdf"


def unhidden(home: Path, path: Path, data: bytes, over: str) -> list[str]:
    """Why a PDF handed back may not be saved as ``data``, a new version of the file ``over`` ("" for a new one), where
    something was hidden in the paper it is: asked before each save."""
    if not (home / FOLDER).is_dir() or not _pdf(path, data):
        return []
    from document_deliverables.matter_file.papers.unhidden import unhidden as why

    no = why(home, path, data, hashlib.sha256(data).hexdigest(), over)
    return [f"{path.name}: {no}"] if no else []


def listed(home: Path, path: Path, read: Path | None) -> list[str]:
    """For the Checker, of a file handed back that is not as it ``read`` it: each place hidden in it, by page, with its
    reason and its two close-ups, or that none is while another paper of the work has some."""
    data = path.read_bytes()
    if (read and read.read_bytes() == data) or not (home / FOLDER).is_dir():
        return []
    record = record_of(home, data) or {"pages": {}}
    out = list[str]()
    if _pdf(path, data) and not any(page["places"] for page in record["pages"].values()):
        from document_deliverables.matter_file.papers.unhidden import opens

        how = (
            "look at every page of it" if opens(data) else "it does not open, so nobody could look: find out what it is"
        )
        out.append(f"NOTHING HIDDEN in {path}, while `redact` was run on a paper of this work: {how}.")
    for n, page in record["pages"].items():
        for p in page["places"]:
            cuts = f" Named as cut or crossed at its edge: {p['cuts']}." if p.get("cuts") else ""
            cuts += (
                " It also covers something beside the place or on another line: WRONG if that was to stay." * p["more"]
            )
            out.append(
                f"HIDDEN in {path}: page {n}: {p['why'].rstrip('.')}.{cuts} As it prints: {p['printed']} "
                f"What the file holds: {p['close_up']}"
            )
    out += [f"NO LONGER HIDDEN in {path}: page {p['page']}: {p['why'].rstrip('.')}. The paper changed there since it was "
            "hidden: find it, and WRONG if it shows." for p in record.get("lost", [])]  # fmt: skip
    out += [f"UNCOVERED in {path}: page {p['page']}: hidden before for: {p['was'].rstrip('.')}. Uncovered because: "
            f"{p['why'].rstrip('.')}. WRONG if a rule, request or law keeps it from the reader." for p in record.get("uncovered", [])]  # fmt: skip
    return out + [f"HIDDEN ELSEWHERE: a page of {path} is one that places are hidden on in {at}: WRONG if what was hidden there "
                  "must not reach this paper's reader." for at in record.get("beside", [])]  # fmt: skip
