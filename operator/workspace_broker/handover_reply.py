"""The words the Operator says when the firm's workspace finishes a hand-over (the design's section 4).

Every word is code's. A revision or a new document: one fixed sentence naming the files, by the names
they were filed under. An answer: the sentences the workspace's code checked (each quoted fact found on
its cited page, ``packs/general/handover/answer.py``) inside one fixed frame; a request that asked a question
beside its documents gets the document sentence and then the answer in the same frame. No other agent text
is slotted into a reply, and nothing here asks the firm anything.

Stdlib only. Nothing here reads a mailbox, a matter or a document: :func:`compose` is handed what the
seat recorded (``handover_return.deliver``).
"""

from __future__ import annotations

import re
from typing import Any

#: The forms a hand-over is delivered in (the workspace's result shapes, ``packs/general``).
FORMS = ("revision", "new_document", "answer")

#: The fixed sentences, one per form and count. ``{files}`` is the quoted names, joined by code.
SENTENCES: dict[str, str] = {
    "revision_one": "The revised document is filed on the matter as a new version of the same file: {files}.",
    "revision_many": "The revised documents are filed on the matter, each as a new version of the same file: {files}.",
    "new_document_one": "The document is filed on the matter: {files}.",
    "new_document_many": "The documents are filed on the matter: {files}.",
    "answer_lead": "Here is what the file shows:",
    "answer_where": "Each point is from the page of the file named beside it.",
}
#: The most answer sentences one reply carries (a longer answer is not an answer to one email).
MAX_SENTENCES = 12
#: What an answer sentence may not be: a question, or a stated limit (the firm is never asked anything).
_LIMIT = re.compile(
    r"\?|\b(?:i|we)\s+(?:can(?:no|')t|could\s*n[o']t|am\s+unable|are\s+unable|was\s+unable|were\s+unable)\b"
    r"|\bunable\s+to\b|\blet\s+(?:me|us)\s+(?:look|check)\b",
    re.IGNORECASE,
)
_NAME = re.compile(r"^[^\x00-\x1f\"]{1,200}$")


class Unworded(ValueError):
    """What the seat was handed cannot be put in the fixed words; nothing is recorded."""


def and_list(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _files(files: list[dict[str, Any]]) -> list[str]:
    names = [str(f.get("name") or "").strip() for f in files]
    if not names or any(not _NAME.fullmatch(n) for n in names):
        raise Unworded("every filed document needs its name as filed")
    return [f'"{n}"' for n in names]


def _answer(sentences: list[Any]) -> list[str]:
    out = []
    for s in sentences:
        text = " ".join(str((s or {}).get("sentence") or "").split()) if isinstance(s, dict) else ""
        page = (s or {}).get("page") if isinstance(s, dict) else None
        name = str((s or {}).get("file_name") or "").strip() if isinstance(s, dict) else ""
        if not text or _LIMIT.search(text) or not isinstance(page, int) or page < 1 or not _NAME.fullmatch(name):
            raise Unworded("every answer sentence is a plain statement with its file and page")
        out.append(f'{text} ("{name}", page {page})')
    if not out or len(out) > MAX_SENTENCES:
        raise Unworded(f"an answer is 1 to {MAX_SENTENCES} sentences")
    return out


def compose(form: str, files: list[dict[str, Any]], answer: list[Any]) -> str:
    """The reply's whole text before the sign-off, in code's words. Raises Unworded."""
    if form not in FORMS:
        raise Unworded(f"the form is one of {FORMS}")
    if form == "answer":
        if files:
            raise Unworded("an answer files nothing")
        lines = "\n".join(f"- {s}" for s in _answer(answer))
        return f"{SENTENCES['answer_lead']}\n\n{lines}\n\n{SENTENCES['answer_where']}"
    names = _files(files)
    key = f"{form}_{'one' if len(names) == 1 else 'many'}"
    text = SENTENCES[key].format(files=and_list(names))
    if not answer:
        return text
    # A request that asked a question beside its documents: the one reply carries both, each in code's frame.
    lines = "\n".join(f"- {s}" for s in _answer(answer))
    return f"{text}\n\n{SENTENCES['answer_lead']}\n\n{lines}\n\n{SENTENCES['answer_where']}"


__all__ = ["FORMS", "MAX_SENTENCES", "SENTENCES", "Unworded", "and_list", "compose"]
