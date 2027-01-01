"""Which served requests a response document answers, read by code.

A response restates each served request and answers it once, so code finds each
restated request and each response by its heading (``scan``), and a request is
answered when its response heading has text under it (``answered``). ``asked``
counts those against what the served set asks.

A response heading numbered differently from the request above it is never read
as that request's: the answer under it may be the other request's. ``asked``
reports the gap, and a duplicate reads as one answer.

A form interrogatory set (dotted numbers) is read by ``forms`` instead.
"""

from __future__ import annotations

import re
from typing import Any

from . import response_headings

_KINDS = {k: v for k, v in response_headings.RESPONSE_LABELS.items() if k != "form_interrogatories"}


def _label_re(set_type: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?i)^[\W_]*(?:{_KINDS[set_type]}){response_headings.NO}\s*(?:\(\s*[a-z0-9]{{1,3}}\s*\))?\s*[:.]?[\s*_]*"
    )


def scan(doc: str, set_type: str) -> list[dict[str, Any]]:
    """Every restated request and response heading, in document order:
    ``{"kind": "request"|"response", "n": int|None, "start", "end"}`` where a
    request's span is its restated text (after the label, to the next
    heading) and a response's is its heading line's number."""
    label = _label_re(set_type)
    out: list[dict[str, Any]] = []
    pos, cur, resp = 0, None, None
    for ln in doc.splitlines(keepends=True):
        body = ln.rstrip("\r\n")
        m = label.match(body)
        head = response_headings.heading(body) if m is None else None
        if m or head is not None or body.lstrip().startswith("#"):
            cur = resp = None
        if m:
            num = m.group(1)
            cur = {"kind": "request", "n": int(num) if num.isdigit() else None, "start": pos + m.end(), "end": 0}
            cur["end"] = pos + len(body)
            out.append(cur)
        elif head is not None:
            hm = response_headings.RESPONSE_HEAD.match(body)
            n = hm.group("n") if hm else ""
            span = (pos + hm.start("n"), pos + hm.end("n")) if hm else (pos, pos)
            # A heading line carries no answer (``response_headings.RESPONSE_HEAD`` ends at
            # the line's end): the response is the text under it, if any.
            resp = {"kind": "response", "n": int(n) if n.isdigit() else None, "start": span[0], "end": span[1]}
            resp["text"] = False
            out.append(resp)
        elif cur is not None and body.strip():
            cur["end"] = pos + len(body)
        elif resp is not None and re.search(r"[A-Za-z0-9]", body):
            resp["text"] = True
        pos += len(ln)
    return out


def answered(doc: str, set_type: str) -> list[int]:
    """The request numbers ``doc`` answers, in document order: each response
    heading with text under it, by its own number or, bare ("RESPONSE:"), the
    number of the request restated above it. A heading with nothing under it
    answers nothing (2026-12-02 review)."""
    out: list[int] = []
    last: int | None = None
    for r in scan(doc, set_type):
        if r["kind"] == "request":
            last = r["n"]
        elif r.get("text"):
            n = r["n"] if r["n"] is not None else last
            if n is not None:
                out.append(n)
    return out


__all__ = ["answered", "scan"]
