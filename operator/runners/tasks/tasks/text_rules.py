"""Text rules written once: the patterns several kinds of work read text with, and the
document readers two of them shared as copies.

Every rule here was a byte-identical copy in two to seven modules (wave 2,
item 2.2a). Each of those modules now imports the rule under the name it
always used, so a module's own code reads exactly as before and a change to a
rule lands here once. Rules that differ between kinds of work, even slightly, are NOT
here: folding two different rules into one changes what a kind of work finds, and
each such change is its own reviewed step (2.2b).
``tests/goldens/text_rules`` pins every checker's answers.

The system's own words
    :data:`SENTINEL_LINE`, a ``=== HEADING ===`` line a model was told to write
    and a deliverable must never carry.

Document readers (the litigation status task and the negotiation watch)
    :class:`ExtractFailure`, :func:`paged`, :func:`docx_text`,
    :func:`html_text`, :func:`part_text`, :func:`doc_text`, :func:`reading` and the constants they use. Each kind
    keeps its own email walk; the PDF reading, the page rules, the prompt and
    the Word form are each kind's row in ``matter/policy`` (wave 5), named here
    under the names these readers always used.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import MIMEPart
from pathlib import Path
from typing import Callable

from document_deliverables.matter_file.papers import policy as _policy
from document_deliverables.matter_file.papers import word as _word

# ---- the system's own words --------------------------------------------------
#: A ``=== NEEDS THE ATTORNEY ===`` style heading line.
SENTINEL_LINE = re.compile(r"(?m)^\W*===\s*[A-Z][A-Z ]+[^=\n]*===\s*$")

# ---- document readers --------------------------------------------------------
PAGE_MARK = _policy.COURT_MARK
SCAN_FLOOR = int(_policy.LITIGATION.floor or 0)  # characters: a page with less carries no text layer
OCR_PROMPT = _policy.COURT_PROMPT
Ocr = Callable[[bytes], str]


class ExtractFailure(RuntimeError):
    def __init__(self, problem: str) -> None:
        self.problem = problem
        super().__init__(problem)


#: The failure code of a PDF locked with a password (``unopened``): a locked
#: attachment is named inside its email instead of making the email, body and
#: every other attachment, one unreadable file.
PASSWORD = "pdf_password"


def paged(texts: list[str]) -> str:
    return "\n".join(f"{PAGE_MARK.format(n=i)}\n{t.strip()}" for i, t in enumerate(texts, 1))


#: A fault of this machine and never of the file it was reading: it stops the run.
OURS = (ImportError, MemoryError)


@contextmanager
def reading(kind: str) -> Iterator[None]:
    """A file its reader cannot open is one unreadable file, whatever the reader raises: a Word file locked with a
    password is no zip, and the error it raised ended the whole run (2026-12-29)."""
    try:
        yield
    except (ExtractFailure, *OURS):
        raise
    except Exception as exc:  # noqa: BLE001 - every way a file can be broken is the same answer
        raise ExtractFailure(f"{kind}_unreadable: {type(exc).__name__}") from None


#: The shared Word reader (``matter/word``), a file it cannot open being one unreadable file.
docx_text = reading("docx")(_word.docx_text)


def html_text(raw: bytes | str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def part_text(part: MIMEPart) -> str:
    """An email part's own words. One naming a character set Python does not know is read all the same, a character it
    cannot place shown as such: its figures and dates are plain characters in every set."""
    try:
        return str(part.get_content())
    except LookupError:
        payload = part.get_payload(decode=True)
        return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""


def doc_text(path: Path) -> str:
    exe = shutil.which("antiword")
    if not exe:
        raise ExtractFailure("doc_unreadable: antiword is not installed on this seat")
    r = subprocess.run([exe, str(path)], capture_output=True, text=True, timeout=120, check=False)  # noqa: S603 - fixed binary, a path we wrote
    if r.returncode != 0:
        raise ExtractFailure("doc_unreadable: antiword could not read the file")
    return r.stdout


__all__ = [
    "OCR_PROMPT",
    "OURS",
    "PAGE_MARK",
    "PASSWORD",
    "SCAN_FLOOR",
    "SENTINEL_LINE",
    "ExtractFailure",
    "Ocr",
    "doc_text",
    "docx_text",
    "html_text",
    "paged",
    "part_text",
    "reading",
]
