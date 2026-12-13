"""The workspace chronology's store of transcribed pages: a scanned page of the same bytes is transcribed once.

WHY (the Captain, 2026-12-11, approving the cost build). The workspace chronology transcribed every scanned page
again in every job that read it (an update reads the matter's pages again), and kept nothing past the job. The
jobs runner already has the one store of paid page text (runners/jobs/jobs/matter/store.py ``PageStore``: keyed
by the file's sha256 and the page, every matter that uses a page named on it, purged and probed by matter). This
module is the chronology's door to it, nothing else:

- ``stored`` (the kind's read ``stored_pages``, chron_doorway.py): each asked page any lane already read,
  through the read-only path the request planner uses (``any_reading``, #4551), in the form the kind's own
  transcription takes (``[handwritten]`` first on a handwritten page, the seat's ``handwriting_field``). The
  kind transcribes only the rest.
- ``keep`` (at every sitting's end, seat_chron_job.py): every page the kind transcribed this job (its
  ``labels`` result) written into the store under the job's matter, in the seat's raw form (the
  ``HANDWRITING:`` field line, then the text), so a later job, or another lane, reads it instead of paying.

The file's sha256 is the records manifest's own (chron_records.py records it as it lays the file out). Where it
lives on the workspace: ``STORE_DIR`` (a gone-means-gone layer, .claude/rules/removal-layers.md); purge a matter
with ``python -m jobs.textcache purge --matter <id> --dir ~/workrunner/page-store``. An economy,
never a gate: no store, or no jobs runner, transcribes as before.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: The workspace's store, beside the work runner's job folders on the ops volume.
STORE_DIR = Path.home() / "workrunner" / "page-store"
#: The kind's transcription, as the store's ``<method>`` (12 hex): a page another way is another method.
METHOD = hashlib.sha256(b"workspace medical_chronology transcribe v4").hexdigest()[:12]
FAILED = "[page transcription failed]"
HANDWRITTEN = "[handwritten]\n"


def open_store(root: Path | None = STORE_DIR, *, read_only: bool = False, lane: str = "chronology") -> Any:
    """The jobs runner's page store at ``root``, or None when the jobs runner is not installed here. ``lane``:
    whose counts the store's stats carry (the demand reads its scanned pages through this same door,
    demand_pages.py)."""
    try:
        from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner
    except ImportError:
        return None
    return page_store.PageStore(root, lane=lane, read_only=read_only, log=lambda _m: None)


#: Where a page's file is found: a records folder (its manifest names each file's sha256), or the files'
#: sha256 by name already in hand (the demand's scanned files, which have no manifest).
Files = Path | dict[str, str]


def _shas(records: Files) -> dict[str, str]:
    if isinstance(records, dict):
        return {str(k): str(v) for k, v in records.items()}
    manifest = json.loads((records / "manifest.json").read_text(encoding="utf-8"))
    return {str(f["file"]): str(f["sha256"]) for f in manifest.get("files") or [] if f.get("sha256")}


def stored(records: Files, pages: list[list[Any]], store: Any) -> dict[str, str]:
    """``{"<file>#<page>": text}`` for each asked page the store holds a finished reading of."""
    if store is None or not store.on:
        return {}
    from jobs.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the jobs runner

    shas, out = _shas(records), {}
    for file, page in pages:
        hit = store.any_reading(shas.get(str(file)), int(page))
        if hit is not None:
            out[f"{file}#{int(page)}"] = handwriting_field(hit)
    return out


def raw(text: str) -> str:
    """A kind's page text in the store's raw form: the seat's ``HANDWRITING:`` field, then the text."""
    if text.startswith(HANDWRITTEN):
        return "HANDWRITING: yes\n" + text[len(HANDWRITTEN) :]
    return "HANDWRITING: no\n" + text


def keep(labelled: dict[str, Any] | None, texts_of: Callable[[dict[str, Any]], dict[str, str]], records: Files,
         matter_id: str, store: Any) -> int:  # fmt: skip
    """Write every page the job transcribed (not a text-layer page, not a failed one, not one it read from the
    store) into the store under ``matter_id``; how many were written."""
    if store is None or not store.on or not labelled or not matter_id:
        return 0
    texts = texts_of(labelled)
    skip = {*labelled.get("text_pages", []), *labelled.get("failed_pages", []), *labelled.get("from_store", [])}
    shas, kept = _shas(records), 0
    for key, text in texts.items():
        file, _, page = key.rpartition("#")
        if key in skip or text == FAILED or file not in shas:
            continue
        kept += bool(store.put(shas[file], int(page), METHOD, raw(text), matter_id, stop_reason="end_turn"))
    store.flush()
    return kept
