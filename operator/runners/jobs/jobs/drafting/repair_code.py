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

* ``restore``: a restated request that differs from its served text in a few
  words only (spacing, a dropped word, OCR noise: at least ``CLOSE`` alike and
  more like its own served request than any other) is set back to the served
  text by code. A restatement that reads like ANOTHER request, or like none,
  is never rewritten: the response under it may answer something else, and
  that is a defect for the drafter, not for code.
* ``align``: a response heading numbered differently from the request
  restated just above it takes that request's number (the restatement, set to
  the served text, says which request the response answers).
* ``settle``: a NOT_VERBATIM row on a request whose restatement IS the served
  text, and a MISSING_ITEM row on a request that has its response, are marked
  settled by code (``SETTLED``, not a finding verdict) in the audit file; the
  model's opinion on a question code answers exactly is not a defect.

A form interrogatory set (dotted numbers, answered in code by ``forms/``) and
a unit with no served text are left as they were.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Mapping

from . import compose, review

#: How alike (difflib ratio, whitespace folded) a restatement must be to its
#: own served request for code to set it back to the served text.
CLOSE = 0.85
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
    pos, cur = 0, None
    for ln in doc.splitlines(keepends=True):
        body = ln.rstrip("\r\n")
        m = label.match(body)
        head = review._heading(body) if m is None else None
        if m or head is not None or body.lstrip().startswith("#"):
            cur = None
        if m:
            num = m.group(1)
            cur = {"kind": "request", "n": int(num) if num.isdigit() else None, "start": pos + m.end(), "end": 0}
            cur["end"] = pos + len(body)
            out.append(cur)
        elif head is not None:
            hm = review._RESPONSE_HEAD.match(body)
            n = hm.group("n") if hm else ""
            span = (pos + hm.start("n"), pos + hm.end("n")) if hm else (pos, pos)
            out.append({"kind": "response", "n": int(n) if n.isdigit() else None, "start": span[0], "end": span[1]})
        elif cur is not None and body.strip():
            cur["end"] = pos + len(body)
        pos += len(ln)
    return out


def _best(text: str, n: int, want: dict[int, str]) -> bool:
    """``text`` is at least ``CLOSE`` like request ``n`` and like no other more."""
    own = difflib.SequenceMatcher(None, text, want[n], autojunk=False).ratio()
    if own < CLOSE:
        return False
    for k, t in want.items():
        sm = difflib.SequenceMatcher(None, text, t, autojunk=False)
        if k != n and sm.quick_ratio() > own and sm.ratio() > own:
            return False
    return True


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
    """``doc`` with each restatement that drifted a little set back to its
    served text; the request numbers set back."""
    if not applies(served):
        return doc, []
    want = _requests(served)  # type: ignore[arg-type]
    fixed: list[int] = []
    for r in reversed([x for x in scan(doc, served["set_type"]) if x["kind"] == "request"]):  # type: ignore[index]
        n = r["n"]
        text = _fold(doc[r["start"] : r["end"]])
        if n not in want or text == want[n] or not text or not _best(text, n, want):
            continue
        doc = doc[: r["start"]] + _patch(doc[r["start"] : r["end"]], want[n]) + doc[r["end"] :]
        fixed.append(n)
    return doc, sorted(fixed)


def align(doc: str, served: Mapping[str, Any] | None) -> tuple[str, list[int]]:
    """``doc`` with each response heading numbered as the request restated
    right above it, when that restatement is the served text."""
    if not applies(served):
        return doc, []
    want = _requests(served)  # type: ignore[arg-type]
    marks = scan(doc, served["set_type"])  # type: ignore[index]
    edits: list[tuple[int, int, int]] = []
    for prev, r in zip([None, *marks], marks):
        if r["kind"] != "response" or prev is None or prev["kind"] != "request" or r["n"] is None:
            continue
        n = prev["n"]
        if n is None or n == r["n"] or want.get(n) != _fold(doc[prev["start"] : prev["end"]]):
            continue
        edits.append((r["start"], r["end"], n))
    for start, end, n in reversed(edits):
        doc = doc[:start] + str(n) + doc[end:]
    return doc, sorted(n for _s, _e, n in edits)


def _verbatim(doc: str, served: Mapping[str, Any]) -> tuple[dict[int, bool], set[int], bool]:
    """(request number -> restated as served, the numbers with a response,
    whether the document restates its requests at all)."""
    want = _requests(served)
    marks = scan(doc, served["set_type"])
    same: dict[int, bool] = {}
    for r in marks:
        if r["kind"] == "request" and r["n"] is not None:
            same[r["n"]] = same.get(r["n"], True) and want.get(r["n"]) == _fold(doc[r["start"] : r["end"]])
    answered: set[int] = set()
    last: int | None = None
    for r in marks:
        if r["kind"] == "request":
            last = r["n"]
        elif r["kind"] == "response":
            n = r["n"] if r["n"] is not None else last
            if n is not None:
                answered.add(n)
    return same, answered, bool(same)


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


__all__ = ["CLOSE", "CODE_KINDS", "SETTLED", "align", "applies", "restore", "scan", "settle"]
