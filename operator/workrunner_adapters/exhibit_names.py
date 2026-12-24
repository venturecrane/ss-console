"""Every place a result's documents speak of an exhibit, beside the files it holds and the firm's own rules for
exhibits, in one file for the lead to settle. Never a refusal.

WHY (a delivered set, 2026-12-16): a response said its documents were produced as an exhibit that was not among the
files filed, and its photographs were under another letter than the firm's rule gives them; nothing said either. Code
cannot say them: "Exhibit D" in a response can be this result's own, one already on the case, one to a deposition or
one to another filing, and the words around it are what tells which. So ``row_tools check`` writes
``<home>/exhibits.txt`` and the lead settles every line (its head says how: tool_says ``EXHIBITS_HEAD``). Nothing here reads the words: each
place is its own short piece of text, each different one once, with how many times it stands there.

The file holds the documents' own words, so its path and counts are what is printed (row_tools' rule, as ``cases``).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from packs.law_ca import wordxml
from workrunner_adapters import exhibit_check as xc
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.tool_says import EXHIBITS_HEAD

OUT = "exhibits.txt"
#: Where a document speaks of an exhibit, and how much of the text after it is shown.
_SAID = re.compile(r"(?i)\b(?:exhibits?\b|exhs?\.|exs?\.)")
PIECE = 60
#: Said beside the rules when whose paper it is could not be read (row_library ``exhibit_rules``).
SIGNER_UNREAD = "THE SIGNER COULD NOT BE READ: these are the firm-wide rules only; run check again"
#: What the firm's letters are for (its ``response_scope``: which exhibit each produced document goes in), and what
#: marks the exhibits of every other paper. Said wherever the letters are, so they are never read as every paper's.
LETTERS_FOR = "FOR A PRODUCTION OF DOCUMENTS IN DISCOVERY"
OTHER_PAPERS = ("ANY OTHER PAPER: these letters are not its rule. Mark its exhibits (letters or numbers, one a "
                "source or grouped) as the signer's own finished papers of that kind mark theirs: the library's "
                "examples of the kind, laid in the row's library folder.")  # fmt: skip
#: The parts of a Word file its reader sees.
_PARTS = re.compile(r"word/(?:document|footnotes|endnotes|header\d*|footer\d*)\.xml")


def places(text: str) -> list[tuple[str, int]]:
    """Each different piece of text that starts at a mention of an exhibit, as it stands, with its count."""
    flat = " ".join(text.split())
    pieces = []
    for m in _SAID.finditer(flat):
        piece = flat[m.start() : m.start() + PIECE]
        cut = len(flat) > m.start() + PIECE and " " in piece[m.end() - m.start() + 1 :]
        pieces.append(piece.rsplit(" ", 1)[0] if cut else piece)
    return list(Counter(pieces).items())


def _words(path: Path) -> str:
    """A document's words: every part of a Word file its reader sees, or a PDF's text layer."""
    data = path.read_bytes()
    if path.suffix.lower() == ".docx":
        try:
            parts = wordxml.parts_of(data)
        except wordxml.WordError:
            return ""  # the Word checks refuse a file that does not open
        return "\n".join(wordxml.text_of(x.decode("utf-8", "replace")) for n, x in parts.items() if _PARTS.fullmatch(n))
    return "\n".join(xc.page_texts(data) or []) if path.suffix.lower() == ".pdf" else ""


def letters(firm: dict[str, Any] | None) -> str:
    """The firm's own table of which exhibit holds what (``response_scope.exhibits.letters``); "" when it set none."""
    scope = (firm or {}).get("response_scope")
    table = scope.get("exhibits") if isinstance(scope, dict) else None
    rows = [e for e in (table.get("letters") if isinstance(table, dict) else None) or [] if isinstance(e, dict)]
    return "; ".join(f"{e.get('letter')} {e.get('title')} ({', '.join(e.get('categories') or []) or 'by name or folder'})"
                     for e in rows)  # fmt: skip


def rules_said(rules: str) -> list[str]:
    """Every recorded rule of the firm's that speaks of an exhibit, whole, from its ``rules.txt`` (firm_rules.py)."""
    blocks = re.split(r"(?m)^(?=\d+\. )", rules)
    return [b.strip() for b in blocks if re.match(r"\d+\. ", b) and _SAID.search(b)]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(home: Path, result: dict[str, Any], firm: dict[str, Any] | None, rules: str | None) -> list[str]:
    """``exhibits.txt``, and the lines to print of it. ``rules``: the firm's recorded rules, None when not read."""
    files = [(Path(str(f["path"])), str(f.get("name") or Path(str(f["path"])).name)) for f in result.get("files") or []]
    files = [(p, name) for p, name in files if p.is_file()]
    built = {_sha(p): p for p in sorted((home / xc.EXHIBITS).glob("*/Exhibit *.pdf"))}
    held = {_sha(p) for p, _name in files}
    texts = [("the reply", str(result.get("message") or ""))]
    texts += [(name, _words(p)) for p, name in files if _sha(p) not in built]  # an exhibit's own pages are not ours
    named = [(who, got) for who, text in texts if (got := places(text))]
    absent = [p for sha, p in built.items() if sha not in held]
    out = [EXHIBITS_HEAD]
    for who, got in named:
        out += ["", f"{who}:", *(f"  {n} x  {piece}" for piece, n in got)]
    out += [] if named else ["", "  none"]
    out += ["", "FILES IN THIS RESULT:", *([f"  {name}" for _p, name in files] or ["  none"])]
    out += ["", "BUILT FOR THIS ROW, NOT IN THIS RESULT:", *(f"  {p}" for p in absent)] if absent else []
    table = "could not be read: run check again" if firm is None else letters(firm) or "none set"
    out += ["", f"THE FIRM'S EXHIBIT LETTERS, {LETTERS_FOR}: {table}", f"  {OTHER_PAPERS}"]
    out += ["", "THE FIRM'S RECORDED RULES THAT SPEAK OF EXHIBITS:"]
    said = rules_said(rules) if rules is not None else ["could not be read: run check again"]
    out += [f"  {x}" for x in said] or ["  none recorded"]
    out += [f"  {SIGNER_UNREAD}"] if SIGNER_UNREAD in (rules or "") else []
    write_whole(home / OUT, "\n".join(out) + "\n")
    lines = [f"EXHIBITS NAMED {sum(len(g) for _w, g in named)} places in {len(named)} documents, {len(files)} files:"
             f" read {home / OUT} and settle each"]  # fmt: skip
    return lines + [f"BUILT, NOT IN THIS RESULT: {p}" for p in absent]


def for_check(seat: Any, home: Path, row: dict[str, Any], said: dict[str, Any]) -> list[str]:
    """``exhibits.txt`` laid out for the lead by ``row_tools check``, never part of the check's own answer: the firm's
    exhibit scope and rules read from the seat first. A read that fails is said, and the check's own answer stands."""
    from workrunner_adapters import exhibit_tool, row_library
    from workrunner_adapters.row_tools import CASE_FILES
    from workrunner_adapters.seat_errors import error_code

    try:
        exhibit_tool.scope(seat, home)
        firm = xc.load(home / CASE_FILES / exhibit_tool.FIRM)
        return write(home, said, firm, row_library.exhibit_rules(seat, home, row))
    except Exception as exc:  # noqa: BLE001 - a read that fails is said; the check's own answer stands
        return [f"EXHIBITS NAMED could not be laid out ({error_code(exc)}): run check again"]


__all__ = ["LETTERS_FOR", "for_check", "OTHER_PAPERS", "OUT", "letters", "places", "rules_said", "write"]
