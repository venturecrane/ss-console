"""Code writes the record's fields into the demand: the drafter writes a token, never the value.

Where the letter names the client, the date of loss, the claim number, the carrier, the addressee, the
signing attorney and the amount demanded, the drafter writes that field's token (:data:`TOKENS`); code
replaces each with the value the matter record or the request gives it (the lay-out's ``record``, decided in
jobs/demand/workspace_layout.py). A field the record does not hold becomes a highlighted blank for the
attorney, and the note says which; a token code finds nowhere is reported as not placed, so the kind's check
can hold the letter. Word's own file is changed with the standard library (the pack may not import
python-docx): each text run holding a token is cut at it, the token's run carrying the field's value, or a
yellow highlight on a blank line.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from typing import Any

from packs.law_ca import wordxml

#: Each field and the token the drafter writes where it goes.
TOKENS = {
    "client": "[CLIENT]",
    "date_of_loss": "[DATE OF LOSS]",
    "claim_number": "[CLAIM NUMBER]",
    "carrier": "[CARRIER]",
    "addressee": "[ADDRESSEE]",
    "signer": "[SIGNER]",
    "figure": "[DEMAND FIGURE]",
}
#: Each field in the attorney's words, for the note's line on a blank.
FIELD_WORDS = {
    "client": "the client's name",
    "date_of_loss": "the date of loss",
    "claim_number": "the claim number",
    "carrier": "the carrier",
    "addressee": "who the demand is addressed to",
    "signer": "the signing attorney",
    "figure": "the amount demanded",
}
BLANK = "__________"
_FIELD_OF = {token: field for field, token in TOKENS.items()}
_ANY = re.compile("|".join(re.escape(t) for t in TOKENS.values()))
_RUN = re.compile(r"<w:r(?:\s[^>]*)?>(?:(?!</w:r>).)*</w:r>", re.S)
_T = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
_RPR = re.compile(r"<w:rPr>.*?</w:rPr>|<w:rPr/>", re.S)
_HIGHLIGHT = '<w:highlight w:val="yellow"/>'
#: The run properties the schema puts after the highlight (CT_RPr's sequence).
_AFTER_HIGHLIGHT = re.compile(
    r"<w:(?:u|effect|bdr|shd|fitText|vertAlign|rtl|cs|em|lang|eastAsianLayout|specVanish|oMath)\b"
)


def _rpr(run: str, highlight: bool) -> str:
    found = _RPR.search(run)
    own = found.group(0) if found else ""
    if not highlight:
        return own
    own = re.sub(r"<w:highlight\b[^>]*/>", "", own)  # one highlight on a run, and code's is yellow
    if not own.endswith("</w:rPr>"):
        return f"<w:rPr>{_HIGHLIGHT}</w:rPr>"
    # Word reads a run's properties in the schema's order: the highlight goes before the first that follows it.
    after = _AFTER_HIGHLIGHT.search(own)
    at = after.start() if after else len(own) - len("</w:rPr>")
    return own[:at] + _HIGHLIGHT + own[at:]


def _piece(rpr: str, text: str) -> str:
    return f'<w:r>{rpr}<w:t xml:space="preserve">{html.escape(text, quote=False)}</w:t></w:r>'


def _one_run(run: str, text: str, values: dict[str, str | None]) -> str:
    """A run of one text holding tokens, cut into runs: its own text, then each token's value or blank."""
    out, at = [], 0
    for m in _ANY.finditer(text):
        if m.start() > at:
            out.append(_piece(_rpr(run, False), text[at : m.start()]))
        value = values.get(_FIELD_OF[m.group(0)])
        out.append(_piece(_rpr(run, value is None), BLANK if value is None else value))
        at = m.end()
    if at < len(text):
        out.append(_piece(_rpr(run, False), text[at:]))
    return "".join(out)


def _many_texts(run: str, values: dict[str, str | None]) -> str:
    """A run holding a token, of one text or several (a tab or a break beside it, as python-docx writes
    "Re:\\t..."): the run is cut at each text holding a token, that text written as :func:`_one_run` writes it
    (a blank yellow), and every other child (the other texts, the tab, the break) kept in a run of the run's own
    properties."""
    inner = _RPR.sub("", run[run.index(">") + 1 : -len("</w:r>")], count=1)
    plain = _rpr(run, False)
    out, at = [], 0
    for m in _T.finditer(inner):
        text = html.unescape(m.group(1))
        if not _ANY.search(text):
            continue
        if inner[at : m.start()]:
            out.append(f"<w:r>{plain}{inner[at : m.start()]}</w:r>")
        out.append(_one_run(run, text, values))
        at = m.end()
    if inner[at:]:
        out.append(f"<w:r>{plain}{inner[at:]}</w:r>")
    return "".join(out)


def fill_xml(xml: str, values: dict[str, str | None]) -> tuple[str, Counter[str]]:
    """document.xml with every token a run holds whole replaced, and how many of each it found."""
    placed: Counter[str] = Counter()

    def run(m: re.Match[str]) -> str:
        whole = m.group(0)
        texts = [html.unescape(t) for t in _T.findall(whole)]
        found = [t.group(0) for text in texts for t in _ANY.finditer(text)]
        if not found:
            return whole
        placed.update(found)
        # Every token's run goes through _many_texts, one text or several: it keeps the run's other children
        # (a tab, a break) where they stood, which a run rebuilt from its text alone would drop.
        return _many_texts(whole, values)

    return _RUN.sub(run, xml), placed


def fill(docx: bytes, values: dict[str, str | None]) -> tuple[bytes, dict[str, Any]]:
    """The letter with its tokens written by code, and a report: each token's count, the fields left blank, and
    the tokens never found. Raises wordxml.WordError for a file that is not a readable Word file."""
    xml = wordxml.read_xml(docx)
    filled, placed = fill_xml(xml, values)
    blank = sorted(_FIELD_OF[t] for t in placed if values.get(_FIELD_OF[t]) is None)
    missing = [t for t in TOKENS.values() if t not in placed]
    report = {"placed": dict(placed), "blank": blank, "missing": missing}
    return wordxml.with_xml(docx, filled), report


def left(text: str) -> list[str]:
    """Each token still in a document's visible text (one cut across runs, which code could not write)."""
    return sorted(set(_ANY.findall(text)))
