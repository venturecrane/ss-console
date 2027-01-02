"""Whether a page's own text layer can be taken as its words, or the page is read like a scan. Stdlib only.

``caption_thin``: a pleading's first page whose layer names neither side; ``layer_thin``: a layer of too few
words on any page; ``unstamped_dismissal``: a dismissal whose filed stamp may be only an image. Read by
document_deliverables/support/doc_pages.py. No name, matter or document is in any of them.
"""

from __future__ import annotations

import re
from typing import Any

from records_contract import set_names

# -- quotes across a page break ------------------------------------------------------------------------------


def _norm(text: Any) -> str:
    return set_names.norm(str(text or ""))


_PARTY_WORD = re.compile(r"(?<![a-z])(?:plaintiffs?|defendants?|petitioners?|respondents?)(?![a-z])")


def caption_thin(page: Any) -> bool:
    """Whether a pleading's first page has a text layer naming neither side ("plaintiff", "defendant",
    "petitioner", "respondent"): its caption box is an image, so the page is read like a scan, its text the
    layer and the reading. A blank page is a scan already, not thin."""
    text = _norm(page)
    return bool(text) and not _PARTY_WORD.search(text)


#: A page whose text layer holds fewer words than this has no usable layer: it is read like a scan, its text
#: the layer and the reading. The court kinds' floor (document_deliverables/matter_file/papers/readable ``litigation_no_text``) is 25
#: characters, so a layer of 4 to 10 words (a scanned pleading's printed court header and footer over an
#: image body) passed as text and was never asked of a page store or a reader. The task runner's own page
#: figures set the line: a full typed page carries 2,000 non-space characters or more (readable
#: ``DRAWN_TEXT_CHARS``), about 330 words; its THIN line is 200 characters, about 33 words. Twenty words is 6% of a
#: full page, above the header-and-footer band of a scan and under the chronology's thin line. A real short page
#: (a signature block) caught by it loses nothing: its layer is kept and a reading only added.
THIN_LAYER_WORDS = 20
#: A word: two letters or more. Pleading-paper margin numbers and other digits are not words.
_LAYER_WORD = re.compile(r"[a-z]{2,}")


def layer_words(page: Any) -> int:
    """How many words a page's text layer holds (``_LAYER_WORD``)."""
    return len(_LAYER_WORD.findall(_norm(page)))


def layer_thin(page: Any) -> bool:
    """Whether a page has a text layer too thin to be its words (fewer than ``THIN_LAYER_WORDS``): read like a
    scan, on any page. A page with no layer at all is a scan already, not thin."""
    text = _norm(page)
    return bool(text) and layer_words(text) < THIN_LAYER_WORDS


# -- dismissals ----------------------------------------------------------------------------------------------

_DISMISS = re.compile(r"(?<![a-z0-9])dismiss(?:al|als|ed|es|ing)?(?![a-z0-9])")
#: A date as a clerk or a stamp writes it: 10/01/2026, 10-1-26, October 1, 2026, 1 Oct 2026.
_DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?"
    r"\s+\d{4}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4})"
)
#: A court's mark that a paper was filed, as a stamp or the court prints it: an endorsed or electronically filed
#: stamp, a conformed copy, "FILED" with the court (its county's name may stand before it: "FILED <county> COUNTY
#: SUPERIOR COURT"), the clerk or a date beside it.
_STAMP = re.compile(
    rf"(?<![a-z0-9])(?:endorsed(?:\s*-?\s*filed)?|electronically\s+filed|e-?filed|conformed(?:\s+copy)?|"
    rf"filed\s*:?\s*(?:(?:[a-z][a-z.'-]*\s+){{0,3}}?county\s+superior\s+court|superior\s+court|clerk|{_DATE}))"
    rf"(?![a-z0-9])"
)
#: The clerk's line of a request for dismissal, counted only when the clerk filled in its date: "Dismissal entered
#: as requested on (date): 10/01/2026". The printed blank line is never a mark.
_ENTERED = re.compile(rf"(?<![a-z0-9])entered(?:\s+as\s+requested)?(?:\s+on)?\s*(?:\(date\))?\s*:?\s*{_DATE}")


def _stamped(text: str) -> bool:
    """A court's filed mark in ``text`` (normalised): a stamp's words, or the clerk's dismissal line with its date."""
    return bool(_STAMP.search(text)) or bool(_ENTERED.search(text))


def unstamped_dismissal(page: Any) -> bool:
    """A dismissal paper's page whose text layer holds a dismissal word and no filed mark: its stamp may be only
    an image, so the page is read like a scan (its text the layer and the reading)."""
    text = _norm(page)
    return bool(text) and bool(_DISMISS.search(text)) and not _stamped(text)


__all__ = [
    "THIN_LAYER_WORDS",
    "caption_thin",
    "layer_thin",
    "layer_words",
    "unstamped_dismissal",
]
