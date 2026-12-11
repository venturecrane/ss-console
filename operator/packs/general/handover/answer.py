"""An answer's check: every quoted fact found by code on its cited page (the hand-over design, sections 4 and
15). A checked answer goes out with no person's approval; one that fails is not sent.

For each sentence: the quote is on the cited page of the cited input file, exactly, whitespace aside; the
sentence is a statement (no question, no stated limit); and every number and every capitalised name in it is
in the request or in its own quote. Any one failing blocks the whole answer (:func:`check`'s findings), and
the hand-over ends ``answer_not_found``.

The page text is read by the caller (``page_text(file, page)``, None when the page cannot be read), so this
module reads no file and names no trade. Stdlib only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from packs.general.handover.result import Sentence

#: A question, or a sentence about what could not be done: never an answer.
LIMIT = re.compile(
    r"\?|\b(?:i|we)\s+(?:can(?:no|')t|could\s*n[o']t|(?:am|are|was|were)\s+unable)\b"
    r"|\bunable\s+to\b|\blet\s+(?:me|us)\s+(?:look|check)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d[\d,./-]*\d|\d")


def _norm(text: str) -> str:
    return " ".join(text.replace("’", "'").replace("“", '"').replace("”", '"').split())


def _names(sentence: str) -> list[str]:
    """Capitalised words that are not the sentence's first word."""
    body = sentence.strip()
    first = re.match(r"\S+", body)
    rest = body[first.end() :] if first else ""
    return [m.group(0) for m in re.finditer(r"\b[A-Z][a-zA-Z'-]+", rest)]


def findings(sentence: Sentence, request: str, page_text: Callable[[str, int], str | None]) -> list[str]:
    """The codes that block this sentence; [] when it passes."""
    out = []
    page = page_text(sentence.file, sentence.page)
    quote = _norm(sentence.quote)
    if page is None:
        out.append("page_unreadable")
    elif not quote or quote not in _norm(page):
        out.append("quote_not_on_page")
    if LIMIT.search(sentence.sentence):
        out.append("not_a_statement")
    known = _norm(request) + " " + quote
    for number in _NUMBER.findall(sentence.sentence):
        if number not in known:
            out.append("number_not_quoted")
            break
    for name in _names(sentence.sentence):
        if name not in known:
            out.append("name_not_quoted")
            break
    return out


def check(answer: Sequence[Sentence], request: str, page_text: Callable[[str, int], str | None]) -> list[dict]:
    """Every blocking finding on the answer, ``{"sentence": <index>, "code"}``; [] only when all pass."""
    if not answer:
        return [{"sentence": -1, "code": "no_sentences"}]
    return [{"sentence": i, "code": c} for i, s in enumerate(answer) for c in findings(s, request, page_text)]


__all__ = ["LIMIT", "check", "findings"]
