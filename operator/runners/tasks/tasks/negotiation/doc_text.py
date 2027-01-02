"""One saved document as the seat reads it for the firm's workspace, at no cost: its bytes fetched by id, their
sha256, and its text by the negotiation watch's own reader (``text.text_of``), never a model.

A page with no text layer is a scan. The seat transcribes nothing: a scan's text is each transcription of it
the seat already keeps (the store of paid page text, ``matter/store``, keyed by the file's bytes and the way
the page was read), one whole-document text per way every scanned page was read. An event is
entered from a scan only when two such transcriptions print its words (``quotes``); with fewer, it is told to
a person, never entered.

The plan prints this for the workspace (``plan_by_workspace``) and the seat writer reads it again before it
writes (``enter_plan``): the same function both times, so the text whose messages the readers name is
the text code holds them to.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Any

from document_deliverables.matter_file.papers import paid as matter_paid, pull as matter_pull, store as page_store_mod
from document_deliverables.matter_file.stages.base import read_jsonl
from ..text_rules import OURS, ExtractFailure
from ..workspace_write import Transient
from . import messages, quotes, scan as scan_mod, text as text_mod

WORK_KIND = "negotiation"


class Unreadable(Exception):
    """The file gives no text: an empty file, a format with no reader, a locked PDF, or one Smokeball will not serve
    or does not hold (``fetch``)."""


class _Missing(Exception):
    """A scanned page this way of reading never read."""


def fetch(seat: Any, mid: str, f: dict[str, Any], scratch: Path) -> Path:
    """The file's bytes as the firm has them now, fetched by id (a content duplicate resolves to its
    original). A fetch that fails now is ``Transient``: the same command again goes on. One Smokeball answers for good
    (``matter/pull.retryable``) is ``Unreadable``: asking again would stop every matter's run at this one file."""
    mdir = scratch / "m" / mid
    try:
        matter_pull.fetch_all(seat, mid, [matter_pull.target(f)], mdir, lambda m: print(m, file=sys.stderr))
    except Exception as exc:
        raise Transient(f"a document could not be fetched now ({type(exc).__name__})") from exc
    rows = {r["id"]: r for r in read_jsonl(mdir / "pulled.jsonl")}
    path, row = matter_pull.resolve(rows, str(f["id"])), rows.get(str(f["id"])) or {}
    if path is None and not row.get("ok") and not matter_pull.retryable(row):
        raise Unreadable("not_available")
    if path is None:
        raise Transient(f"document {f['id']} could not be fetched now")
    return path


class _Probe:
    """A store that serves every page as empty and records which files' pages were scans."""

    def __init__(self) -> None:
        self.shas: set[str] = set()
        self.pages = 0

    def get(self, sha: str, n: int, method: str, matter: str = "") -> str:
        self.shas.add(str(sha))
        self.pages += 1
        return ""

    def missed(self) -> None:
        self.pages += 1

    def put(self, *a: Any, **k: Any) -> None:
        return None


class _Kept:
    """The seat's kept page text, read only, every page read ONE way (``method``)."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def get(self, sha: str, n: int, method: str, matter: str = "") -> str:
        got = self.store.get(sha, n, method, matter)
        if got is None:
            raise _Missing(method)
        return got

    def missed(self) -> None:
        raise _Missing("no page named")

    def put(self, *a: Any, **k: Any) -> None:
        return None


@dataclass(frozen=True)
class _Way(matter_paid.Method):
    """One way a page was read, named by the version the store keeps it under."""

    way: str = ""

    @property
    def version(self) -> str:
        return self.way


def _read_with(path: Path, ext: str, store: Any, method: str) -> str:
    way = _Way(None, "", "", 0, "", way=method)

    def ocr(_png: bytes) -> str:
        return matter_paid.stored(store, lambda _r: way, _never)

    return text_mod.text_of(path, ext, ocr)[0]


def _never() -> tuple[str, str]:
    raise _Missing("not kept")


def _methods(root: Path | None, shas: set[str]) -> list[str]:
    if root is None:
        return []
    out: set[str] = set()
    for sha in shas:
        d = root / page_store_mod.PAGES / sha
        if d.is_dir():
            out |= {p.name for p in d.iterdir() if p.is_dir()}
    return sorted(out)


def store_root() -> Path | None:
    raw = os.environ.get(page_store_mod.ENV, "").strip()
    return Path(raw) if raw else None


def read(seat: Any, mid: str, f: dict[str, Any], scratch: Path, root: Path | None) -> dict[str, Any]:
    """``{file_id, matter_id, name, ext, saved, sha256, text, transcriptions}``: ``transcriptions`` empty
    unless the file is a scan, then one whole text per way its every scanned page is kept, the first being
    ``text``. Raises ``Unreadable`` or ``Transient``."""
    path = fetch(seat, mid, f, scratch)
    meta = scan_mod.doc_of(f)
    probe = _Probe()
    try:
        with matter_paid.for_matter(mid):
            text = _read_with(path, meta["ext"], probe, "probe0000000")
            trans = []
            if probe.pages:
                kept = _Kept(page_store_mod.PageStore(root, work_kind=WORK_KIND, read_only=True, log=lambda _m: None))
                for method in _methods(root, probe.shas):
                    try:
                        trans.append(_read_with(path, meta["ext"], kept, method))
                    except _Missing:
                        continue
    except ExtractFailure as exc:
        raise Unreadable(exc.problem.split(":")[0]) from None
    except (OSError, Transient, *OURS):
        raise
    except Exception as exc:  # noqa: BLE001 - one file no reader foresaw never stops the other matters' offers
        raise Unreadable(f"reader_failed_{type(exc).__name__.lower()}") from None
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        **meta,
        "matter_id": mid,
        "sha256": sha,
        "text": trans[0] if trans else text,
        "scan": bool(probe.pages),
        "transcriptions": trans,
    }


def as_doc(d: dict[str, Any]) -> quotes.Doc:
    """The document as code holds the readers to it; ``unread`` is decided here and nowhere else."""
    return quotes.Doc(
        d["file_id"],
        d["name"],
        d["ext"],
        d["text"],
        saved=d["saved"],
        transcriptions=tuple(d["transcriptions"]),
        unread=text_mod.unread(d["text"])
        or (bool(d["scan"]) and not d["transcriptions"])
        or any(m.unread for m in messages.split(d["text"], d["ext"])),
    )


__all__ = ["Unreadable", "as_doc", "fetch", "read", "store_root"]
