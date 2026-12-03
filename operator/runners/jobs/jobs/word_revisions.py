"""Word's tracked changes (Review, Track Changes) not yet accepted or rejected,
by element: inserted, deleted and moved text, deleted field code, and a
changed run, paragraph, numbering, table, grid, row, cell or section.

One home for every reader that must refuse or flag an unfinished change: the
paper reader (``drafting.paper.blocks``), the library edit check
(``library_edit.check``) and the firm base marker walk (``firmbase.markers``).
"""

from __future__ import annotations

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

#: Local names (no namespace).
TAGS = (
    "ins", "del", "moveFrom", "moveTo", "delText", "delInstrText", "rPrChange", "pPrChange",
    "numberingChange", "sectPrChange", "tblPrChange", "tblGridChange", "trPrChange", "tcPrChange",
    "cellIns", "cellDel", "cellMerge",
)  # fmt: skip
#: The same, as the element tags lxml reports.
QNAMES = frozenset(f"{W}{t}" for t in TAGS)

__all__ = ["QNAMES", "TAGS", "W"]
