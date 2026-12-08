"""The sentences of a records reply for each item's outcome, rendered by code from the item's values (ADR 0102).

Beside :mod:`records_contract.facts` (the finder's facts block) and :func:`records_contract.batches.continuation_text`
(a reply in parts). Once moved onto, the seat renders every reply with these from the send's values,
never a sentence a workspace or a model wrote. ``asked`` is always the request's own words (held so by
:func:`records_contract.asked.own_words`), never a model's summary of them.

Nothing renders with these yet. The values are a send record's items, as a later work-runner kind stages them:
``{"asked", "outcome", "files": [{name, folder, pages, page_count}], "refused": [... with "why"],
"candidates": [{name, folder}], "count", "matter"?}``.
"""

from __future__ import annotations

from typing import Any

from records_contract.limits import MAX_EXTRACT_PAGES, MAX_FILES, MAX_TOTAL_BYTES

OTHER_RECIPIENT = "I send matter documents only to you, the person who asked; forward them if they should go further."


def label(f: dict[str, Any]) -> str:
    """A file as the reply names it: its name, and its folder in brackets when it has one."""
    folder = str(f.get("folder") or "")
    return f"{f.get('name')} ({folder})" if folder else str(f.get("name"))


def _labels(files: list[dict[str, Any]]) -> str:
    return "; ".join(label(f) for f in files)


def _pages(count: Any) -> str:
    return f"{count} page" if count == 1 else f"{count} pages"


def attached_line(files: list[dict[str, Any]]) -> str:
    """What is attached: each file with its pages ("Police Report.pdf (6 pages); Responses pp. 3-11.pdf (9 pages)").

    A cut's range is said once: the attachment's own name carries it when the connector named it
    (``matter_files.attachment_name`` writes "pp. 3-11"), else it follows the name."""

    def one(f: dict[str, Any]) -> str:
        name, count, pages = str(f.get("name")), f.get("page_count"), str(f.get("pages") or "")
        if pages and f"pp. {pages}" not in name and f"p. {pages}" not in name:
            name = f"{name}, pages {pages}"
        return f"{name} ({_pages(count)})" if count else name

    return f"Attached: {'; '.join(one(f) for f in files)}."


def not_found_line(asked: str) -> str:
    return f"Not found in the matter's file: {asked}."


def ambiguous_line(asked: str, candidates: list[dict[str, Any]]) -> str:
    return f"More than one document could be {asked}: {_labels(candidates)}. Reply with the one you want."


def too_many_line(asked: str, count: int, files: list[dict[str, Any]]) -> str:
    return f"{count} documents could be {asked}: {_labels(files)}. Tell me which."


def other_matter_line(asked: str) -> str:
    return f"I send from one matter per request; ask again for {asked}."


def internal_line(asked: str) -> str:
    return f"Only internal papers in the matter's file match {asked}, so nothing was sent for it."


def too_large_line(f: dict[str, Any]) -> str:
    return f"{label(f)} is too large to email whole; tell me which pages."


def too_large_source_line(f: dict[str, Any]) -> str:
    return f"{label(f)} is too large to cut pages from; tell me which pages in a smaller file."


def cut_too_long_line(f: dict[str, Any]) -> str:
    return f"{label(f)}: pages {f.get('pages')} are more than {MAX_EXTRACT_PAGES} pages for one email; ask for fewer pages."


def not_pdf_line(f: dict[str, Any]) -> str:
    return f"{label(f)} is not a PDF, so it was not attached."


def cannot_cut_line(f: dict[str, Any]) -> str:
    """A combined file whose pages for a date, provider or visit could not be read to find them."""
    return f"{label(f)} could not be read to find the pages asked for; tell me which pages."


def too_long_to_search_line(f: dict[str, Any]) -> str:
    """A combined file too long to search for a date's pages inside what the job may spend: nothing spent."""
    return f"{label(f)} is too long to search for the pages asked for; tell me which pages."


def could_not_line(f: dict[str, Any]) -> str:
    """A file the one preparation path refused (encrypted, or carrying a script, action, launch or XFA form),
    and the sentence for any reason this module does not know: a refused file is never left unsaid."""
    return f"{label(f)} could not be attached from the matter's file."


#: Why everything asked for together could not be sent: what the over-limit sentence says, by the reason.
OVER_LIMIT = {
    "count": "{n} files, more than one request can carry ({most} at most)",
    "size": "{n} files, too large together for the replies one request can carry ({mib} MB at most)",
    "replies": "{n} files that will not fit in the replies one request can carry",
}


def over_limit_line(files: list[dict[str, Any]], reason: str = "count") -> str:
    """Nothing attached, the files named instead, saying the true reason (``count``, ``size`` or
    ``replies``; an unknown one reads as ``replies``, never as a count that is not true)."""
    said = OVER_LIMIT.get(reason, OVER_LIMIT["replies"]).format(
        n=len(files), most=MAX_FILES, mib=MAX_TOTAL_BYTES // 1048576
    )
    return f"The documents asked for come to {said}: {_labels(files)}. Tell me which to send."


#: A refused file's sentence by its ``why``.
REFUSED = {
    "too_large": too_large_line,
    "too_large_source": too_large_source_line,
    "cut_too_long": cut_too_long_line,
    "not_pdf": not_pdf_line,
    "could_not": could_not_line,
    "cannot_cut": cannot_cut_line,
    "too_long_to_search": too_long_to_search_line,
}


def item_lines(item: dict[str, Any]) -> list[str]:
    """One item's sentences, by its outcome: what it was not, or the files it could not attach."""
    asked, outcome = str(item.get("asked") or ""), item.get("outcome")
    if outcome == "not_found":
        return [not_found_line(asked)]
    if outcome == "other_matter":
        return [other_matter_line(asked)]
    if outcome == "internal":
        return [internal_line(asked)]
    if outcome == "ambiguous":
        return [ambiguous_line(asked, list(item.get("candidates") or []))]
    if outcome == "too_many":
        return [too_many_line(asked, int(item.get("count") or 0), list(item.get("refused") or []))]
    # Every refused file is said: a reason this module does not know reads as could-not, never dropped.
    return [REFUSED.get(str(r.get("why")), could_not_line)(r) for r in item.get("refused") or []]


def reply_lines(items: list[dict[str, Any]], attach: list[dict[str, Any]]) -> list[str]:
    """The reply's sentences in order: what is attached (or, past the limits, the files named instead), each
    item not delivered, and the fixed sentence once when any item asked for another recipient."""
    over_items = [i for i in items if i.get("outcome") == "over_limit"]
    over = [f for i in over_items for f in i.get("files") or []]
    reason = next((str(i["over"]) for i in over_items if i.get("over")), "count")
    out = [over_limit_line(over, reason)] if over else [attached_line(attach)] if attach else []
    for i in items:
        out += item_lines(i)
    if any(i.get("to_requester_only") for i in items):
        out.append(OTHER_RECIPIENT)
    return out


__all__ = [
    "OTHER_RECIPIENT",
    "ambiguous_line",
    "attached_line",
    "cannot_cut_line",
    "could_not_line",
    "cut_too_long_line",
    "internal_line",
    "item_lines",
    "label",
    "not_found_line",
    "not_pdf_line",
    "other_matter_line",
    "over_limit_line",
    "reply_lines",
    "too_large_line",
    "too_large_source_line",
    "too_many_line",
    "too_long_to_search_line",
]
