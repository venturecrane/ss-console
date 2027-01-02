"""Whose a paper is, by its own words: the lines a reader quotes from it, checked against the paper.

Used by :mod:`document_deliverables.library.keeper.library_find`, which keeps the paper. The judgment is the reader's; this
checks only that it rests on lines the paper has. Reads and writes nothing.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

#: The longest line a reader may quote as a paper's signature.
SIGNED_AS_MAX = 200
#: What a reader says when an unsigned paper shows no line of the firm's: whose it is is the matter's.
SIGNED_NONE = "none"
MATTER_ATTORNEY = "matter_attorney"
#: A keep that quotes no line at all: refused before anything is read, as one with no reason is.
SIGNED_AS_NEEDED = "signed_as_needed"
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "esq"}
_FOLDS = str.maketrans({**dict.fromkeys("\u2018\u2019\u201a\u201b\u2032`", "'"),
                        **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"'),
                        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")})  # fmt: skip


def fold(text: str) -> str:
    """Text as the signature check compares it: quotes, hyphens and white space folded, case ignored."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_FOLDS).split()).casefold()


#: Who signs a paper of the firm's that no attorney does: a fact kept with the example, never a bar to it.
SIGNERS = ("staff", "client", "witness")

#: The tag :func:`extract` puts before a header or footer line; a quote of one is taken without it.
MARGIN = "[margin]"


def surname(name: str) -> str:
    """A roster name's surname, folded: its last word that is not a suffix (a hyphenated one whole)."""
    words = [w for w in re.findall(r"[^\W\d_][\w'-]*", fold(name)) if w.strip(".") not in _SUFFIXES]
    return words[-1] if words else ""


def _names(quoted: str, last: str) -> bool:
    """``quoted`` names the surname ``last`` as a whole word, a hyphen counting as part of a word (a surname of
    "doe" is not in "doe-smith"), and a hyphenated surname spelled with a space instead ("smith jones") is it."""
    parts = [re.escape(p) for p in last.split("-") if p]
    return bool(parts) and re.search(rf"(?<![\w-])(?:{'[- ]'.join(parts)})(?![\w-])", quoted) is not None


def _quoted(line: str) -> str:
    """A line the reader copied, folded, without the extract's margin tag: the paper's own words are what follow it."""
    quoted = fold(line)
    return quoted[len(MARGIN) :].strip() if quoted.startswith(MARGIN) else quoted


def firm_check(text: str, signed_as: str, firm_line: str) -> str:
    """'' when a paper no attorney signs rests on two different lines of its own: the signer's (``signed_as``) and
    the one that shows the firm made it (``firm_line``). Whether they show it is the reader's judgment, as
    :func:`signed_check`'s is: our attorney's name on a line proves nothing by itself, a paper served on us has it."""
    signer, firm, words = _quoted(signed_as), _quoted(firm_line), fold(text)
    if not signer:
        return SIGNED_AS_NEEDED
    if signer == SIGNED_NONE or len(signer) > SIGNED_AS_MAX or signer not in words:
        return "signed_as_not_in_paper"
    ok = bool(firm) and firm != signer and len(firm) <= SIGNED_AS_MAX and firm in words
    return "" if ok else "firm_line_not_in_paper"


def signed_check(text: str, name: str, signed_as: str, because: str, responsible: Any) -> str:
    """'' when the reader's account of whose the paper is holds exactly, else ``signed_as_not_in_paper``.

    ``signed_as`` is the line the reader relied on (a signature, or for an unsigned paper the letterhead, from line
    or footer showing the firm wrote it): at most :data:`SIGNED_AS_MAX` characters, in the paper's text and naming
    the attorney's surname, folded (:func:`fold`). ``none`` holds only with ``because`` :data:`MATTER_ATTORNEY` and
    the attorney the matter's responsible one (``responsible``: called for the name only then). Nothing else
    decides whose a paper is: the judgment is the reader's, the check is that it rests on the paper's own words."""
    from operator_connector_sdk.library.caller import attorney_key

    quoted = _quoted(signed_as)
    if not quoted:
        return SIGNED_AS_NEEDED
    if quoted == SIGNED_NONE:
        ok = (
            because == MATTER_ATTORNEY
            and bool(attorney_key(name))
            and attorney_key(responsible() or "") == attorney_key(name)
        )
        return "" if ok else "signed_as_not_in_paper"
    last = surname(name)
    if len(quoted) > SIGNED_AS_MAX or not last or quoted not in fold(text):
        return "signed_as_not_in_paper"
    return "" if _names(quoted, last) else "signed_as_not_in_paper"


__all__ = [
    "MARGIN",
    "MATTER_ATTORNEY",
    "SIGNED_AS_MAX",
    "SIGNED_AS_NEEDED",
    "SIGNED_NONE",
    "SIGNERS",
    "firm_check",
    "fold",
    "signed_check",
    "surname",
]
