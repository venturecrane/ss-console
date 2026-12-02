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

A section with a finding on its text outside any request (the definitions,
the preamble) is repaired whole, as before.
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


def _lines_on(lines: str, items: dict[int, str]) -> dict[int, list[str]] | None:
    """Each finding line of a section by the request it is on, or None when a
    line names no request this section carries (a missing one aside)."""
    on: dict[int, list[str]] = {}
    for ln in lines.splitlines():
        if not compose.FINDING.search(ln):
            continue
        n = compose.row_item(ln)
        if n is None:
            m = compose.FINDING.search(ln)
            q = quote_tail.anchor(_flat(ln[m.end() :])) if m else ""
            hits = [k for k, t in items.items() if q and q in _flat(t)]
            n = hits[0] if len(hits) == 1 else None
        if n is None:
            return None
        if n not in items and compose.row_verdict(ln) != MISSING:
            return None
        on.setdefault(n, []).append(ln.strip())
    return on or None


def scope(flagged: list[tuple[str, str, str]]) -> dict[str, dict[int, list[str]]] | None:
    """For each flagged section, its findings by request; None unless every
    flagged section is a requests section whose findings all sit on requests,
    and no request number is flagged in two sections (the reply is merged by
    number)."""
    out: dict[str, dict[int, list[str]]] = {}
    seen: set[int] = set()
    for head, body, lines in flagged:
        _pre, items = compose.split_items(body)
        on = _lines_on(lines, items) if items else None
        if on is None or seen & set(on):
            return None
        seen |= set(on)
        out[head] = on
    return out


def prompt(
    flagged: list[tuple[str, str, str]], by: dict[str, dict[int, list[str]]], served: Mapping[int, str]
) -> str | None:
    """The user turn of an item repair; None when a missing request has no
    served text to hand over."""
    parts = []
    for head, body, _lines in flagged:
        items = compose.split_items(body)[1]
        for n, lines in by[head].items():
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


def repair(dr: Drafter, draft: str, flagged: list[tuple[str, str, str]], digest_part: str, version: int) -> str | None:
    """The item repair of ``draft`` (``draft-v<version>``), or None when its
    findings do not all sit on requests (the caller repairs whole sections)."""
    by = scope(flagged)
    if by is None:
        return None
    served: Mapping[int, str] = getattr(dr, "served_requests", None) or {}
    user = prompt(flagged, by, served)
    if user is None:
        return None
    user += f"\n\n---\n\n## THE RECORD DIGEST (the documents the findings cite)\n\n{digest_part}"
    system = dr.compose_system() + "\n\n---\n\n" + dr.firm.prompt(dr.cls, "repair")
    r: Any = dr._call("repair", system, user, f"irepair-{version}-{sha(user)[:8]}")
    got = {n: t for n, t in returned(r.text).items() if any(n in on for on in by.values())}
    return merge(draft, by, got)


def served_requests(served: Mapping[str, Any] | None) -> dict[int, str]:
    """A response unit's served requests by number (``served.review_map``), or {}."""
    out: dict[int, str] = {}
    for k, v in ((served or {}).get("requests") or {}).items():
        try:
            out[int(k)] = _flat(str(v))
        except (TypeError, ValueError):
            continue
    return out


__all__ = ["merge", "prompt", "repair", "returned", "scope", "served_requests"]
