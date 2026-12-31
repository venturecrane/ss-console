"""How a served request and the response to it are headed, read by code.

``asked`` counts a response document's answers against what the served set asks,
and ``repair_code`` finds each restated request and each response, by these. They
were part of the drafting task's own review, which nothing ran and was removed
2026-12-31.
"""

from __future__ import annotations

import re

#: A served set's request label, as a response restates it (``served.SET_TYPES``).
RESPONSE_LABELS = {
    "special_interrogatories": r"SPECIAL(?:LY\s+PREPARED)?\s+INTERROGATOR(?:Y|IES)",
    "form_interrogatories": r"FORM\s+INTERROGATOR(?:Y|IES)",
    "requests_for_production": r"(?:REQUEST\s+FOR\s+PRODUCTION(?:\s+OF\s+DOCUMENTS)?|DEMAND\s+FOR\s+(?:PRODUCTION|INSPECTION))",
    "requests_for_admission": r"REQUEST\s+FOR\s+ADMISSION",
}
NO = r"\s+NO\.?\s*(\d+(?:\.\d+)?)"
#: A response HEADING, not a sentence: a line that starts "RESPONSE" and is
#: either numbered ("RESPONSE TO SPECIAL INTERROGATORY NO. 3:", "Response No.
#: 3.", "RESPONSE TO ... NO. 12(a):") or exactly "RESPONSE" with optional
#: closing punctuation. At most ``_HEADING_WORDS`` words; after its number only
#: a lettered subpart and closing punctuation. "Response to this interrogatory
#: will be supplemented." is a sentence, never a response.
RESPONSE_HEAD = re.compile(
    r"(?i)^[\W_]*(?:(?:AMENDED|FURTHER|SUPPLEMENTAL)\s+)?RESPONSE(?:\s+TO\b[^\n.:]{0,80}?)?\s+NO\.?\s*(?P<n>\d+(?:\.\d+)?)\s*(?P<sub>\(\s*[a-z0-9]{1,3}\s*\))?"
    r"\s*[:.]?[\s*_]*$"
)
_RESPONSE_BARE = re.compile(r"(?i)^[\W_]*RESPONSE\s*[:.]?[\s*_]*$")
_HEADING_WORDS = 12


def heading(ln: str) -> tuple[str, bool] | None:
    """(number or "", is a subpart) for a response heading line, else None."""
    if len(ln.split()) > _HEADING_WORDS:
        return None
    m = RESPONSE_HEAD.match(ln)
    if m:
        return m.group("n"), bool(m.group("sub"))
    return ("", False) if _RESPONSE_BARE.match(ln) else None


__all__ = ["NO", "RESPONSE_HEAD", "RESPONSE_LABELS", "heading"]
