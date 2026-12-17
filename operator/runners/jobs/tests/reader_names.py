"""Every place a file's name and extension are joined, and the string each makes.

A pulled row keeps a document's name and its extension apart; places in the
jobs bundle join them back, some to SHOW a name (to the model, to a firm), some
to KEY on it. An email attachment's row keeps its extension in its name AND in
``ext``, so the join reads ``x.pdf.pdf``; the same name filed reads ``x.pdf``.
Every cell here runs one join site over ``ROWS`` (both of those, a plain file, a
file with no extension, and a ``.msg`` container) and records the strings it
produced. (The join sites of the seat's chronology run and of the drafting
revision were removed with the seat's closed routes, 2026-12-14.)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

#: The rows every join site is given (``id``, ``name``, ``ext`` as pulled).
ROWS: list[dict[str, Any]] = [
    {"id": "n-emailed", "name": "x.pdf", "ext": ".pdf", "folder": "/MEDICAL", "folderId": "fold-med"},
    {"id": "n-filed", "name": "x", "ext": ".pdf", "folder": "/MEDICAL", "folderId": "fold-med"},
    {"id": "n-plain", "name": "Clinic Note 01-20-26", "ext": ".docx", "folder": "/MEDICAL", "folderId": "fold-med"},
    {"id": "n-bare", "name": "README", "ext": "", "folder": "/MEDICAL", "folderId": "fold-med"},
    {"id": "n-upper", "name": "Scan.PDF", "ext": ".PDF", "folder": "/MEDICAL", "folderId": "fold-med"},
]


# ---- one function, one join ---------------------------------------------------------------
def negotiation_prompt(tmp: Path, mp: Any) -> Any:
    from jobs.negotiation import extract, offer_check

    out = []
    for r in ROWS:
        doc = {"name": r["name"], "ext": r["ext"], "saved": "2026-10-07"}
        out.append(
            {
                "read": extract.render(doc, "the text", [], []).split("===", 1)[1].split("===")[0],
                "check": offer_check.render(doc, "the text", []).split("===", 1)[1].split("===")[0],
            }
        )
    return out


SITES: dict[str, Callable[[Path, Any], Any]] = {
    "negotiation_prompt": negotiation_prompt,
}


def _wrap(fn: Callable[[Path, Any], Any]) -> Callable[[Path, Any], Any]:
    def run(tmp: Path, mp: Any) -> Any:
        import reader_kit as rk

        return rk.scrub(fn(tmp, mp), tmp)

    return run


SITES = {k: _wrap(v) for k, v in SITES.items()}

__all__ = ["ROWS", "SITES"]
