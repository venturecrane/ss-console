"""A Word file placed in an exhibit, as a PDF its pages can be read and kept from. $0.

WHY (2026-12-02): the hand kept all three Word files placed on the six
compared matters, whole; the exhibits left every one out because the job could
not open them. The job converts each with the same headless LibreOffice the
response's page counts use (``page_limits.convert``) and reads the PDF like any
other file. Where the job has no converter, or the conversion fails, the file
is left out and named, as before.
"""

from __future__ import annotations

import shutil
from pathlib import Path

WORD = frozenset({".doc", ".docx", ".rtf", ".odt"})
DIR = "exhibit-word"


def as_pdf(data: Path, fid: str, path: Path) -> Path | None:
    """The converted PDF of file ``fid`` (made once, kept in the job's data);
    None when it cannot be made."""
    from .page_limits import Unmeasured, convert, soffice

    out = Path(data) / DIR / f"{fid}.pdf"
    if out.is_file():
        return out
    if soffice() is None:
        return None
    work = Path(data) / DIR / f".{fid}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        src = work / f"{fid}{path.suffix.lower()}"
        shutil.copyfile(path, src)
        convert(src, work).replace(out)
    except (Unmeasured, OSError):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


__all__ = ["DIR", "WORD", "as_pdf"]
