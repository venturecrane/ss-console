"""A Word file placed in an exhibit, as a PDF its pages can be read and kept from. $0.

WHY (2026-12-02): the hand kept all three Word files placed on the six
compared matters, whole; the exhibits left every one out because the task could
not open them. The task converts each with the same headless LibreOffice the
response's page counts use (``page_limits.convert``) and reads the PDF like any
other file. Where the task has no converter, or the conversion fails, the file
is left out and named, as before.

Each conversion has its own limit (``page_limits.CONVERT_TIMEOUT_S``); the
task's conversions together stop at ``page_limits.CONVERT_TOTAL_S``, counted in the task's data
so a restart keeps the count. WHY (release re-read 2026-12-02): twenty slow
files could each take the full per-file limit, an hour in all. A file not
converted inside the total is left out and named like a failed one.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

WORD = frozenset({".doc", ".docx", ".rtf", ".odt"})
DIR = "exhibit-word"
#: The seconds the task's conversions have taken, kept beside the PDFs.
SPENT = ".seconds"


def _spent(data: Path) -> float:
    try:
        return float((Path(data) / DIR / SPENT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0


def as_pdf(data: Path, fid: str, path: Path) -> Path | None:
    """The converted PDF of file ``fid`` (made once, kept in the task's data);
    None when it cannot be made."""
    from .page_limits import CONVERT_TOTAL_S, Unmeasured, convert, soffice

    out = Path(data) / DIR / f"{fid}.pdf"
    if out.is_file():
        return out
    if soffice() is None or _spent(data) >= CONVERT_TOTAL_S:
        return None
    work = Path(data) / DIR / f".{fid}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    began = time.monotonic()
    try:
        src = work / f"{fid}{path.suffix.lower()}"
        shutil.copyfile(path, src)
        convert(src, work).replace(out)
    except (Unmeasured, OSError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
        took = _spent(data) + time.monotonic() - began
        (Path(data) / DIR / SPENT).write_text(f"{took:.3f}", encoding="utf-8")
    return out


__all__ = ["DIR", "WORD", "as_pdf"]
