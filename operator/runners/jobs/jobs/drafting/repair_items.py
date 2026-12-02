"""A served paper's repair, one request at a time.

The scoped repair (``compose.Drafter.repair``) sends every section that has a
finding WHOLE: a set's sixty requests go to the model to fix one, and every
request comes back. A request the model rewords without being asked is new
text: the delta audit reads it again and can find something new in it, so a
set's findings stop falling and its repairs end with findings left
(``converge.served``: "two repairs that did not reduce them"), which holds the
job. Here, when every finding in a requests section names its request (a
finding row's request number, or the request that carries an unfound
quotation), the model is handed only those requests, each with its own
findings, and returns only those; code merges each one back by its number and
nothing else in the section can change. A request the model does not return
stays exactly as it was (the round then changed nothing, and ``converge``
ends it as before). A served request a response skips (MISSING_ITEM) is handed
over with its served text and inserted in number order.

Scope is per row (2026-12-02, a real RFP set: 31 blocking rows, 0 repaired
one at a time because 4 named no request and 19 named theirs as "No. 27" or
"RESPONSE NO. 15", which the row reader did not read). A row names its
request by a kind word, a "No.", a range or a list (``row_items``); the rows
that do are repaired one request at a time, and only the rows that name no
request of their section (the definitions, the preamble) send that section
whole, after the item repair.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Mapping

from ..demand import draft as d
from ..demand.summarize import sha
from . import compose, quote_tail

if TYPE_CHECKING:
    from .compose import Drafter

NOTES = "=== ATTORNEY NOTES ==="
#: The verdict that asks for a request the response does not carry.
MISSING = "MISSING_ITEM"
#: With a missing response: a response left under this request may answer a
#: different one (a misnumbered heading); the model must not renumber it into
#: this one (2026-12-02 review: the old code renumbering, done by the model).
OTHER_ANSWER = "(If the response under this request answers a different request, write a new response to THIS request.)"
#: The served text this module hands the model (one folded line), echoed back: never document text.
_GIVEN = re.compile(
    r"\n*\((?:The served request No\. \d+ reads, word for word:|MISSING from this document[^)\n]*)\)\n[^\n]*|\n*\(If the response under this request answers a different request[^)\n]*\)"
)


def _flat(s: str) -> str:
    return " ".join(s.split())


#: "No." as audits print it: a capital N and its period ("No.", "NO.", "Nos.").
#: Never the word "no", never "No" without its period ("No 3 witnesses").
_NO = r"(?:No|NO|Nos|NOS)\."
#: The kind words a request number may follow besides ``compose.row_item``'s,
#: each only with its "No.": "Request No. 4", "Interrogatory No. 2",
#: "RESPONSE NO. 15", "Response to Request No. 3". Anything else before a
#: "No." (an exhibit, a Bates page, a policy, a claim, a case) names no request.
_KIND = (
    r"(?i:responses?\s+to\s+(?:special\s+)?(?:interrogator(?:y|ies)|requests?(?:\s+for\s+\w+)?)"
    r"|responses?|requests?|interrogator(?:y|ies))"
)
#: A request named in a claim: after a kind word, or a bare "No." the claim opens with.
_START = re.compile(rf"\b{_KIND}\s+{_NO}\s*(\d+)\b|^[\s`*_-]*{_NO}\s*(\d+)\b")
#: A further number in a list ("Nos. 3, 4 and 5"): one followed by a word
#: ends the list ("Response No. 5, 6 pages").
_MORE = re.compile(rf"\s*(?:,|&|(?i:\band\b))\s*(?:{_NO}\s*)?(\d+)(?=\s*(?:$|[^\sA-Za-z]|(?i:and|to|through|thru)\b))")
_RANGE = re.compile(rf"\s*(?:-|\u2013|(?i:\bto\b|\bthrough\b|\bthru\b))\s*(?:{_NO}\s*)?(\d+)\b")
#: Any number after a kind word, with or without its "No." (the detail fallback's ambiguity test).
_LOOSE = re.compile(r"(?i)\b(?:requests?|responses?|interrogator(?:y|ies)|RFP|RFA|SI)\s+(?:nos?\.?\s*)?(\d+)\b")
#: A range wider than this is not one request's finding: the row repairs its section whole.
RANGE_MAX = 12


#: A later bare "No." group in a claim that opens with one (an allow-list):
#: it counts when it is a "Nos." range or list (the real "Nos. 19-22 w w w w
#: Nos. 23-25") or directly follows a ",", ";", "and" or a previous number.
#: After a word that plainly names something else it is ignored; after any
#: other word ("see", "to", "Ex.", "Item", "Rule") the row decides nothing.
_BARE = re.compile(rf"{_NO}\s*(\d+)\b")
_NOT_A_REQUEST = frozenset({"exhibit", "bates", "policy", "claim", "case", "document", "page"})
_JOINED = re.compile(r"(?:[,;\d]|\band)\s*$", re.I)


def _later(text: str, b: re.Match[str]) -> str:
    """``"count"``, ``"skip"`` or ``"undecided"`` for a later bare group."""
    plural = text[b.start() : b.start(1)].strip().lower().startswith("nos")
    if plural and (_RANGE.match(text, b.end()) or _MORE.match(text, b.end())):
        return "count"
    if _JOINED.search(text[: b.start()]):
        return "count"
    before = (re.findall(r"[A-Za-z]+", text[: b.start()]) or [""])[-1].lower()
    return "skip" if before in _NOT_A_REQUEST else "undecided"


def _starts(text: str, opening: bool) -> list[tuple[int, int]] | None:
    """Each group's first number and where it ends: after a kind word; with
    ``opening``, the "No." the text opens with and, when it does, each later
    bare group ``_later`` lets count; None when one makes the row undecided."""
    out: dict[int, tuple[int, int]] = {}
    opens = False
    for m in _START.finditer(text):
        if m.group(2):
            if not opening:
                continue
            opens = True
        out[m.start(1) if m.group(1) else m.start(2)] = (int(m.group(1) or m.group(2)), m.end())
    if opens:
        for b in _BARE.finditer(text):
            if b.start(1) in out:
                continue
            how = _later(text, b)
            if how == "undecided":
                return None
            if how == "count":
                out[b.start(1)] = (int(b.group(1)), b.end())
    return [out[k] for k in sorted(out)]


def _numbers(text: str, opening: bool = True) -> list[int]:
    """The requests ``text`` names: the union of every group (``_starts``),
    each with its list items and ranges ("Nos. 19-22 and 23-25", "Nos. 3-5, 9
    and 12-14"); [] when they come to more than ``RANGE_MAX`` requests or a
    range runs backwards."""
    out: set[int] = set()
    starts = _starts(text, opening)
    if starts is None:
        return []
    for last, at in starts:
        out.add(last)
        while True:
            r = _RANGE.match(text, at)
            if r:
                end = int(r.group(1))
                if not last <= end <= last + RANGE_MAX:
                    return []
                out |= set(range(last, end + 1))
                at = r.end()
            x = _MORE.match(text, at)
            if x is None:
                break
            last, at = int(x.group(1)), x.end()
            out.add(last)
    return sorted(out) if len(out) <= RANGE_MAX else []


#: A quotation in a finding row: straight or curly marks, at least 12 characters inside.
_QUOTED = re.compile(r'["\u201c\u201d]([^"\u201c\u201d|]{12,600})["\u201c\u201d]')
_DASHES = str.maketrans({"\u2013": "-", "\u2014": "-", "\u2018": "'", "\u2019": "'"})


def _plain(text: str) -> str:
    """Text as a quotation is matched: quote marks and dashes made plain,
    case and whitespace folded."""
    return " ".join(text.translate(_DASHES).replace("\u201c", '"').replace("\u201d", '"').lower().split())


def _quoted_in(ln: str, items: dict[int, str]) -> list[int]:
    """The one request whose text holds the row's quotation (any quoted span
    in the row, or a MECHANICAL line's leading quote); [] for none or several."""
    spans = [_plain(q) for q in _QUOTED.findall(ln)]
    spans += [_plain(quote_tail.anchor(_flat(_parts(ln)[1])))]
    plain = {k: _plain(t) for k, t in items.items()}
    # every span found anywhere must sit under the same one request: spans
    # under two requests decide nothing (the finding may be about either)
    hits = {k for q in spans if len(q) >= 12 for k, t in plain.items() if q in t}
    return sorted(hits) if len(hits) == 1 else []


def _parts(line: str) -> tuple[str, str]:
    m = compose.FINDING.search(line)
    return (line[: m.start()], line[m.end() :]) if m else (line, "")


def row_items(line: str) -> list[int]:
    """The requests a finding row's claim names: a kind word
    (``compose.row_item``, or one with its "No."), a "No." the claim opens
    with, a list or a range; [] for none."""
    n = compose.row_item(line)
    return [n] if n is not None else _numbers(_parts(line)[0])


def _on(ln: str, items: dict[int, str]) -> list[int]:
    """The requests of this section a finding row sits on ([] for none): its
    claim's; else the one request holding its quotation; else the one request
    its detail names after a kind word."""
    ns = row_items(ln)
    detail = _parts(ln)[1]
    if not ns:
        ns = _quoted_in(ln, items)
    if not ns:
        once = _numbers(detail, opening=False)
        # any other request the detail names, even loosely ("inside response 14"), makes it undecided
        loose = {int(x) for x in _LOOSE.findall(detail)}
        ns = once if len(once) == 1 and loose <= set(once) else []
    missing = compose.row_verdict(ln) == MISSING
    return ns if ns and all(n in items or missing for n in ns) else []


def split(flagged: list[tuple[str, str, str]]) -> tuple[dict[str, dict[int, list[str]]], list[tuple[str, str, str]]]:
    """Each flagged section's finding rows by the request they sit on (the item
    repair's), and the rows that sit on no request of their section, by
    section (repaired whole). A request number flagged in two sections goes
    whole in the later one (the reply is merged by number)."""
    by: dict[str, dict[int, list[str]]] = {}
    rest: list[tuple[str, str, str]] = []
    seen: set[int] = set()
    for head, body, lines in flagged:
        items = compose.split_items(body)[1]
        on: dict[int, list[str]] = {}
        left: list[str] = []
        for ln in lines.splitlines():
            if not compose.FINDING.search(ln):
                continue
            ns = _on(ln, items) if items else []
            if not ns or seen & set(ns):
                left.append(ln.strip())
                continue
            for n in ns:
                on.setdefault(n, []).append(ln.strip())
        seen |= set(on)
        if on:
            by[head] = on
        if left:
            rest.append((head, body, "\n".join(left)))
    return by, rest


def scope(flagged: list[tuple[str, str, str]]) -> dict[str, dict[int, list[str]]] | None:
    """The finding rows that sit on requests, by section and request; None when none do."""
    return split(flagged)[0] or None


def prompt(
    flagged: list[tuple[str, str, str]], by: dict[str, dict[int, list[str]]], served: Mapping[int, str]
) -> str | None:
    """The user turn of an item repair; None when a missing request has no
    served text to hand over."""
    parts = []
    for head, body, _lines in flagged:
        items = compose.split_items(body)[1]
        for n, lines in by.get(head, {}).items():
            if n in items:
                text = items[n]
                # A restatement with a word off: the model gets the served words to
                # restate, and the response under it to check against them.
                if n in served and any(compose.row_verdict(ln) == "NOT_VERBATIM" for ln in lines):
                    text += f"\n\n(The served request No. {n} reads, word for word:)\n{served[n]}"
            elif n in served:
                text = f"(MISSING from this document. The served request No. {n} reads:)\n{served[n]}"
            else:
                return None
            if any(compose.row_verdict(ln) == MISSING for ln in lines):
                text += f"\n\n{OTHER_ANSWER}"
            parts.append(
                f"## REQUEST TO REPAIR: section {head}, No. {n}\n\n{text}\n\n"
                f"### AUDIT FINDINGS FOR THIS REQUEST\n" + "\n".join(lines)
            )
    return (
        "ITEM REPAIR. You receive ONLY the requests with findings, each with its own findings. Output each one "
        "repaired and complete (a response restates its request and answers it), starting with its own label "
        "line and number exactly as this document labels its requests, in the same order, and nothing else: no "
        "other request, no heading, no notes. Never change a request's number.\n\n" + "\n\n---\n\n".join(parts)
    )


def returned(reply: str) -> dict[int, str]:
    """The requests a reply returned, by number; the drafter's notes and any
    heading cut off."""
    text = _GIVEN.sub("", reply.split(NOTES, 1)[0])
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    return {n: t.strip() for n, t in compose.split_items(text)[1].items() if t.strip()}


def _insert(body: str, items: dict[int, str], n: int, text: str) -> str:
    before = [k for k in items if k < n]
    if before:
        prev = items[max(before)]
        return body.replace(prev, prev + "\n\n" + text, 1)
    after = [k for k in items if k > n]
    if not after:
        return body.rstrip() + "\n\n" + text + "\n"
    nxt = items[min(after)]
    return body.replace(nxt, text + "\n\n" + nxt, 1)


def merge(draft: str, by: dict[str, dict[int, list[str]]], got: dict[int, str]) -> str:
    """``draft`` with each flagged request replaced by what the reply returned
    for its number (a missing one inserted in order); nothing else changes."""
    doc, sep, tail = draft.partition(NOTES)
    out = []
    for head, body in d.sections(doc):
        for n in by.get(head, {}):
            new = got.get(n)
            items = compose.split_items(body)[1]
            if not new:
                continue
            if n in items:
                body = body.replace(items[n], new, 1)
            else:
                body = _insert(body, items, n, new)
        out.append(body.rstrip() + "\n")
    return "\n".join(out) + (sep + tail if sep else "")


def repair(
    dr: Drafter, draft: str, flagged: list[tuple[str, str, str]], digest_part: str, version: int
) -> tuple[str | None, list[tuple[str, str, str]]]:
    """The item repair of ``draft`` (``draft-v<version>``) for the rows that
    sit on requests, and what is left for the whole-section repair (each
    section as it reads after the item repair); (None, ``flagged``) when no
    row sits on a request."""
    by, rest = split(flagged)
    served: Mapping[int, str] = getattr(dr, "served_requests", None) or {}
    user = prompt(flagged, by, served) if by else None
    if user is None:
        return None, flagged
    user += f"\n\n---\n\n## THE RECORD DIGEST (the documents the findings cite)\n\n{digest_part}"
    system = dr.compose_system() + "\n\n---\n\n" + dr.firm.prompt(dr.cls, "repair")
    r: Any = dr._call("repair", system, user, f"irepair-{version}-{sha(user)[:8]}")
    got = {n: t for n, t in returned(r.text).items() if any(n in on for on in by.values())}
    merged = merge(draft, by, got)
    now = dict(d.sections(merged.partition(NOTES)[0]))
    return merged, [(h, now.get(h, b), rows) for h, b, rows in rest]


def mechanical_for(audit: str, flagged: list[tuple[str, str, str]]) -> str:
    """``audit`` with its MECHANICAL block cut to the unfound quotations that
    sit in ``flagged``'s sections (the rest went to the item repair)."""
    m = re.search(r"## MECHANICAL:.*?(?=\n## |\Z)", audit, flags=re.S)
    if not m:
        return audit
    flat = " ".join(_flat(b) for _h, b, _a in flagged)
    keep = [
        ln
        for ln in m.group(0).splitlines()
        if not ln.startswith("- ") or (quote_tail.anchor(ln[2:].strip()) or "\0") in flat
    ]
    return audit[: m.start()] + "\n".join(keep) + audit[m.end() :]


def served_requests(served: Mapping[str, Any] | None) -> dict[int, str]:
    """A response unit's served requests by number (``served.review_map``), or {}."""
    out: dict[int, str] = {}
    for k, v in ((served or {}).get("requests") or {}).items():
        try:
            out[int(k)] = _flat(str(v))
        except (TypeError, ValueError):
            continue
    return out


__all__ = ["mechanical_for", "merge", "prompt", "repair", "returned", "row_items", "scope", "served_requests", "split"]
