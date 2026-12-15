"""A formatting revision code has proven needs nothing: the firm is told so in one fixed line, nothing filed.

WHY (2026-12-14). A formatting revision whose every delivered document already is as the request asks (each one
proven unchanged, or without the part asked of it while another has it) was held for SMD
(``revise_format_no_change``): a person was paged to tell the firm what code had already proven. The answer is
fixed and needs no judgment, so the job ends with it.

WHAT IT DOES. ``answered``: one sentence code per ask (its part and property; an ask of the formatting as the
examples have it, one code), and the closing line's code, in a stable order. ``lines``: each code's sentence, as
revise/notes.toml's ``[answers]`` says it, word for word: no value, name or number is ever typed into one.
``done``: the draft step's result for it, a revision with no document. The seat sends the lines once, in the
request's thread, with no model turn, after recording the delivered files, unchanged and read back by id, as this
job's delivery (workrunner_adapters/seat_answered.py).
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from packs.law_ca.documents.revise.format_decided import Asked

NOTES = Path(__file__).resolve().parent / "notes.toml"
#: The closing line every answer ends with.
END = "format_already_unchanged"
#: An ask of the formatting as the firm's examples have it (no value of the request's own).
EXAMPLES = "format_already_examples"
CODES = {
    ("caption", "spacing"): "format_already_caption_spacing",
    ("caption", "underline"): "format_already_caption_underline",
    ("document", "spacing"): "format_already_document_spacing",
    ("document", "underline"): "format_already_document_underline",
}
#: The key in the draft step's result that carries the codes.
KEY = "answered"


def code_of(ask: Asked) -> str:
    if ask.value is None or ask.prop not in ("spacing", "underline"):
        return EXAMPLES
    return CODES[("caption" if ask.part == "caption" else "document", ask.prop)]


def answered(asks: list[Asked]) -> list[str]:
    """The sentence codes of an answer to ``asks``: one per kind of ask, in a stable order, then the closing one."""
    return [*sorted({code_of(a) for a in asks}), END]


def sentences() -> dict[str, str]:
    raw = tomllib.loads(NOTES.read_text(encoding="utf-8"))
    return {code: str(entry["text"]) for code, entry in raw.get("answers", {}).items()}


def lines(codes: list[str]) -> list[str]:
    """Each code's fixed sentence. Raises KeyError on a code with no sentence: never a line made up."""
    said = sentences()
    return [said[c] for c in codes]


def done(every: list[Any], asks: list[Asked]) -> dict[str, Any]:
    """The draft step's result for an answer: a revision with no document, the answer's codes beside it."""
    return {
        "revision": True,
        "result": {"documents": []},
        "documents": [],
        "changes": [],
        "proof": [],
        "touched": [],
        "pinned": [{"file": t.file, "unit": t.unit, "part": t.part, "may_keep": t.may_keep} for t in every],
        "usage_micros": 0,
        "prepared": {},
        KEY: answered(asks),
    }


__all__ = ["CODES", "END", "EXAMPLES", "KEY", "answered", "code_of", "done", "lines", "sentences"]
