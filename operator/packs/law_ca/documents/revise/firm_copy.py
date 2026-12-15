"""The note says which document a revision was made on when it was the firm's own copy (2026-12-14).

A firm may delete the file we delivered and save its edited copy beside it, or save a newer copy beside ours.
The seat then revises that copy (workrunner_adapters/revise_lineage.py) and the Doorway's ``deliveries`` read
names it for each laid-out document (``firm_copy``, and ``why``: ``replaced`` or ``newer_copy``). The firm's
"Check before serving" note gets one line per such document, so whoever opens it knows the revision went onto
their copy, under its own name, and not onto ours.
"""

from __future__ import annotations

import html
from typing import Any

from packs.law_ca.wordxml import read_xml, with_xml

#: The note's line for each reason, from the two file names only.
SAID = {
    "replaced": "This revision was made on {copy}, the copy saved in this folder in place of {ours}.",
    "newer_copy": "This revision was made on {copy}, the newer copy of {ours} saved in this folder.",
}


def lines(came: Any) -> list[str]:
    """One line per delivered document the seat read from the firm's copy (``came``: the ``deliveries`` read)."""
    if not isinstance(came, dict):
        return []
    out = []
    for ours, e in sorted(came.items()):
        if isinstance(e, dict) and e.get("firm_copy") and str(e.get("why")) in SAID:
            out.append(SAID[str(e["why"])].format(copy=str(e["firm_copy"]), ours=str(ours)))
    return out


def with_lines(note: bytes, said: list[str]) -> bytes:
    """The note with ``said`` added as plain paragraphs at its end, before its section settings."""
    xml = read_xml(note)
    at = xml.rfind("<w:sectPr")
    at = at if at >= 0 else xml.rfind("</w:body>")
    paras = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{html.escape(line, quote=False)}</w:t></w:r></w:p>' for line in said
    )
    return with_xml(note, xml[:at] + paras + xml[at:])
