"""The delivered reply's exhibit lines, from the runner's ``exhibits`` delivery block.

The runner (``drafting/exhibit_stage.reply``) records, with no names and no
page text: each exhibit filed with its document and page counts; pages left
out by class; pages kept and named for review; another person's documents or
pages by exhibit letter and position; the letters with nothing in them. These
are the plan's reply sentences (2026-12-01, "Reply"), each in
``delivered_matter.SENTENCES["drafting"]``; a value missing leaves its
sentence out. A job whose exhibits were held has no block, so its reply says
only what was filed.
"""

from __future__ import annotations

from typing import Any, Callable

from .delivered_wording import and_list, lines, positive

Say = Callable[..., "str | None"]

#: A left-out class (``exhibits.class_of``), in the reply's words. A class
#: with no row here is left out of the reply, never guessed at.
LEFT_WORDS = {
    "cover": "fax and vendor cover sheets",
    "request_letter": "the firm's records request letters",
    "authorization": "signed authorizations",
    "vendor_index": "vendor index pages",
    "blank": "blank pages",
    "duplicate": "duplicate copies",
    "firm_paper": "letters and papers sent to or by the firm",
    "correspondence": "insurer and other correspondence",
    "recorded_statement": "recorded statements",
    "invoice": "invoices",
    "vendor_invoice": "records vendor invoices",
    "settlement_statement": "settlement statements",
    "word_file": "Word files, which cannot be attached as PDF pages",
    "removed": "documents you asked to take out",
}
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")


def _n(n: Any, one: str, many: str) -> str | None:
    k = positive(n)
    return None if k is None else f"{k} {one if k == 1 else many}"


def _ordinal(n: Any) -> str | None:
    k = positive(n)
    if k is None:
        return None
    return _ORDINALS[k - 1] if k <= len(_ORDINALS) else f"number {k}"


def _letter(x: Any) -> str | None:
    s = str(x or "")
    return s if len(s) == 1 and s.isalpha() and s.isupper() else None


def render(delivery: dict[str, Any], say: Say) -> str:
    block = delivery.get("exhibits")
    if not isinstance(block, dict):
        return ""
    made = [
        say("drafting", "exhibit_item", letter=_letter(e.get("letter")),
            documents=_n(e.get("documents"), "document", "documents"), pages=_n(e.get("pages"), "page", "pages"))
        for e in block.get("exhibits") or [] if isinstance(e, dict)
    ]  # fmt: skip
    made = [m for m in made if m]
    raw = block.get("left_out")
    left: dict[str, Any] = raw if isinstance(raw, dict) else {}
    gone = [
        say("drafting", "exhibit_left_item", words=LEFT_WORDS.get(str(c)), pages=_n(n, "page", "pages"))
        for c, n in sorted(left.items())
    ]
    gone = [g for g in gone if g]
    others = []
    for o in block.get("other") or []:
        if not isinstance(o, dict):
            continue
        whole = o.get("whole") is True
        n = positive(o.get("pages"))
        pages = (f"{n}-page" if n else None) if whole else _n(n, "page", "pages")
        others.append(say("drafting", "exhibit_other_whole" if whole else "exhibit_other_pages", pages=pages,
                          position=_ordinal(o.get("position")), letter=_letter(o.get("letter"))))  # fmt: skip
    return lines(
        say("drafting", "exhibits", items=and_list(made) or None),
        say("drafting", "exhibits_left", items=and_list(gone) or None),
        say("drafting", "exhibits_review", pages=_n(block.get("review"), "page", "pages")),
        *others,
        *(say("drafting", "exhibit_none", letter=_letter(x)) for x in block.get("none") or []),
    )
