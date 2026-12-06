"""The reading of one owed set and of the caption, made by code from the reader's anchors.

The reader names where each request begins and ends; code copies the words
between those anchors from the file's joined text layer, so no request text on
a page with a text layer ever comes from the model. Code also ties each number
to its words: the words just before a request's start must be that request's
own heading with the number the reader gave ("SPECIAL INTERROGATORY NO. 7:"),
nothing but the next heading may lie between one request's end and the next
one's start, and no heading of the set may follow the last request read. So a
skipped request, a dropped last request, or an end anchor placed inside a
request each fail the check by request number.

Only a scanned page, which has no text layer, carries the reader's
transcription. A request that begins on one, or whose span runs across one,
is taken whole from the reader's transcription and marked ``read_from_scan``:
code never joins around a page it cannot read.

Pages are given as ``{page number: raw text layer or None}``; None is a scan.
Failures are short codes with file, request number and page, never document
text, because they are saved and named to the reader on a retry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.discovery import margins
from packs.law_ca.discovery.owed import FORM_ITEMS, heading_pattern, loose, norm, numbering_of

Pages = dict[int, str | None]
_FORM_NUMBER = re.compile(r"^\d+\.\d+$")


@dataclass
class SetReading:
    """One owed set as code read it. ``irregular`` is a correct reading whose numbering the type does not allow."""

    result: dict[str, Any]
    failures: list[str] = field(default_factory=list)
    irregular: str = ""


def _plain_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _anchor(value: Any) -> str:
    return margins.collapse(value) if isinstance(value, str) else ""


def _find_starts(requests: list[dict[str, Any]], ft: margins.FileText, pages: Pages, where: str) -> list[str]:
    """Each text-layer request's start position, written onto the request as ``_s``; failures returned."""
    failures = []
    for r in requests:
        page = r.get("page")
        if not isinstance(page, int) or page not in pages:
            failures.append(f"{where} no. {r.get('number')}: page {page} is not a page of the file")
            continue
        if pages[page] is None:
            continue
        start = _anchor(r.get("start"))
        lo, hi = ft.region(page)
        hits = [m.start() for m in re.finditer(re.escape(start), ft.text)] if start else []
        on_page = [h for h in hits if lo <= h < hi]
        if len(on_page) != 1:
            word = "not found" if not on_page else "found more than once"
            failures.append(f"{where} no. {r.get('number')}: start anchor {word} on page {page}")
            continue
        r["_s"] = on_page[0]
    return failures


def _scans_between(ft: margins.FileText, pages: Pages, lo: int, hi: int) -> list[int]:
    """The scanned pages whose place in the joined text lies from ``lo`` to ``hi``, both included.

    A scan adds no text, so its place is where the next page's text would begin: a scan right
    after a request's last word sits AT that request's end, and one before the next request
    sits within one space of that request's start.
    """
    return [p for p, raw in pages.items() if raw is None and lo <= ft.starts[p] <= hi]


@dataclass
class _Span:
    ft: margins.FileText
    pages: Pages
    heading: re.Pattern[str]
    where: str


def _heading_ok(sp: _Span, r: dict[str, Any]) -> str | None:
    """A failure unless the words just before the start are this request's own heading and number."""
    s = int(r["_s"])
    found = re.search(sp.heading.pattern + r"\s*$", sp.ft.text[max(0, s - 200) : s], re.IGNORECASE)
    if found is None or int(found.group(1)) != _plain_number(r.get("number")):
        return f"{sp.where} no. {r.get('number')}: the words before its start are not its own heading and number"
    return None


def _end(sp: _Span, r: dict[str, Any], bound: int) -> str | None:
    """Set the request's end and text, or mark it read from a scan its span crosses; a failure or None."""
    s = int(r["_s"])
    end = _anchor(r.get("end"))
    span = sp.ft.text[s:bound]
    count = span.count(end) if end else 0
    reach = s + span.index(end) + len(end) if count == 1 else bound
    # Inside the span: after its start and before its last word. With no end found, a scan right at
    # the bound counts too, since the request's words may run onto it.
    crossed = [p for p in _scans_between(sp.ft, sp.pages, s + 1, reach) if count != 1 or sp.ft.starts[p] < reach]
    if crossed:
        r["_scan"] = True
        if count == 1:
            r["_e"] = reach
        if not _anchor(r.get("text")):
            return f"{sp.where} no. {r.get('number')}: runs across scanned page {crossed[0]}; give its whole text"
        return None
    if count != 1:
        word = "not found" if count == 0 else "found more than once"
        return f"{sp.where} no. {r.get('number')}: end anchor {word} before the next request"
    r["_e"], r["_text"] = reach, span[: reach - s]
    return None


def _gap_ok(sp: _Span, a: dict[str, Any], b: dict[str, Any], run_heading: str) -> str | None:
    """Nothing but b's heading (after a new run's own heading) may lie between a's end and b's start."""
    lo, hi = int(a["_e"]), int(b["_s"])
    if _scans_between(sp.ft, sp.pages, lo, hi):
        return None  # a page code cannot read lies between: the scan flag carries that request
    allowed = (rf"(?:{loose(run_heading)}\s*)?" if run_heading else "") + sp.heading.pattern
    if re.fullmatch(rf"\s*{allowed}\s*", sp.ft.text[lo:hi], re.IGNORECASE) is None:
        return f"{sp.where} between no. {a.get('number')} and no. {b.get('number')}: words that are not a heading"
    return None


def _run_heading(runs: list[dict[str, Any]], a: dict[str, Any], b: dict[str, Any]) -> str:
    run = b.get("run", 1)
    if run == a.get("run", 1) or not isinstance(run, int) or not 1 <= run <= len(runs):
        return ""
    return _anchor(runs[run - 1].get("heading"))


def _copy_spans(sp: _Span, requests: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[str]:
    """Copy each request between its anchors and tie its number to its heading; failures by request number."""
    failures: list[str] = []
    found = [r for r in requests if "_s" in r]
    for i, r in enumerate(found):
        bound = int(found[i + 1]["_s"]) if i + 1 < len(found) else len(sp.ft.text)
        if bound <= int(r["_s"]):
            failures.append(f"{sp.where} no. {r.get('number')}: requests are not in the order they appear")
            continue
        failures += [f for f in (_heading_ok(sp, r), _end(sp, r, bound)) if f]
    for a, b in zip(found, found[1:], strict=False):
        if "_e" in a:
            failures += [f for f in [_gap_ok(sp, a, b, _run_heading(runs, a, b))] if f]
    last = found[-1] if found else None
    if last is not None and "_e" in last and sp.heading.search(sp.ft.text[int(last["_e"]) :]):
        failures.append(f"{sp.where} after no. {last.get('number')}: a request heading follows that was not read")
    return failures


def _form_item(r: dict[str, Any], pages: Pages, out: dict[str, Any]) -> str | None:
    """A form item: its number must be a string, found on a text page as a whole token."""
    number = r.get("number")
    if not isinstance(number, str) or not _FORM_NUMBER.match(number.strip()):
        return f"item {number!r}: a form item number must be a string such as '2.1'"
    number = number.strip()
    out["number"], out["text"] = number, FORM_ITEMS.get(number)  # the public form's words, never the reader's
    # A checked box is a drawn mark: the reader sees it on the page image, and code cannot check it on
    # any page, text layer or not, since every item number is printed whether or not it is checked.
    out["checked_by"] = "agent"
    page = r.get("page")
    raw = pages.get(page) if isinstance(page, int) else None
    if raw is None:
        return None
    if re.search(rf"(?<![\d.]){re.escape(number)}(?![\d])(?!\.\d)", margins.page_text(raw)) is None:
        return f"item {number}: not on page {page}"
    return None


def _request_out(r: dict[str, Any], pages: Pages, set_type: str) -> tuple[dict[str, Any], str | None]:
    """The request as the result carries it, or a failure."""
    page = r.get("page")
    scan = (isinstance(page, int) and pages.get(page, "") is None) or bool(r.get("_scan"))
    out: dict[str, Any] = {"number": r.get("number"), "page": page, "read_from_scan": scan}
    if "run" in r:
        out["run"] = r["run"]
    if numbering_of(set_type) == "form":
        out["read_from_scan"] = isinstance(page, int) and pages.get(page, "") is None
        return out, _form_item(r, pages, out)
    out["number"] = _plain_number(r.get("number"))
    if out["number"] is None:
        return out, f"no. {r.get('number')}: the number is not a whole number"
    if scan:
        text = _anchor(r.get("text"))
        out["text"] = text
        # A request that only runs across a scan has already been reported by its span.
        missing = not text and not r.get("_scan")
        return out, f"no. {r.get('number')}: no transcription for a scanned page" if missing else None
    out["text"] = r.get("_text")
    return out, None


def _numbering(numbers: list[Any], set_type: str, set_number: Any, runs: list[Any], stated: Any) -> str:
    """Why the numbers are not a sequence the type allows, or ""."""
    if len(runs) > 1:
        return "numbering restarts: more than one run"
    count = _plain_number(stated)
    if count is not None and count != len(numbers):
        return f"the paper states {count} requests and {len(numbers)} were read"
    if numbering_of(set_type) == "form":
        keys = [tuple(int(p) for p in n.split(".")) for n in numbers]
        return "" if keys == sorted(set(keys)) else "form items repeat or are out of order"
    if not numbers:
        return "no request numbers"
    first = numbers[0]
    if numbers != list(range(first, first + len(numbers))):
        return "the numbers are not one run in order"
    later_set = isinstance(set_number, int) and set_number >= 2
    return "" if first == 1 or (later_set and first >= 1) else "the first set does not begin at 1"


def read_set(finding: dict[str, Any], set_type: str, pages: Pages) -> SetReading:
    """One owed set from the reader's finding and the file's pages."""
    where = str(finding.get("file"))
    requests = [dict(r) for r in finding.get("requests") or [] if isinstance(r, dict)]
    if not requests:
        return SetReading({}, [f"{where}: no requests were returned for an owed set"])
    runs = [x for x in finding.get("runs") or [] if isinstance(x, dict)]
    failures: list[str] = []
    if numbering_of(set_type) == "plain":
        ft = margins.file_text(pages)
        failures += _find_starts(requests, ft, pages, where)
        failures += _copy_spans(_Span(ft, pages, heading_pattern(set_type), where), requests, runs)
    out = []
    for r in requests:
        item, failure = _request_out(r, pages, set_type)
        out.append(item)
        if failure:
            failures.append(f"{where} {failure}")
    result: dict[str, Any] = {
        "file": finding.get("file"),
        "set_type": set_type,
        "request_count": len(out),
        "requests": out,
        "runs": [{"heading": _anchor(x.get("heading")), "first": x.get("first"), "last": x.get("last")} for x in runs],
    }
    if numbering_of(set_type) == "form":
        result["form_selection_unverified"] = True  # a flag for the draft's notes, not a stop
    irregular = ""
    if not failures:
        numbers = [o["number"] for o in out]
        irregular = _numbering(numbers, set_type, finding.get("set_number"), runs, finding.get("stated_count"))
    return SetReading(result, failures, irregular)


CAPTION_LISTS = ("court", "plaintiffs", "defendants")


def read_caption(finding: Any, pages: Pages | None) -> tuple[dict[str, Any] | None, list[str]]:
    """The caption copied from the court filing the reader named, with what failed to be found there."""
    if not isinstance(finding, dict):
        return None, ["no caption was named: name a court filing and copy its caption"]
    page = finding.get("page")
    where = f"caption {finding.get('file')} page {page}"
    if pages is None or not isinstance(page, int) or page not in pages:
        return None, [f"{where}: not a page on the matter"]
    raw = pages[page]
    lists = {k: [_anchor(v) for v in finding.get(k) or [] if isinstance(v, str)] for k in CAPTION_LISTS}
    caption = {"file": finding.get("file"), "page": page, **lists, "case_number": _anchor(finding.get("case_number"))}
    caption["read_from_scan"] = raw is None
    if raw is None:
        return caption, []
    text = margins.page_text(raw)
    failures = []
    for k in CAPTION_LISTS:
        failures += [f"{where}: a {k} entry is not on the page" for v in lists[k] if not v or v not in text]
    if not caption["case_number"] or caption["case_number"] not in text:
        failures.append(f"{where}: the case number is not on the page")
    return caption, failures


def caption_names(caption: dict[str, Any] | None) -> set[str]:
    if caption is None:
        return set()
    return {norm(n) for n in caption["plaintiffs"] + caption["defendants"]}


def differences(caption: dict[str, Any], record: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every name that differs between the record and the court's caption, listed, never fixed.

    A record plaintiff or defendant that matches no caption name of its role is
    paired, in order, with a caption name of that role that no record name
    matches (``court`` None when there is none left); a caption name left over
    is listed with ``record`` None: a party the court names and the record lacks.
    """
    out: list[dict[str, Any]] = []
    for role, key in (("plaintiff", "plaintiffs"), ("defendant", "defendants")):
        names = caption[key]
        recorded = [p for p in record if p.get("role") == role]
        record_norms = {norm(p.get("name")) for p in recorded}
        spare = [n for n in names if norm(n) not in record_norms]
        caption_norms = {norm(n) for n in names}
        for p in recorded:
            if norm(p.get("name")) not in caption_norms:
                out.append({"role": role, "record": p.get("name"), "court": spare.pop(0) if spare else None})
        out += [{"role": role, "record": None, "court": n} for n in spare]
    return out
