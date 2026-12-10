"""What the general kind's agent returns, read by code: closed shapes, closed codes (the hand-over design,
section 3).

``result.json`` holds exactly these keys and no others: there is no field for a recipient, a matter, a cost
cap or reply words, so the agent cannot name one.

    outcome    "done" | "could_not"
    form       "revision" | "new_document" | "answer"
    changes    revision: [{quote, file, target, part, kind, text, cites}]
    documents  new_document: [{path, library_class}]
    answer     answer: [{sentence, quote, file, page}]
    could_not  {code: one of COULD_NOT}

Anything else is :class:`Malformed`, which code treats as a failed run (one re-ask, then could-not).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

OUTCOMES = ("done", "could_not")
FORMS = ("revision", "new_document", "answer")
#: The words revision's kinds: each written by the firm's own pack and proven (words.py).
WORD_KINDS = ("replace", "shorten", "add_sentence", "caption_field", "append_item", "exhibit_add")
#: The format revision (conform.py).
CONFORM = "conform_format"
CHANGE_KINDS = (*WORD_KINDS, CONFORM)
#: The agent's own could-not codes, a closed list. The seat's list (workspace_broker/handover.py COULD_NOT)
#: holds these and the codes code itself ends with (:data:`CODE_COULD_NOT`); a test keeps them in step.
COULD_NOT = (
    "not_clear_what_is_asked",
    "matter_not_settled",
    "needs_firm_input",
    "no_library_example",
    "outside_the_file",
    "legal_judgment_needed",
    "inputs_unreadable",
)
#: What code ends a hand-over with when the work did not pass: a change not proven, a check that still
#: blocked after its one re-ask, an answer whose quote was not found, the cost limit reached.
#: ``work_not_finished``: the run itself failed and was not retried into a result (the driver's own ending).
CODE_COULD_NOT = ("change_not_proven", "check_blocked", "answer_not_found", "cost_limit", "work_not_finished")
KEYS = frozenset({"outcome", "form", "changes", "documents", "answer", "could_not"})
CHANGE_KEYS = frozenset({"quote", "file", "target", "part", "kind", "text", "cites"})
DOCUMENT_KEYS = frozenset({"path", "library_class"})
ANSWER_KEYS = frozenset({"sentence", "quote", "file", "page"})


class Malformed(ValueError):
    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Change:
    quote: str
    file: str
    target: str
    part: str
    kind: str
    text: str


@dataclass(frozen=True)
class NewDocument:
    path: str
    library_class: str


@dataclass(frozen=True)
class Sentence:
    sentence: str
    quote: str
    file: str
    page: int


@dataclass(frozen=True)
class Result:
    outcome: str
    form: str = ""
    changes: tuple[Change, ...] = ()
    documents: tuple[NewDocument, ...] = ()
    answer: tuple[Sentence, ...] = ()
    could_not: str = ""


def _text(value: Any, what: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise Malformed(f"{what} is not text")
    return value


def _rows(raw: dict[str, Any], key: str, allowed: frozenset[str]) -> list[dict[str, Any]]:
    rows = raw.get(key)
    if not isinstance(rows, list) or not rows:
        raise Malformed(f"{key} is a non-empty list")
    for row in rows:
        if not isinstance(row, dict) or set(row) - allowed:
            raise Malformed(f"a {key} entry carries only {sorted(allowed)}")
    return rows


def _change(row: dict[str, Any]) -> Change:
    kind = _text(row.get("kind"), "a change's kind")
    if kind not in CHANGE_KINDS:
        raise Malformed(f"a change's kind is one of {CHANGE_KINDS}")
    conform = kind == CONFORM
    return Change(
        quote=_text(row.get("quote"), "a change's quote"),
        file=_text(row.get("file"), "a change's file"),
        target="" if conform else _text(row.get("target"), "a change's target"),
        part="" if conform else _text(row.get("part"), "a change's part"),
        kind=kind,
        text="" if conform else _text(row.get("text"), "a change's text", empty=kind == "shorten"),
    )


def _sentence(row: dict[str, Any]) -> Sentence:
    page = row.get("page")
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise Malformed("an answer sentence's page is a page number")
    return Sentence(
        _text(row.get("sentence"), "a sentence"),
        _text(row.get("quote"), "a sentence's quote"),
        _text(row.get("file"), "a sentence's file"),
        page,
    )


def parse(raw: Any) -> Result:
    """The result in its closed shape, or Malformed."""
    if not isinstance(raw, dict) or set(raw) - KEYS:
        raise Malformed(f"result.json carries only {sorted(KEYS)}")
    outcome = raw.get("outcome")
    if outcome == "could_not":
        code = raw.get("could_not")
        code = code.get("code") if isinstance(code, dict) and set(code) == {"code"} else None
        if code not in COULD_NOT:
            raise Malformed(f"could_not.code is one of {COULD_NOT}")
        return Result("could_not", could_not=str(code))
    if outcome != "done":
        raise Malformed(f"outcome is one of {OUTCOMES}")
    form = raw.get("form")
    if form == "revision":
        return Result("done", form, changes=tuple(_change(r) for r in _rows(raw, "changes", CHANGE_KEYS)))
    if form == "new_document":
        docs = [
            NewDocument(_text(r.get("path"), "a document's path"), _text(r.get("library_class"), "its class"))
            for r in _rows(raw, "documents", DOCUMENT_KEYS)
        ]
        return Result("done", form, documents=tuple(docs))
    if form == "answer":
        return Result("done", form, answer=tuple(_sentence(r) for r in _rows(raw, "answer", ANSWER_KEYS)))
    raise Malformed(f"form is one of {FORMS}")


__all__ = [
    "CHANGE_KINDS",
    "CODE_COULD_NOT",
    "CONFORM",
    "COULD_NOT",
    "FORMS",
    "WORD_KINDS",
    "Change",
    "Malformed",
    "NewDocument",
    "Result",
    "Sentence",
    "parse",
]
