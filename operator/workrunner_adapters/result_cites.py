"""The cited items of a worker's result, checked on their pages (result_check, CHECK): every page text code can
check a quote on, whichever route saved it, and each claim, bill or chronology row held to its page. A quote on a
page no route saved is the note ``quote_unchecked`` for the lead, never a refusal."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from records_contract.order import on_page
from records_contract.order_facts import flat

from packs.law_ca.documents import cited
from workrunner_adapters import fetched_pages
from workrunner_adapters import result_sweep as rs
from workrunner_adapters.result_law import Law

if TYPE_CHECKING:
    from workrunner_adapters.result_check import Prepared

#: The header of one page of text, as prepare and ``row_tools read`` write it.
_HEAD = re.compile(r"^=== (?P<name>.*) \| page (?P<page>\d+) ===[ \t]*$", re.M)


#: Where a reading of a PDF the lead will file is kept: ``pages/filed-<the start of its sha256>/<n>.txt``.
FILED = "filed-"


def filed_key(sha256: str) -> str:
    """WHY by its bytes (2026-12-16): kept by the PDF's name and page number, the readings of two photographs stood in
    for another person's unread scan when the exhibit was built again under the same name, and the check passed."""
    return f"{FILED}{sha256[:16]}"


class Saved:
    """Every page text code can check a quote on: prepare's (prepared/, when it ran) and the pages ``row_tools
    read`` saved (``pages/<file id>/<n>.txt``, its header naming the file), by file name or file id. A reading of a PDF
    the lead will file is kept by that PDF's bytes (``filed_key``) and found only by them (:meth:`of_bytes`)."""

    def __init__(self, home: Path, prep: Prepared | None, fetch: Callable[[str], str] | None = None) -> None:
        self.home, self.prep, self.law = home, prep, Law(home, fetch)
        self.read: dict[str, dict[int, str]] = {}
        #: The pages laid from a fetched file's raw text layer (fetched_pages ``laid``), by every key the file goes by,
        #: with who laid them: a miss on one the check laid is a note (:func:`_cite_codes`); on one the lead's read
        #: laid, a refusal unless the checking agent reads the statement (cite_cover.py).
        self.laid: dict[tuple[str, int], str] = {}
        laid = fetched_pages.laid(home)
        for p in sorted((home / "pages").glob("*/*.txt")) if (home / "pages").is_dir() else []:
            if not p.stem.isdigit():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            head = _HEAD.match(text)
            body = text[head.end() :] if head else text
            named = [head.group("name").strip()] if head and not p.parent.name.startswith(FILED) else []
            for key in {p.parent.name, *named}:
                self.read.setdefault(key, {})[int(p.stem)] = body
                if (by := laid.get((p.parent.name, int(p.stem)))) is not None:
                    self.laid[(key, int(p.stem))] = by

    def walled(self, name: str) -> bool:
        return self.prep is not None and self.prep.walled(name)

    def out_of_range(self, name: str, page: Any) -> bool:
        """A page prepare knows the file has no such page of (never a file only the lead read)."""
        return self.prep is not None and name in self.prep.files and not self.prep.has_page(name, page)

    def pages(self, name: str) -> list[str]:
        """The file's page texts, index n-1 for page n; "" for a page no route saved."""
        known = self.prep.pages(name) if self.prep is not None and name in self.prep.files else []
        read = self.read.get(name, {})
        return [(known[n - 1] if n <= len(known) else "") or read.get(n, "")
                for n in range(1, max([len(known), *read]) + 1)]  # fmt: skip

    def of_bytes(self, data: bytes) -> list[str]:
        """A filed PDF's saved page texts, by what it holds and never by its name: the lead's readings of these very
        bytes, then those of the case's file they are a copy of, as fetched or as prepare laid it out."""
        sha = hashlib.sha256(data).hexdigest()
        own, out = self.pages(filed_key(sha)), []
        files = self.home / "case-files" / "files"  # row_tools ``fetch``: "<file id> <name>"
        for p in sorted(files.glob("* *")) if files.is_dir() else []:
            if p.stat().st_size == len(data) and hashlib.sha256(p.read_bytes()).hexdigest() == sha:
                out = out or self.pages(p.name.partition(" ")[0])
        for name, entry in (self.prep.files if self.prep is not None else {}).items():
            out = out or (self.prep.pages(name) if self.prep and entry.get("sha256") == sha else [])
        size = max(len(own), len(out))
        own, out = own + [""] * (size - len(own)), out + [""] * (size - len(out))
        return [a if a.strip() else b for a, b in zip(own, out, strict=True)]

    def name_filed(self, name: str, data: bytes) -> None:
        """A claim may cite a filed PDF by its name: the readings of its bytes, unless the case has a file so named."""
        if name not in self.read and not (self.prep is not None and name in self.prep.files):
            self.read[name] = {n: t for n, t in enumerate(self.of_bytes(data), 1) if t.strip()}

    def saved(self, name: str, page: Any) -> bool:
        pages = self.pages(name)
        return type(page) is int and 1 <= page <= len(pages) and bool(pages[page - 1].strip())


#: Codes a cited item may carry that are notes for the lead, never refusals: a quote on a page no route saved.
UNCHECKED = "quote_unchecked"


def _law_codes(item: dict[str, Any], saved: Saved, value: str) -> list[str]:
    """A claim cited to the law (result_law.py): an official source code fetched, its quote on that page, its value
    in the quote."""
    if not all(isinstance(item.get(k), str) for k in ("url", "quote", value)):
        return ["malformed"]
    text = saved.law.text(item["url"])
    if text is None:
        return ["law_not_fetched"]
    out = [] if on_page([text], 1, item["quote"]) else ["quote_not_on_page"]
    return out if cited.holds(str(item[value]), item["quote"]) else [*out, "value_not_in_quote"]


def _cite_codes(item: Any, saved: Saved, value: str) -> list[str]:
    """A cited item's codes: not walled, on a page its file has, its quote on that page where a page text was saved
    (else ``quote_unchecked``, a note), ``value`` in the quote (an amount compared in cents, $ optional). A claim
    may cite an official law page by ``url`` in place of a file and page (:func:`_law_codes`)."""
    if isinstance(item, dict) and value != "amount" and "url" in item and "file" not in item:
        return _law_codes(item, saved, value)
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("file", "quote", value)):
        return ["malformed"]
    if saved.out_of_range(item["file"], item.get("page")):
        return ["cite_not_in_index"]
    if saved.walled(item["file"]):
        return ["cite_walled"]
    if not saved.saved(item["file"], item.get("page")):
        out = [UNCHECKED]
    else:
        out = [] if on_page(saved.pages(item["file"]), item["page"], item["quote"]) else ["quote_not_on_page"]
        # A page the check laid from a fetched file's raw text layer: a miss there is the checking agent's to judge
        # (a layer over a scan, a word broken at a line, a quote across two pages), as it was unchecked before.
        out = [UNCHECKED] if out and saved.laid.get((item["file"], item["page"])) == fetched_pages.BY_CHECK else out
    if value == "amount":
        held = rs.cents(item[value] if "$" in item[value] else "$" + item[value])
        holds = len(held) == 1 and held <= rs.cents(item["quote"])
    else:
        holds = cited.holds(str(item[value]), item["quote"])
    return out if holds else [*out, "value_not_in_quote"]


def _printed(saved: Saved, bill: dict[str, Any]) -> int:
    """How many times a bill's quote is printed on its page (as ``on_page`` compares), at least once: a page no
    route saved cannot say, so it counts once."""
    pages = saved.pages(bill["file"])
    page = pages[bill["page"] - 1] if type(bill["page"]) is int and 1 <= bill["page"] <= len(pages) else ""
    return max(1, flat(page).count(flat(bill["quote"])))


def _duplicate(saved: Saved, bill: dict[str, Any], earlier: list[dict[str, Any]]) -> bool:
    """A bill listed more times than its page prints it. WHY (2026-12-17): two separate identical charges printed on
    one page were one bill to the check, so a total counting both was refused. Listings of one file, page and amount
    whose quotes hold one another (the same charge, quoted longer or shorter) share the page's printings of it;
    distinct quotes with the same amount are separate charges."""
    q, amount = flat(bill["quote"]), rs.cents("$" + bill["amount"].lstrip("$"))

    def same(b: dict[str, Any]) -> bool:
        held = q in flat(b["quote"]) or flat(b["quote"]) in q
        return (
            (b["file"], b["page"]) == (bill["file"], bill["page"])
            and held
            and rs.cents("$" + b["amount"].lstrip("$")) == amount
        )

    return sum(map(same, earlier)) + 1 > _printed(saved, bill)


def cite_findings(
    items: Any, saved: Saved, kind: str, value: str
) -> tuple[list[dict[str, Any]], list[Any], list[dict[str, Any]]]:
    """(the findings on a list of cited items, the items that passed, the notes); ``kind`` names the index key."""
    if not isinstance(items, list):
        return [{"code": f"{kind}s_malformed"}], [], []
    out, good, notes = [], [], []
    for i, c in enumerate(items):
        codes = [f"{kind}_malformed" if x == "malformed" else x for x in _cite_codes(c, saved, value)]
        where = {k: c[k] for k in ("file", "page", "url") if isinstance(c, dict) and c.get(k) is not None}
        notes += [{"code": UNCHECKED, kind: i, **where}] if UNCHECKED in codes else []
        codes = [x for x in codes if x != UNCHECKED]
        if not codes and kind == "bill" and _duplicate(saved, c, good):
            codes = ["bill_duplicate"]
        out += [{"code": code, kind: i, **where} for code in codes]
        if not codes:
            good.append(c)
    return out, good, notes


__all__ = ["UNCHECKED", "Saved", "cite_findings"]
