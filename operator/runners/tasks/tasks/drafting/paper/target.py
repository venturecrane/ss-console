"""The headings a served discovery paper's requests and responses are read by.

``head`` reads one markdown block: ``<LABEL> NO. <n>`` is a request,
``RESPONSE TO <LABEL> NO. <n>`` its response. A bare ``INTERROGATORY NO. <n>``
heading (2026-11-23) names no kind of interrogatory: it reads as :data:`BARE`."""

from __future__ import annotations

import re

from ..served import SET_TYPES

#: The request label a response heading carries -> its set type.
LABELS: dict[str, str] = {label: kind for kind, (_name, label) in SET_TYPES.items()}
_LABEL = (
    r"(SPECIAL INTERROGATORY|FORM INTERROGATORY|REQUEST FOR PRODUCTION(?: OF DOCUMENTS)?|REQUEST FOR ADMISSION"
    r"|INTERROGATORY)"
)
#: A heading that names no kind of interrogatory.
BARE = "INTERROGATORY"
_HEAD = re.compile(r"^(RESPONSE\s+TO\s+)?" + _LABEL + r"\s+NO\.?\s*(\d+(?:\.\d+)?)\s*[:.]?\s*(.*)$", re.I | re.S)
_MARKS = re.compile(r"[*_`]")
#: A bare interrogatory heading is the whole paragraph: a sentence that starts
#: "Interrogatory No. 4 asks the same" is a response's words.
_BARE_ALONE = re.compile(r"^INTERROGATORY\s+NO\.?\s*\d+(?:\.\d+)?\s*[:.]?\s*$", re.I)


def plain(block: str) -> str:
    """A block's words as a reader sees them: no markdown marks, no heading hashes."""
    return " ".join(_MARKS.sub("", re.sub(r"^#{1,6}\s+", "", block)).split())


def head(block: str) -> tuple[bool, str, str, str] | None:
    """(is a response heading, set type or ``BARE``, number, the text after the heading) or None."""
    if block.startswith("|"):
        return None
    m = _HEAD.match(plain(block))
    if not m:
        return None
    label = re.sub(r"\s+OF DOCUMENTS$", "", " ".join(m.group(2).upper().split()))
    if label == BARE and not m.group(1) and not _BARE_ALONE.match(plain(block)):
        return None
    return bool(m.group(1)), BARE if label == BARE else LABELS.get(label, ""), m.group(3), m.group(4).strip()


__all__ = ["head", "plain"]
