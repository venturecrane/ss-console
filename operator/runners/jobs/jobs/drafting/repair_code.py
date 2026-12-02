"""What code repairs in a response, and which audit rows code settles, before
any model repair is paid for.

A response restates each served request word for word and answers it once
(``review.response_findings`` checks both in code before filing). Two of the
audit's verdicts are about exactly that: NOT_VERBATIM (a restatement that is
not the served text) and MISSING_ITEM (a served request with no response).
Until 2026-12-02 both went to the model as repairs and, when a repair did not
clear them, held the job (``repair_budget``) although code holds the served
text and can count the responses itself. Now, for a response unit whose
served requests code read (``served.review_map``):

* ``restore``: a restated request that differs from its served text only in
  spacing, punctuation or letter case is set back to the served text by code.
  A restatement with a word added, dropped or changed is never rewritten
  (2026-12-02 review: a dropped "not" set back would flip what the response
  admits): it stays a NOT_VERBATIM finding, and the item repair is handed the
  served text with the response under it (``repair_items``).
* ``settle``: a NOT_VERBATIM row on a request whose restatement IS the served
  text, and a MISSING_ITEM row on a request whose response heading has text
  under it, are marked settled by code (``SETTLED``, not a finding verdict) in
  the audit file; the model's opinion on a question code answers exactly is
  not a defect. A heading with nothing under it is not a response.

A response heading numbered differently from the request above it is never
renumbered by code: the answer under it may be the other request's. The
asked numbers check (``asked``) reports the gap and the review holds a
duplicate.

A form interrogatory set (dotted numbers, answered in code by ``forms/``) and
a unit with no served text are left as they were.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Mapping

from . import compose, review

#: The verdict an audit row settled by code carries: never a finding verdict
#: (``compose.FINDING``), so no count, repair or ending reads it.
SETTLED = "SETTLED_BY_CODE"
CODE_KINDS = ("NOT_VERBATIM", "MISSING_ITEM")
_KINDS = {k: v for k, v in review._RESPONSE_LABELS.items() if k != "form_interrogatories"}


def _fold(s: str) -> str:
    return " ".join(s.split())


def applies(served: Mapping[str, Any] | None) -> bool:
    """A response unit with a served set code can read request by request."""
    return bool(served) and served.get("set_type") in _KINDS and bool(served.get("requests"))  # type: ignore[union-attr]


def _requests(served: Mapping[str, Any]) -> dict[int, str]:
    out: dict[int, str] = {}
    for k, v in (served.get("requests") or {}).items():
        try:
            out[int(k)] = _fold(str(v))
        except (TypeError, ValueError):
            continue
    return out


def _label_re(set_type: str) -> re.Pattern[str]:
    return re.compile(rf"(?i)^[\W_]*(?:{_KINDS[set_type]}){review._NO}\s*(?:\(\s*[a-z0-9]{{1,3}}\s*\))?\s*[:.]?[\s*_]*")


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
        head = review._heading(body) if m is None else None
        if m or head is not None or body.lstrip().startswith("#"):
            cur = resp = None
        if m:
            num = m.group(1)
            cur = {"kind": "request", "n": int(num) if num.isdigit() else None, "start": pos + m.end(), "end": 0}
            cur["end"] = pos + len(body)
            out.append(cur)
        elif head is not None:
            hm = review._RESPONSE_HEAD.match(body)
            n = hm.group("n") if hm else ""
            span = (pos + hm.start("n"), pos + hm.end("n")) if hm else (pos, pos)
            # A heading line carries no answer (``review._RESPONSE_HEAD`` ends at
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


def _norm(s: str) -> str:
    """Words only: case, punctuation and spacing gone."""
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


_TOKEN = re.compile(r"(\S+)(\s*)")


def _patch(region: str, want: str) -> str:
    """``region`` made word for word ``want``, keeping its own line breaks and
    spacing around every word that stays (a restatement in subparts keeps its
    lines)."""
    lead = region[: len(region) - len(region.lstrip())]
    toks = _TOKEN.findall(region.lstrip())
    words, new = [w for w, _sp in toks], want.split()
    out: list[str] = []
    ops = difflib.SequenceMatcher(None, words, new, autojunk=False).get_opcodes()
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            out += [w + sp for w, sp in toks[i1:i2]]
        elif j2 > j1:
            sp = toks[i2 - 1][1] if i2 > i1 else " "
            out.append(" ".join(new[j1:j2]) + (sp or " "))
    return lead + "".join(out).rstrip()


def restore(doc: str, served: Mapping[str, Any] | None) -> tuple[str, list[int]]:
    """``doc`` with each restatement that differs from its served text only in
    spacing, punctuation or case set back to it; the request numbers set back."""
    if not applies(served):
        return doc, []
    want = _requests(served)  # type: ignore[arg-type]
    fixed: list[int] = []
    for r in reversed([x for x in scan(doc, served["set_type"]) if x["kind"] == "request"]):  # type: ignore[index]
        n = r["n"]
        text = _fold(doc[r["start"] : r["end"]])
        if n not in want or text == want[n] or not text or _norm(text) != _norm(want[n]):
            continue
        doc = doc[: r["start"]] + _patch(doc[r["start"] : r["end"]], want[n]) + doc[r["end"] :]
        fixed.append(n)
    return doc, sorted(fixed)


def _verbatim(doc: str, served: Mapping[str, Any]) -> tuple[dict[int, bool], set[int], bool]:
    """(request number -> restated as served, the numbers with a response,
    whether the document restates its requests at all)."""
    want = _requests(served)
    marks = scan(doc, served["set_type"])
    same: dict[int, bool] = {}
    for r in marks:
        if r["kind"] == "request" and r["n"] is not None:
            same[r["n"]] = same.get(r["n"], True) and want.get(r["n"]) == _fold(doc[r["start"] : r["end"]])
    return same, set(answered(doc, served["set_type"])), bool(same)


def restated_off(doc: str, served: Mapping[str, Any] | None) -> list[int]:
    """The served numbers ``doc`` restates in other words than the served text
    (case, spacing and punctuation aside: ``restore`` has set those back)."""
    if not applies(served):
        return []
    want = _requests(served)  # type: ignore[arg-type]
    same = _verbatim(doc, served)[0]  # type: ignore[arg-type]
    return sorted(n for n, ok in same.items() if n in want and not ok)


def _settled(n: int | None, kind: str, facts: tuple[dict[int, bool], set[int], bool], want: set[int]) -> bool:
    same, answered, restates = facts
    if kind == "NOT_VERBATIM":
        if n is None:
            return restates and all(same.get(k) for k in want)
        return bool(same.get(n))
    if n is None:
        return want <= answered
    return n in answered and (not restates or n in same)


def settle(audit_md: str, doc: str, served: Mapping[str, Any] | None) -> tuple[str, list[tuple[str, int | None]]]:
    """``audit_md`` with each NOT_VERBATIM or MISSING_ITEM row that code
    finds untrue of ``doc`` marked ``SETTLED``; what was settled, by kind and
    request number."""
    if not applies(served):
        return audit_md, []
    # An amended set answers only its challenged numbers (``served.review_map``).
    want = {int(x) for x in served.get("numbers") or []} or set(_requests(served))  # type: ignore[union-attr, arg-type]
    facts = _verbatim(doc, served)  # type: ignore[arg-type]
    out, done = [], []
    for ln in audit_md.splitlines(keepends=True):
        kind = compose.row_verdict(ln)
        if kind in CODE_KINDS:
            n = compose.row_item(ln)
            if _settled(n, kind, facts, want):
                m = compose.FINDING.search(ln)
                assert m is not None  # row_verdict found it
                ln = ln[: m.start()] + f"| {SETTLED} ({kind}) |" + ln[m.end() :]
                done.append((kind, n))
        out.append(ln)
    return "".join(out), done


__all__ = ["CODE_KINDS", "SETTLED", "answered", "applies", "restated_off", "restore", "scan", "settle"]
