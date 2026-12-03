"""Code owns every fixed region of a discovery response; the model owns only
its responses.

WHY (2026-11-30, an arbitration matter). The model composed the whole response
paper from the skeleton (``compose.Drafter.compose``), so the audit and the
repair guard read the firm's own text as the model's claims: the guard refused
a repair that printed the firm's attorney block for "adding" its bar number,
the audit flagged the firm's own phrases, and the title was the served set's
wording, not the firm's filed form. Each of those regions is code's:

* the HEAD, everything above the first item's opening (the attorney block, the
  court or arbitration lines, the caption, the title, the identification
  block): written by ``impose`` from the firm's authored attorney block
  (``caption.json``), the caption (#4268's source), the firm's title form and
  ``served.json`` (``response_title``);
* each RESTATED REQUEST: the served text, verbatim, by its printed number
  (``served.numbered``, so a set numbered from 25 keeps 25 to 49);
* the OPENING and CLOSING, when the firm's frame will replace them at the gate
  (``firm_frame``; only when it will, read from the draft itself).

What reads the draft as the model's words reads only what is left:
``audit_view`` (the model audit: the head and a used frame dropped, each
restated request kept as marked context so a response is read against what it
answers), ``model_only`` (the quotation checks and the repair guard's fact
check: the restated text dropped too), and ``transplant`` (a repair: every
code region put back as it was before, so a repair can never change one and
the guard never reads one). The firm's own sentences quoted inside a response
are still ``audit_accept``'s.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import firm_frame, response_title, served as served_mod
from .review import _RESPONSE_LABELS, _heading
from .sets import _ATTORNEYS_FOR, _plain

RECORD = "fixed-regions.json"
_SECTION = re.compile(r"^#{1,3} ")
CONTEXT = "(the served request, verbatim, restated by code: context, not under audit)"
_TABLE = re.compile(r"^\s*\|")


@dataclass
class Owned:
    """One response unit's code-owned regions: what ``impose`` writes from,
    and the frame the gate will lay (or None)."""

    served: Any  # served.ServedSet
    frame: Any = None  # firm_frame.Frame
    values: dict[str, str] = field(default_factory=dict)  # date and signer, for the frame's marks
    variant: str = ""

    # ---- where things are -------------------------------------------------------------
    def _req(self) -> re.Pattern[str]:
        label = _RESPONSE_LABELS[self.served.set_type]
        return re.compile(rf"(?i)^[\W_]*(?:{label})\s+NO\.?\s*(\d+)\s*[:.]?[\s*_]*")

    def restated(self, lines: list[str]) -> list[tuple[int, int, int, str]]:
        """Each restated request as (label line, end line exclusive, number,
        the text after the label on its own line)."""
        req, out = self._req(), []
        i = 0
        while i < len(lines):
            m = req.match(lines[i])
            if not m or _heading(lines[i]) is not None:
                i += 1
                continue
            j = i + 1
            while j < len(lines) and not (
                _heading(lines[j]) is not None
                or req.match(lines[j])
                or _SECTION.match(lines[j])
                or firm_frame.CLOSING_START.match(lines[j].strip("*_ "))
            ):
                j += 1
            out.append((i, j, int(m.group(1)), lines[i][m.end() :]))
            i = j
        return out

    def head_end(self, lines: list[str]) -> int:
        """The line the head ends before: just after the identification block,
        else the first section heading; never past the first restated request."""
        _v, last = firm_frame.identification(lines)
        first_item = next(iter(self.restated(lines)), (len(lines),))[0]
        if last >= 0:
            return min(last + 1, first_item)
        heads = [i for i, ln in enumerate(lines) if _SECTION.match(ln)]
        return min(heads[0], first_item) if heads and heads[0] < first_item else 0

    def _framed(self, lines: list[str]) -> list[tuple[int, int]]:
        """The line ranges the firm's frame will replace in this draft."""
        if self.frame is None:
            return []
        doc = "\n".join(lines)
        _d, said = firm_frame.apply(doc, self.frame, {**firm_frame.draft_values(doc, "", ""), **self.values},
                                    self.variant)  # fmt: skip
        where = firm_frame.regions(lines)
        if where is None:
            return []
        out = []
        for name, span in ((firm_frame.FRONT_NAME, where.front), (firm_frame.CLOSING_NAME, where.closing)):
            if any(s.startswith(f"the {name} is") for s in said) and span[1] > span[0]:
                out.append(span)
        return out

    # ---- the views ---------------------------------------------------------------------
    def _view(self, doc: str, keep_request: bool) -> str:
        body, sep, notes = doc.partition("=== ATTORNEY NOTES ===")
        lines = body.splitlines()
        drop = set(range(self.head_end(lines)))
        for a, b in self._framed(lines):
            drop |= set(range(a, b))
        repl: dict[int, list[str]] = {}
        want = self.want()
        for i, j, n, _inline in self.restated(lines):
            if not _same(_text(lines, i, j, _inline), want.get(n)):
                continue  # not the served text: the drafter's words, read like any other
            label = lines[i][: self._req().match(lines[i]).end()].rstrip()  # type: ignore[union-attr]
            text = [x for x in [_inline, *lines[i + 1 : j]] if x.strip()]
            repl[i] = [label, "", *(([CONTEXT, *text, ""]) if keep_request else [])]
            drop |= set(range(i + 1, j))
        out: list[str] = []
        for k, ln in enumerate(lines):
            if k in repl:
                out += repl[k]
            elif k not in drop:
                out.append(ln)
        return "\n".join(out).strip("\n") + "\n" + ("\n" + sep + notes if sep else "")

    def audit_view(self, doc: str) -> str:
        return self._view(doc, keep_request=True)

    def model_only(self, doc: str) -> str:
        return self._view(doc, keep_request=False)

    # ---- writing the regions -------------------------------------------------------------
    def want(self) -> dict[int, str]:
        """The served requests by printed number (``served.numbered``)."""
        return served_mod.numbered(self.served.request_text)

    def put_requests(self, lines: list[str], given: dict[int, str], near: bool = False) -> tuple[list[str], list[int]]:
        """Each restated request's text set to ``given[number]``; the numbers changed.
        ``near``: only a restatement whose words ARE the served words, differing in
        case, spacing or punctuation alone (:func:`_near`, the quality check's own
        rule, ``repair_code.restore``). A word added, dropped or changed is left as
        drafted, so the audit flags it and the set holds: the response under it
        answered what was restated (2026-12-02 review: "Admit that you were NOT
        wearing a seatbelt" restated without NOT and answered "Admit"; set back,
        the filed paper admits the opposite)."""
        changed: list[int] = []
        for i, j, n, inline in reversed(self.restated(lines)):
            want = given.get(n)
            if want is None:
                continue
            have = _text(lines, i, j, inline)
            if _same(have, want) or (near and not _near(have, want)):
                continue
            label = lines[i][: self._req().match(lines[i]).end()].rstrip()  # type: ignore[union-attr]
            lines[i:j] = [label, "", want, ""]
            changed.append(n)
        return lines, sorted(changed)

    def _given(self, bbody: list[str]) -> dict[int, str]:
        """The restated requests of ``bbody`` that are the served text, by number."""
        want = self.want()
        return {n: "\n".join([x for x in [inl] if x.strip()] + bbody[i + 1 : j]).strip("\n")
                for i, j, n, inl in self.restated(bbody) if _same(_text(bbody, i, j, inl), want.get(n))}  # fmt: skip

    def reworded(self, given: dict[int, str], lines: list[str]) -> list[int]:
        """The numbers whose restatement a repair changed beyond case, spacing or
        punctuation from the served text ``given``. Such a repair is refused whole,
        never written over: the answer under it may answer the changed words
        (2026-12-02 review: No. 25 verbatim and answered "Deny"; the repair drops
        NOT and answers "Admit"; set back, the filed paper admits the opposite).
        A verbatim restatement the repair deleted or renumbered counts too: code
        could not set it back, and the answer would sit under no request or the wrong one."""
        have = {n: _text(lines, i, j, inl) for i, j, n, inl in self.restated(lines)}
        return sorted(n for n in given if n not in have or not _near(have[n], given[n]))

    def transplant(self, before: str, after: str) -> str:
        """``after`` with every code region as it is in ``before``; ``before`` itself
        (the repair refused) when the repair changed the words of a request code
        restated verbatim (:meth:`reworded`)."""
        bbody = before.partition("=== ATTORNEY NOTES ===")[0].splitlines()
        abody, sep, notes = after.partition("=== ATTORNEY NOTES ===")
        lines = abody.splitlines()
        given = self._given(bbody)
        if self.reworded(given, lines):
            return before
        lines, _ = self.put_requests(lines, given)
        # the frame's regions, the later first
        for (a, b), (c, d) in sorted(zip(self._framed(lines), self._framed(bbody)), reverse=True):
            lines[a:b] = bbody[c:d]
        # the head
        lines[: self.head_end(lines)] = bbody[: self.head_end(bbody)]
        return "\n".join(lines).rstrip("\n") + "\n" + ("\n" + sep + notes if sep else "")

    def impose(self, doc: str, cap: dict[str, Any] | None, form: str | None, block: list[str]) -> tuple[str, dict]:
        """``doc`` with the head and the restated requests written by code, and
        what was set or left (``RECORD``)."""
        body, sep, notes = doc.partition("=== ATTORNEY NOTES ===")
        lines = body.splitlines()
        lines, requests = self.put_requests(lines, self.want(), near=True)
        rec: dict[str, Any] = {"requests_restated": requests}
        rec["attorney_block"] = _put_block(lines, self.head_end(lines), block)
        cut = self.head_end(lines)  # after the block: it may change the line count
        rec["caption"] = response_title.put_caption(lines, cut, (cap or {}).get("fields") or {})
        cut = self.head_end(lines)  # a title kept below the case number adds a row
        rec["identification"] = _ids(lines, cut, self.served)
        new = response_title.title(form, self.served) if form else None
        cut = self.head_end(lines)  # a repeated identification row dropped moves the end
        rec["title"] = "no_form" if not form else ("set" if new and response_title.put_title(lines, cut, new) else
                                                   "left")  # fmt: skip
        out = "\n".join(lines).rstrip("\n") + "\n"
        return out + ("\n" + sep + notes if sep else ""), rec


def _text(lines: list[str], i: int, j: int, inline: str) -> str:
    return " ".join(" ".join([inline, *lines[i + 1 : j]]).split())


def _same(have: str, want: str | None) -> bool:
    return want is not None and have.strip("*_ ") == " ".join(want.split())


def _words(s: str) -> str:
    """Words only: case, punctuation and spacing gone (``repair_code._norm``)."""
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def _near(have: str, want: str) -> bool:
    """The same words in the same order: only case, spacing or punctuation differ."""
    return bool(_words(want)) and _words(have) == _words(want)


def _ids(lines: list[str], cut: int, served: Any) -> list[str]:
    head = lines[:cut]
    done = response_title.put_identification(head, served)
    lines[:cut] = head
    return done


def _put_block(lines: list[str], cut: int, block: list[str]) -> bool:
    """The firm's authored attorney block for the lines above the "Attorneys
    for" line at the top of the head (no court needed: an arbitration has none)."""
    at = next((i for i in range(cut) if _ATTORNEYS_FOR.match(_plain(lines[i]))), None)
    if not block or at is None:
        return False
    above = [i for i in range(at) if lines[i].strip()]
    if any(_TABLE.match(lines[i]) or _SECTION.match(lines[i]) for i in above):
        return False
    if [_plain(lines[i]) for i in above] == [_plain(x) for x in block]:
        return False
    lines[:at] = [*block]
    return True


def served_of(run: Any, unit: Any) -> Any:
    """The unit's served set, or None (not a served-plan unit)."""
    plan = run._state().get("units") or []
    p = next((x for x in plan if x.get("key") == unit.key and isinstance(x.get("served"), int)), None)
    if p is None:
        return None
    from .forms import lane_hook

    return served_mod.frozen(run.data, run.job.job_dir, lane_hook.by_operator(run.firm.data))[p["served"]]


def _json(data: Any, name: str) -> dict[str, Any]:
    p = Path(data) / name
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        doc = {}
    return doc if isinstance(doc, dict) else {}


def parties_of(run: Any, s: Any) -> Any:
    """The served set with both party lines whole (``response_title.with_parties``,
    from its own identification block and ``caption.json``); a side still empty,
    or a title the firm's form cannot word from these lines, stops the unit
    before anything is paid: code writes the identification block, the title
    and the caption from them, and never leaves the model's."""
    from .outcome import DraftingFailed

    whole = response_title.with_parties(s, _json(run.data, "caption.json"), _json(run.data, "facts.json"))
    gone = [k.replace("_", " ") for k in ("responding_party", "propounding_party") if not getattr(whole, k)]
    if gone:
        raise DraftingFailed(
            f"served_invalid: {s.label} names no {' and no '.join(gone)}, and neither its own identification "
            "block nor the caption names one; SMD names the party in served.json"
        )
    form = response_title.title_form(run.firm.skeleton(run.cls))
    lacks = response_title.missing(form, whole) if form else []
    if lacks:
        raise DraftingFailed(
            f"served_invalid: {s.label} gives no {' and no '.join(lacks)} for the firm's title, so the caption "
            "would print none; SMD names it in served.json"
        )
    return whole


def before_spend(run: Any) -> None:
    """Every discovery response unit's parties and title (``parties_of``), before
    anything is drafted: a set that would stop at its own draft stops the job here."""
    if run.cls != "discovery_response":
        return
    for u in run.units():
        s = served_of(run, u) if u.key else None
        if s is not None and s.set_type in _RESPONSE_LABELS and s.set_type in response_title.KINDS:
            parties_of(run, s)


def for_unit(run: Any, unit: Any) -> Owned | None:
    """A discovery response unit's regions, or None for anything else."""
    if run.cls != "discovery_response" or not unit.key:
        return None
    s = served_of(run, unit)
    if s is None or s.set_type not in _RESPONSE_LABELS or s.set_type not in response_title.KINDS:
        return None
    s = parties_of(run, s)
    from . import library_pick

    frame = firm_frame.read(library_pick.pick_base(run).styles)
    lines = run._block_lines()
    return Owned(s, frame, {"date": run._long_date(), "signer": lines[0] if lines else ""}, unit.variant or "")


def impose(run: Any, unit: Any, doc: str, owned: Owned | None = None) -> str:
    """``doc`` with its code regions written (idempotent); the record kept in
    the unit's ``RECORD``. ``doc`` as given for any other unit."""
    owned = owned or for_unit(run, unit)
    if owned is None:
        return doc
    cp = Path(run.data) / "caption.json"
    cap = json.loads(cp.read_text(encoding="utf-8")) if cp.is_file() else None
    form = response_title.title_form(run.firm.skeleton(run.cls))
    out, rec = owned.impose(doc, cap, form, run._block_lines())
    tmp = Path(unit.data) / f".{RECORD}.tmp"
    tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    tmp.replace(Path(unit.data) / RECORD)
    return out


def notes(unit_data: Path) -> list[str]:
    """What the attorney is told about the code regions: only a title left as drafted."""
    p = Path(unit_data) / RECORD
    rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return [response_title.NO_FORM_NOTE] if rec.get("title") == "no_form" else []


__all__ = ["CONTEXT", "RECORD", "Owned", "before_spend", "for_unit", "impose", "notes", "served_of"]
