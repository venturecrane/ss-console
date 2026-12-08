"""One listed PDF's pages as the records kind reads them (the ``page_text`` read): dates of service inside a
combined file are found by page, never by guessing from its name.

``page_text {matter, file}`` -> ``{"path": folder}``. The folder holds, for every page of that one PDF,
``page-00001.txt`` where the page has a usable text layer (chron_records ``has_text``, the chronology's own
floor), else ``page-00001.jpg``, the page rendered as the chronology's pages are (chron_records ``Poppler.render``:
gray, its own DPI). A page that can be neither read nor rendered has no file; the kind treats it as unread.
Every no-text page is rendered when the folder is first made, so a run is never left waiting for one.

The file comes from the same once-per-job pull as ``page_count`` (records_send ``fetch``); the folder is made
once and kept across sittings (``.done`` marks it whole). ``{"path": None}`` when the file is not a PDF, is
past what the seat fetches, will not fetch, or cannot be opened at all. A full volume raises
``chron_records.NoSpace`` before a picture is written, never mid-write.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from workrunner_adapters import chron_records


def lay_out_pages(pdf: Path, dest: Path, tools: chron_records.PdfTools) -> Path | None:
    """The page folder for ``pdf`` in ``dest`` (made once); None when the file cannot be opened at all."""
    if (dest / ".done").is_file():
        return dest
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    try:
        count = tools.page_count(pdf)
        texts = list(tools.page_texts(pdf, count, dest)) if count > 0 else []
    except (chron_records.ToolFailed, OSError):
        shutil.rmtree(dest, ignore_errors=True)
        return None
    if count <= 0:
        shutil.rmtree(dest, ignore_errors=True)
        return None
    for page, text in enumerate(texts, start=1):
        if chron_records.has_text(text):
            (dest / f"page-{page:05d}.txt").write_text(text, encoding="utf-8")
            continue
        chron_records.ensure_room(dest, chron_records.IMAGE_ESTIMATE)
        partial = dest / f".page-{page:05d}.jpg"
        try:
            tools.render(pdf, page, partial)
        except chron_records.ToolFailed:
            partial.unlink(missing_ok=True)
            continue  # neither read nor rendered: no file, the kind treats the page as unread
        except OSError as exc:
            partial.unlink(missing_ok=True)
            if chron_records.no_space(exc):
                raise chron_records.NoSpace("a page picture could not be written") from exc
            continue
        partial.replace(dest / f"page-{page:05d}.jpg")
    (dest / ".done").write_text("")
    return dest
