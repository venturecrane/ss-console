"""The signer a demand's request names, read in code from its own words (Law 18).

The attorney the request names, when it names exactly one attorney the firm has
authored a demand signature for (a "Requesting attorney:" or "Signing attorney:"
line first, as the firm's request template writes it, then any full name in the
text); else None, and the matter's responsible attorney signs.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping


def _fold(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split())


#: The firm's request template's own line ("Requesting attorney: Christopher Price").
_LABEL = re.compile(r"(?im)^\s*(?:requesting|signing|responsible)\s+attorney\s*:\s*(?P<who>[^\n\[]+)$")


def named_attorney(request: str, candidates: Mapping[str, Iterable[str]]) -> str | None:
    """The key of the one attorney the request names, or None. ``candidates``
    maps each attorney's key (the roster's staff name) to every full form of
    their name the firm writes (staff name, demand signer, letters name). A
    labelled line wins; otherwise exactly one attorney named anywhere in the
    text; two or more named and no label: None (the responsible attorney)."""
    forms = {key: {_fold(f) for f in names if len(_fold(f).split()) >= 2} for key, names in candidates.items()}
    for m in _LABEL.finditer(request or ""):
        said = _fold(m.group("who"))
        hits = [k for k, fs in forms.items() if any(f == said or f in said.split(" , ") for f in fs)]
        hits = hits or [k for k, fs in forms.items() if any(re.search(rf"\b{re.escape(f)}\b", said) for f in fs)]
        if len(hits) == 1:
            return hits[0]
    text = _fold(request or "")
    hits = [k for k, fs in forms.items() if any(re.search(rf"\b{re.escape(f)}\b", text) for f in fs)]
    return hits[0] if len(hits) == 1 else None


__all__ = ["named_attorney"]
