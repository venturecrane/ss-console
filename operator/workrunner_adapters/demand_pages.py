"""The demand's scanned pages as the shared page reader asks for them: the same reads the chronology makes.

WHY (the Captain, 2026-12-13, "build what we need now"). The demand's transcribe step was one long agent
session over every scanned page of the matter ($7.53 and 111 turns on the one job measured), and kept nothing:
a page the chronology, the drafting or an earlier demand had already read was paid for again. The step now
reads its pages as the chronology does (packs/law_ca/demand/steps.py ``transcribe_step``): each page the
workspace's page store already holds costs nothing, and each new page is read once, a group of pages per
direct model call, then kept in the store for every later job. This module is the demand doorway's side of
that, for the seat's doorway (demand_sitting.py) and the $0 rehearsal's (demand_rehearsal.py):

- ``stored_pages`` ``{matter, pages: [[doc id, page], ...]}`` -> ``{"pages": {"<doc id>#<page>": text}}``,
  each asked page the page store holds a finished reading of (chron_page_store.py ``stored``), keyed by the
  scanned file's own sha256, as every lane keys a page;
- ``page_image`` ``{matter, file: doc id, page}`` -> ``{"path"}``: that page of the scanned file the lay-out
  copied under ``scan/`` (jobs/demand/workspace_layout.py), rendered once by the one renderer
  (chron_pages.py ``rendered``); a photo is itself;
- ``keep``: at every sitting's end, each page the job read this sitting written into the store under the
  matter (chron_page_store.py ``keep``), never a failed page or one it read from the store.

Only a document the lay-out marked for transcription is served; any other id is refused. An economy, never a
gate: no store here reads every page, as before.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from workrunner_adapters import chron_page_store, chron_pages, chron_records

TARGETS = ("stored_pages", "page_image")


def scans(layout: Path) -> dict[str, dict[str, Any]]:
    """Each document the lay-out marked for transcription, by its id: its scanned file and its page count."""
    laid = json.loads((layout / "laid_out.json").read_text(encoding="utf-8"))
    out = {}
    for d in laid.get("documents") or []:
        if d.get("transcribe") and d.get("source") and d.get("id"):
            path = layout / str(d["source"])
            if path.is_file() and layout.resolve() in path.resolve().parents:
                out[str(d["id"])] = {"path": path, "pages": int(d.get("pages") or 0)}
    return out


def shas(layout: Path) -> dict[str, str]:
    """Each scanned file's sha256 by its document id: the key every lane's page store reading is under."""
    return {doc: hashlib.sha256(s["path"].read_bytes()).hexdigest() for doc, s in scans(layout).items()}


def serve(target: str, query: dict[str, Any], layout: Path, cuts: Path, tools: Any, store: Any) -> Any:
    """The read's reply: ``stored_pages`` or ``page_image`` over the lay-out's scanned files."""
    if target == "stored_pages":
        asked = [list(p) for p in query.get("pages") or [] if isinstance(p, (list, tuple)) and len(p) == 2]
        return {"pages": chron_page_store.stored(shas(layout), asked, store)}
    if target == "page_image":
        held = scans(layout).get(str(query.get("file") or ""))
        page = query.get("page")
        if held is None:
            raise KeyError("no scanned file of the lay-out by that id")
        if type(page) is not int or not 1 <= page <= max(held["pages"], 1):
            raise KeyError("page outside the file")
        if held["path"].suffix.lower() in chron_records.IMAGES:
            return {"path": str(held["path"])}
        key = [str(query.get("file")), page]
        return chron_pages.made(
            lambda: chron_pages.rendered(_renderable(held["path"], cuts), page, cuts, tools, key=key)
        )
    raise KeyError(f"no read {target!r}")


def _renderable(path: Path, cuts: Path) -> Path:
    """The file the renderer reads for ``path``: a PDF itself; any other picture the lay-out marked for reading
    (a faxed TIFF: preflight's IMAGE_EXTS is wider than the pictures a model call takes, chron_records
    ``IMAGES``) as a one-page PDF of it, made once (chron_pages ``photo_pdf``), so it is rendered like any page
    and never refused for its file type. A picture that cannot be read is the renderer's own refusal
    (``page_unrenderable``): that page is left out and named, as any unreadable page."""
    if path.suffix.lower() == ".pdf":
        return path
    dest = cuts / f"photo-{hashlib.sha256(path.read_bytes()).hexdigest()[:24]}.pdf"
    if not dest.is_file():
        cuts.mkdir(parents=True, exist_ok=True)
        try:
            chron_pages.photo_pdf(path, dest)
        except chron_records.ToolFailed:
            return path  # the renderer refuses it as an unrenderable page, named as every other
    return dest


def keep(result: dict[str, Any] | None, texts: dict[str, str], layout: Path, matter_id: str, store: Any) -> int:
    """The pages the transcribe step read (``result``: its result, ``texts`` its kept page texts) into the
    store under ``matter_id``; how many were written. Never raises: a store that cannot be written is passed
    by."""
    if not result or not texts:
        return 0
    try:
        return chron_page_store.keep(result, lambda _r: texts, shas(layout), matter_id, store)
    except (OSError, ValueError, KeyError):
        return 0
