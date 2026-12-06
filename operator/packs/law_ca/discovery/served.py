"""The reading of one owed set and of the caption, made by code from the reader's anchors.

The reader names where each request begins and ends; code copies the words
between those anchors from the page's own text layer, so no request text on a
page with a text layer ever comes from the model, and there is nothing to
compare a transcription with. Only a scanned page, which has no text layer,
carries the reader's transcription, and every request read from one is marked
``read_from_scan``.

Pages are given as ``{page number: raw text layer or None}``; None is a scan.
Failures are short codes with file, request number and page, never document
text, because they are saved and named to the reader on a retry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.discovery import margins
from packs.law_ca.discovery.owed import FORM_ITEMS, norm, numbering_of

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


def _copy_spans(requests: list[dict[str, Any]], ft: margins.FileText, where: str) -> list[str]:
    """The text between each request's start and its end anchor, bounded by the next request's start."""
    failures = []
    found = [r for r in requests if "_s" in r]
    for i, r in enumerate(found):
        s = int(r["_s"])
        bound = int(found[i + 1]["_s"]) if i + 1 < len(found) else len(ft.text)
        if bound <= s:
            failures.append(f"{where} no. {r.get('number')}: requests are not in the order they appear")
            continue
        end = _anchor(r.get("end"))
        span = ft.text[s:bound]
        count = span.count(end) if end else 0
        if count != 1:
            word = "not found" if count == 0 else "found more than once"
            failures.append(f"{where} no. {r.get('number')}: end anchor {word} before the next request")
            continue
        e = span.index(end) + len(end)
        r["_text"] = span[:e]
    return failures


def _request_out(r: dict[str, Any], pages: Pages, set_type: str) -> tuple[dict[str, Any], str | None]:
    """The request as the result carries it, or a failure."""
    page = r.get("page")
    scan = isinstance(page, int) and pages.get(page, "") is None
    out: dict[str, Any] = {"number": r.get("number"), "page": page, "read_from_scan": scan}
    if "run" in r:
        out["run"] = r["run"]
    if numbering_of(set_type) == "form":
        number = str(r.get("number"))
        out["number"] = number
        out["text"] = FORM_ITEMS.get(number)  # the public form's words, never the reader's (ruling 5)
        raw = pages.get(page) if isinstance(page, int) else None
        if raw is not None and number not in margins.page_text(raw):
            return out, f"item {number}: not on page {page}"
        return out, None
    out["number"] = _plain_number(r.get("number"))
    if out["number"] is None:
        return out, f"no. {r.get('number')}: the number is not a whole number"
    if scan:
        text = _anchor(r.get("text"))
        out["text"] = text
        return out, None if text else f"no. {r.get('number')}: no transcription for a scanned page"
    out["text"] = r.get("_text")
    return out, None


def _numbering(numbers: list[Any], set_type: str, set_number: Any, runs: list[Any], stated: Any) -> str:
    """Why the numbers are not a sequence the type allows, or ""."""
    if len(runs) > 1:
        return "numbering restarts: more than one run"
    if isinstance(stated, int) and not isinstance(stated, bool) and stated != len(numbers):
        return f"the paper states {stated} requests and {len(numbers)} were read"
    if numbering_of(set_type) == "form":
        if not all(isinstance(n, str) and _FORM_NUMBER.match(n) for n in numbers):
            return "a form item number is not of the form's shape"
        keys = [tuple(int(p) for p in n.split(".")) for n in numbers]
        return "" if keys == sorted(set(keys)) else "form items repeat or are out of order"
    if not numbers or not all(isinstance(n, int) for n in numbers):
        return "a request number is not a whole number"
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
    failures: list[str] = []
    if numbering_of(set_type) == "plain":
        ft = margins.file_text(pages)
        failures += _find_starts(requests, ft, pages, where)
        failures += _copy_spans(requests, ft, where)
    out = []
    for r in requests:
        item, failure = _request_out(r, pages, set_type)
        out.append(item)
        if failure:
            failures.append(f"{where} {failure}")
    runs = [x for x in finding.get("runs") or [] if isinstance(x, dict)]
    result = {
        "file": finding.get("file"),
        "set_type": set_type,
        "request_count": len(out),
        "requests": out,
        "runs": [{"heading": _anchor(x.get("heading")), "first": x.get("first"), "last": x.get("last")} for x in runs],
    }
    irregular = ""
    if not failures:
        numbers = [o["number"] for o in out]
        irregular = _numbering(numbers, set_type, finding.get("set_number"), runs, finding.get("stated_count"))
    return SetReading(result, failures, irregular)


CAPTION_LISTS = ("court", "plaintiffs", "defendants")


def read_caption(finding: Any, pages: Pages | None) -> tuple[dict[str, Any] | None, list[str]]:
    """The caption copied from the court filing the reader named, with what failed to be found there."""
    if not isinstance(finding, dict):
        return None, []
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
    """Every record plaintiff or defendant whose name matches no caption name of its role, listed, never fixed.

    ``court`` pairs it, in order, with the caption names of that role that no
    record name matches; None when there is no such caption name.
    """
    out = []
    for role, key in (("plaintiff", "plaintiffs"), ("defendant", "defendants")):
        names = caption[key]
        recorded = [p for p in record if p.get("role") == role]
        record_norms = {norm(p.get("name")) for p in recorded}
        spare = [n for n in names if norm(n) not in record_norms]
        caption_norms = {norm(n) for n in names}
        for p in recorded:
            if norm(p.get("name")) not in caption_norms:
                out.append({"role": role, "record": p.get("name"), "court": spare.pop(0) if spare else None})
    return out
