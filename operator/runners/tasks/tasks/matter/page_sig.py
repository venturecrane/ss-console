"""A page's text signature: when two pages carry the same words. $0.

One definition for every kind of work that asks whether two pages are the same page by
their words: the chronology's exhibit merge (``stages/exhibit_merge``) and the
exhibit build's second-copy rule (``drafting/exhibit_pages_rules.duplicates``).
A page with too little text has no signature, so empty and near-empty pages
never count as the same page by text.
"""

from __future__ import annotations

import hashlib

#: Characters of whitespace-normalized text a page needs to have a signature.
MIN_TEXT = 40


def norm(text: str) -> str:
    return " ".join((text or "").split())


def text_sig(text: str) -> str | None:
    """The signature of a page with text, or None below ``MIN_TEXT``."""
    t = norm(text)
    return "t:" + hashlib.sha256(t.encode()).hexdigest() if len(t) >= MIN_TEXT else None


__all__ = ["MIN_TEXT", "norm", "text_sig"]
