"""The sentences of a records reply for each item's outcome, rendered by code from the item's values (ADR 0102).

Beside :mod:`records_contract.facts` (the finder's facts block) and :func:`records_contract.batches.continuation_text`
(a reply in parts). Once moved onto, the seat renders every reply with these from the send's values,
never a sentence a workspace or a model wrote. ``asked`` is always the request's own words (held so by
:func:`records_contract.asked.own_words`), never a model's summary of them.

The values are a send record's items, as the work runner's ``matter_documents`` kind settles them
(records_contract.picks): ``{"asked", "outcome", "files": [{name, folder, pages, page_count}], "refused":
[... with "why"], "candidates": [{name, folder}], "related": [{name, folder}], "also": [{name, folder}],
"count", "over"?}``. Files always go to the person who asked and to nobody else, so no reply says so.
"""

from __future__ import annotations

from typing import Any

from records_contract.limits import MAX_EXTRACT_PAGES, MAX_FILES, MAX_TOTAL_BYTES

#: The whole-request answers, when no item is looked for at all (the Captain, 2026-12-09: as section 6 of
#: the design writes them).
NO_MATTER = "I could not find a matter number in your request; send it again with the matter number."
NOT_OPEN = "Matter {matter} is not among the firm's open matters, so nothing was sent; check the number."
NOT_TOLD = "I could not tell which documents your request asks for; name each one and send it again."
ONE_MATTER = "Your request names more than one matter; I send from one matter per email, so ask for each separately."
#: The got-it reply, under :func:`head_line`.
GOT_IT = (
    "Received. Your request for records on matter {matter} is queued; the files and an answer for each item "
    "will come back in this thread."
)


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
    """Too large to email whole, with its page count when known, so the reply can name pages to cut."""
    count = f.get("page_count")
    has = f" has {_pages(count)} and" if count else ""
    return f"{label(f)}{has} is too large to email whole; tell me which pages."


def pages_unclear_line(f: dict[str, Any]) -> str:
    """Page words in the request that code could not read whole: nothing is cut or sent in part."""
    return f"{label(f)}: I could not read which pages you asked for, so nothing was attached; tell me which pages."


def pages_outside_line(f: dict[str, Any]) -> str:
    """Pages the request states that the file does not have."""
    said = f"{label(f)} has {_pages(f.get('page_count'))}"
    return f"{said}, so pages {f.get('pages')} are not in it; tell me which pages."


def unclear_line(asked: str, related: list[dict[str, Any]]) -> str:
    """Nothing could be settled for the item, but files on the matter relate to its words: never "not found"."""
    return (
        f"I could not tell which document is {asked}. Files that may be it: {_labels(related)}. "
        "Reply with the one you want."
    )


def also_line(files: list[dict[str, Any]]) -> str:
    """Other files that carry every word asked, beside the file the request named and that was sent."""
    return f"Also in the file, not attached: {_labels(files)}."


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
    "pages_outside": pages_outside_line,
    "pages_unclear": pages_unclear_line,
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
    if outcome == "unclear":
        return [unclear_line(asked, list(item.get("related") or []))]
    if outcome == "too_many":
        named = item.get("candidates") or item.get("refused") or []
        return [too_many_line(asked, int(item.get("count") or 0), list(named))]
    # Every refused file is said: a reason this module does not know reads as could-not, never dropped.
    out = [REFUSED.get(str(r.get("why")), could_not_line)(r) for r in item.get("refused") or []]
    return out + ([also_line(list(item["also"]))] if item.get("also") else [])


def _key(f: dict[str, Any]) -> tuple[str, str]:
    """One file of a request: its bytes (or its id, or its name where neither is known) and its pages."""
    return (str(f.get("sha256") or f.get("id") or f.get("name")), str(f.get("pages") or ""))


def reply_lines(items: list[dict[str, Any]], attach: list[dict[str, Any]]) -> list[str]:
    """The reply's sentences in order: what is attached (or, past the limits, the files named instead), then
    each item's own lines."""
    over_items = [i for i in items if i.get("outcome") == "over_limit"]
    # A file two items name is one file of the request, said and counted once (as picks.settle attaches it).
    over = list({_key(f): f for i in over_items for f in i.get("files") or []}.values())
    reason = next((str(i["over"]) for i in over_items if i.get("over")), "count")
    out = [over_limit_line(over, reason)] if over else [attached_line(attach)] if attach else []
    for i in items:
        out += item_lines(i)
    return out


def head_line(matter: str, client: str = "") -> str:
    """The line every reply on a matter starts with: its number and, read from the firm's system, its client,
    so a reader sees at once whose file the documents came from."""
    return f"Matter {matter}, client {client}." if client else f"Matter {matter}."


def got_it_text(matter: str, client: str = "") -> str:
    """The got-it reply: the head line, then :data:`GOT_IT`."""
    return f"{head_line(matter, client)}\n{GOT_IT.format(matter=matter)}"


def reply_text(items: list[dict[str, Any]], attach: list[dict[str, Any]], *, matter: str, client: str = "") -> str:
    """The whole first reply: the head line, then :func:`reply_lines`, one to a line."""
    return "\n".join([head_line(matter, client), *reply_lines(items, attach)])


#: The whole-request answers by their code.
WHOLE = {"no_matter": NO_MATTER, "not_open": NOT_OPEN, "not_told": NOT_TOLD, "one_matter": ONE_MATTER}


def whole_request_text(code: str, *, matter: str = "", client: str = "") -> str:
    """A whole request that could not be looked for. Under the head line only when the request's one matter
    is open (``not_told``): the other three have no matter of the firm's to head it."""
    line = WHOLE[code].format(matter=matter)
    return f"{head_line(matter, client)}\n{line}" if code == "not_told" and matter else line


__all__ = [
    "GOT_IT",
    "NOT_OPEN",
    "NOT_TOLD",
    "NO_MATTER",
    "ONE_MATTER",
    "WHOLE",
    "also_line",
    "ambiguous_line",
    "attached_line",
    "cannot_cut_line",
    "could_not_line",
    "cut_too_long_line",
    "internal_line",
    "item_lines",
    "got_it_text",
    "head_line",
    "label",
    "not_found_line",
    "not_pdf_line",
    "other_matter_line",
    "over_limit_line",
    "pages_outside_line",
    "pages_unclear_line",
    "reply_text",
    "reply_lines",
    "too_large_line",
    "too_large_source_line",
    "too_many_line",
    "too_long_to_search_line",
    "unclear_line",
    "whole_request_text",
]
