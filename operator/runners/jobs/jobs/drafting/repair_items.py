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


#: A finding row's request in the shapes audits write besides a kind word
#: (``compose.row_item``): "RESPONSE NO. 15", a bare "No. 27", "Nos. 19 to 25",
#: "Nos. 3, 4 and 5".
#: "No." with its period, or a capital "No"/"NO" (never the word "no" in "no 3 witnesses").
_NO = r"(?:\b[Nn][Oo][Ss]?\.|\bN[Oo][Ss]?\b)"
_NOS = re.compile(
    rf"{_NO}\s*(\d+)((?:\s*(?:,|&|(?i:\band\b))\s*(?:{_NO}\s*)?\d+)*)"
    rf"(?:\s*(?:-|\u2013|(?i:\bto\b|\bthrough\b|\bthru\b))\s*(?:{_NO}\s*)?(\d+))?"
)
#: A range wider than this is not one request's finding: the row repairs its section whole.
RANGE_MAX = 30


def _numbers(text: str) -> list[int]:
    out: list[int] = []
    for m in _NOS.finditer(text):
        first = int(m.group(1))
        if m.group(3):
            last = int(m.group(3))
            if not first <= last <= first + RANGE_MAX:
                return []
            out += range(first, last + 1)
        else:
            out += [first, *(int(x) for x in re.findall(r"\d+", m.group(2) or ""))]
    return sorted(set(out))


def _parts(line: str) -> tuple[str, str]:
    m = compose.FINDING.search(line)
    return (line[: m.start()], line[m.end() :]) if m else (line, "")


def row_items(line: str) -> list[int]:
    """The requests a finding row's claim names: a kind word
    (``compose.row_item``), a "No.", a range or a list; [] for none."""
    n = compose.row_item(line)
    return [n] if n is not None else _numbers(_parts(line)[0])


def _on(ln: str, items: dict[int, str]) -> list[int]:
    """The requests of this section a finding row sits on ([] for none): its
    claim's; else the one request holding its quotation; else the one number
    its detail names."""
    ns = row_items(ln)
    detail = _parts(ln)[1]
    if not ns:
        q = quote_tail.anchor(_flat(detail))
        hits = [k for k, t in items.items() if q and q in _flat(t)]
        ns = hits if len(hits) == 1 else []
    if not ns:
        once = _numbers(detail)
        ns = once if len(once) == 1 else []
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


def served_requests(served: Mapping[str, Any] | None) -> dict[int, str]:
    """A response unit's served requests by number (``served.review_map``), or {}."""
    out: dict[int, str] = {}
    for k, v in ((served or {}).get("requests") or {}).items():
        try:
            out[int(k)] = _flat(str(v))
        except (TypeError, ValueError):
            continue
    return out


__all__ = ["merge", "prompt", "repair", "returned", "row_items", "scope", "served_requests", "split"]
