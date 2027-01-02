"""A client's file as the words an agent works from: a PDF's page by page (:func:`layers`), a Word file's whole
(:func:`laid`). What the file is, its bytes say (``records_contract.case_words``), never its name.

WHY (2026-12-31). The agents' tool read PDFs alone and told an agent to open any other file itself. One turned a Word
file into text with a program of its own, and that program filled the workspace's disk under every other request. A
Word file is now read here, or the agent is told it was not and why. Nothing is paid for, and no program is started.
"""

from __future__ import annotations

import re
from itertools import groupby
from pathlib import Path

from records_contract import case_words as cw

#: A page with fewer is most often a scan with a printed stamp or header over it.
FEW_WORDS = 20
_OLD = "it is an old Word file (.doc), which is not read here"
_LOCKED = "it is locked with a password"
_NOT_WORD = (".xls", ".ppt", ".pps", ".pot")  # a locked file's bytes do not say what it is, so its name is believed


def is_pdf(path: Path) -> bool:
    with path.open("rb") as f:
        return b"%PDF-" in f.read(1024)


def layers(path: Path) -> list[str] | None:
    """Each page's own text ("" for a page with none); None for a file that is no PDF or cannot be opened as one."""
    if not is_pdf(path):
        return None
    try:
        from document_deliverables.matter_file.papers.pdf import pypdf_layers

        return [text.strip() for _n, text in pypdf_layers(path)]
    except Exception:  # noqa: BLE001 - a damaged PDF, or no PDF library here: no text is read, and that is said
        return None


def few(text: str) -> bool:
    return len(re.findall(r"[^\W\d_]{2,}", text)) < FEW_WORDS


def spans(pages: list[int]) -> str:
    """Pages in order, said as a person would: 1-3, 7."""
    runs = [[n for _, n in run] for _, run in groupby(enumerate(pages), lambda at: at[1] - at[0])]
    return ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def laid(path: Path, text: Path, name: str = "") -> tuple[Path | None, str]:
    """``text`` once a Word file's words are in it, or None and why nobody could read it; (None, "") for any file that
    is no Word file. Never raises: whatever goes wrong with one file is why that one was not read."""
    try:
        if text.is_file():
            return text, ""
        kind = "" if is_pdf(path) else cw.kind(path)
        if not kind or (kind == cw.LOCKED and path.suffix.lower().startswith(_NOT_WORD)):
            return None, ""
        if kind != cw.WORD:
            return None, _OLD if kind == cw.OLD_WORD else _LOCKED
        if not (words := cw.text(path.read_bytes())):
            return None, "it is a Word file with no words in it, most often a picture"
        text.parent.mkdir(parents=True, exist_ok=True)
        part = text.with_name(f".{text.name}.part")
        part.write_text(f"=== {name or path.name} | all its words ===\n{cw.NOT_HERE}\n\n{words}\n", encoding="utf-8")
        part.replace(text)
    except cw.Unreadable as exc:
        return None, f"it is a Word file, and {exc}"
    except Exception as exc:  # noqa: BLE001 - whatever stopped the reader, this one file was not read, and that is said
        return None, f"it could not be read ({type(exc).__name__})"
    return text, ""


def said_of(text: Path | None, why: str) -> str:
    """What :func:`laid` answered, for the line that names the file."""
    return f" | all its words: {text}" if text else f" | NOT READ: {why}" if why else ""


__all__ = ["FEW_WORDS", "few", "is_pdf", "laid", "layers", "said_of", "spans"]
