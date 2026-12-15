"""What the general kind's agent returns, read by code: closed shapes, closed codes (the hand-over design,
section 3).

``result.json`` holds exactly these keys and no others: there is no field for a recipient, a matter, a cost
cap or reply words, so the agent cannot name one.

    outcome    "done" | "could_not"
    form       "revision" | "new_document" | "answer"
    changes    revision: [{quote, file, target, part, kind, text, cites}]
    documents  the manifest: one entry for everything the request needs, [{need, is, id?, path?, library_class?}]
               (new_document: any entry; revision: ``already_filed`` and ``new`` entries beside its changes)
    answer     answer: [{sentence, quote, file, page}]; beside the documents too, when the request also asks
               a question (one reply carries both)
    could_not  {code: one of COULD_NOT}

An entry's ``need`` is the email's own words for what it covers; ``is`` says what it is: ``new`` (a document
made here, ``path`` and ``library_class``), ``already_filed`` (a document ``request/on_matter.json`` lists,
``id``), or ``new_version`` (whole new bytes for a document filed for this request, ``id``, ``path`` and
``library_class``). Which of those code accepts against the facts is ``manifest.py``'s.

Anything else is :class:`Malformed`, which code treats as a failed run (one re-ask, then could-not).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from workspace_broker.handover import AGENT_COULD_NOT, CODE_COULD_NOT

OUTCOMES = ("done", "could_not")
FORMS = ("revision", "new_document", "answer")
#: The words revision's kinds: each written by the firm's own pack and proven (words.py).
WORD_KINDS = ("replace", "shorten", "add_sentence", "caption_field", "append_item", "exhibit_add")
#: The format revision (conform.py).
CONFORM = "conform_format"
CHANGE_KINDS = (*WORD_KINDS, CONFORM)
#: The agent's own could-not codes and the codes code itself ends with: ONE home, the seat's list
#: (``workspace_broker/handover.py``), imported here so the two sides cannot drift.
COULD_NOT = AGENT_COULD_NOT
KEYS = frozenset({"outcome", "form", "changes", "documents", "answer", "could_not"})
CHANGE_KEYS = frozenset({"quote", "file", "target", "part", "kind", "text", "cites"})
DOCUMENT_KEYS = frozenset({"need", "is", "id", "path", "library_class"})
#: What a manifest entry is: made here, already on the matter for this request, or a new version of one.
NEW, ALREADY_FILED, NEW_VERSION = "new", "already_filed", "new_version"
IS = (NEW, ALREADY_FILED, NEW_VERSION)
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
class Entry:
    """One manifest entry: ``is_`` is the result's ``is``; ``id`` names a row of ``on_matter.json``."""

    need: str
    is_: str
    id: str = ""
    path: str = ""
    library_class: str = ""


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
    documents: tuple[Entry, ...] = ()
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


def _entry(row: dict[str, Any]) -> Entry:
    is_ = row.get("is")
    if is_ not in IS:
        raise Malformed(f"a document's is is one of {IS}")
    need = _text(row.get("need"), "a document's need")
    if is_ == ALREADY_FILED:
        if "path" in row or "library_class" in row:
            raise Malformed("an already filed document carries its id only")
        return Entry(need, is_, id=_text(row.get("id"), "its id"))
    made = Entry(need, is_, path=_text(row.get("path"), "a document's path"),
                 library_class=_text(row.get("library_class"), "its class"))  # fmt: skip
    if is_ == NEW:
        if "id" in row:
            raise Malformed("a new document names no id")
        return made
    return Entry(need, is_, id=_text(row.get("id"), "its id"), path=made.path, library_class=made.library_class)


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
    # A request may also ask a question beside its documents: the answer rides in the same one reply.
    answer = tuple(_sentence(r) for r in _rows(raw, "answer", ANSWER_KEYS)) if "answer" in raw else ()
    if form == "revision":
        changes = tuple(_change(r) for r in _rows(raw, "changes", CHANGE_KEYS))
        listed = tuple(_entry(r) for r in _rows(raw, "documents", DOCUMENT_KEYS)) if "documents" in raw else ()
        if any(e.is_ == NEW_VERSION for e in listed):
            raise Malformed("a revision changes a document only through its changes, never whole new bytes")
        return Result("done", form, changes=changes, documents=listed, answer=answer)
    if form == "new_document":
        docs = tuple(_entry(r) for r in _rows(raw, "documents", DOCUMENT_KEYS))
        return Result("done", form, documents=docs, answer=answer)
    if form == "answer":
        if "documents" in raw or "changes" in raw:
            raise Malformed("an answer files nothing")
        return Result("done", form, answer=tuple(_sentence(r) for r in _rows(raw, "answer", ANSWER_KEYS)))
    raise Malformed(f"form is one of {FORMS}")


__all__ = [
    "CHANGE_KINDS",
    "CODE_COULD_NOT",
    "ALREADY_FILED",
    "CONFORM",
    "COULD_NOT",
    "FORMS",
    "IS",
    "NEW",
    "NEW_VERSION",
    "WORD_KINDS",
    "Change",
    "Entry",
    "Malformed",
    "Result",
    "Sentence",
    "parse",
]
