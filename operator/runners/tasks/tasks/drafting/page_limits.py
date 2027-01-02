"""A section's page limit, measured on the rendered pages (``format.limits``).

WHY. The attorney sets limits a model cannot keep by counting words: "the
liability section no more than three pages" (Chris Price, 2026-11-03). A page
is a fact of layout (the font, the double spacing, the chart sizes), so it is
measured, never estimated: the rendered Word file is converted to PDF in the
task (LibreOffice, headless, the same file the attorney receives), and the
section's span is read off the PDF pages, from the page its heading is on to
the last page holding its text.

``format.limits`` in ``drafting-firm.yaml``::

    limits:
      mediation_brief:
        "V. LIABILITY": 3      # a title from mediation_brief_sections; max pages

An over-limit section is a CONTENT finding (``format_check.Result.model``): the
task's one scoped format repair shortens it, the document is rendered and
measured again, and a section still over its limit stops the task for SMD with
the measured count (``length_limit``), nothing filed. A document that could not
be measured (no converter on the machine, a conversion that failed, a heading
not found on any page) is never read as within the limit: it stops the task the
same way, saying it could not be measured.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


_ROMAN = re.compile(r"^\s*[IVXLC]+\.\s*", re.I)
CONVERT_TIMEOUT_S = 180
#: Seconds one task's exhibit Word conversions may take in all
#: (``exhibit_word``): twenty slow files at the per-file limit would be an hour.
CONVERT_TOTAL_S = 600


class Unmeasured(RuntimeError):
    """The pages could not be measured; the message says why."""


def _norm(s: str) -> str:
    return " ".join(_ROMAN.sub("", s).split()).casefold()


def validate(limits: Any, classes: tuple[str, ...], sections: list[str]) -> list[str]:
    """``format.limits``: {<class>: {<section title>: <whole pages 1..100>}}; a
    mediation brief's titles are among its authored sections."""
    where = "format.limits"
    if not isinstance(limits, dict):
        return [f"{where}: expected a map"]
    out: list[str] = []
    for cls, body in limits.items():
        if cls not in classes:
            out.append(f"{where}.{cls}: unknown class (expected {list(classes)})")
            continue
        if not isinstance(body, dict) or not body:
            out.append(f"{where}.{cls}: expected a map of section title to pages")
            continue
        for title, n in body.items():
            if not isinstance(title, str) or not title.strip():
                out.append(f"{where}.{cls}: a section title must be text")
            elif not (isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 100):
                out.append(f"{where}.{cls}.{title}: expected whole pages 1..100")
            elif cls == "mediation_brief" and _norm(title) not in {_norm(s) for s in sections}:
                out.append(f"{where}.{cls}.{title}: not one of format.mediation_brief_sections")
    return out


def soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def convert(docx: Path, out_dir: Path, timeout: float = CONVERT_TIMEOUT_S) -> Path:
    """The rendered file as PDF, by headless LibreOffice in a private profile, in ``timeout`` seconds."""
    exe = soffice()
    if exe is None:
        raise Unmeasured("no PDF converter (LibreOffice) on this machine")
    profile = out_dir / "lo-profile"
    cmd = [
        exe,
        f"-env:UserInstallation=file://{profile}",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(docx),
    ]
    try:
        # The tasks uid has no home: LibreOffice gets the temp dir as one.
        env = {**os.environ, "HOME": str(out_dir)}
        subprocess.run(  # noqa: S603 - argv is soffice from PATH, fixed flags and the task's own rendered file; no shell
            cmd, check=True, capture_output=True, timeout=timeout, env=env
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unmeasured(f"the PDF conversion failed ({type(exc).__name__})") from exc
    pdf = out_dir / (docx.stem + ".pdf")
    if not pdf.is_file():
        raise Unmeasured("the PDF conversion wrote no file")
    return pdf
