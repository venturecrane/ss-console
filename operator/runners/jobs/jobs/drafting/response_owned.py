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
    # what code writes the head from (``for_unit``; ``impose`` keeps what it was given)
    cap: dict[str, Any] | None = None  # caption.json
    form: str | None = None  # the firm's title form
    form_state: str = "none"  # response_title.form_state: ok, none, unreadable
    block: list[str] = field(default_factory=list)  # the firm's attorney block
    rec: dict[str, Any] | None = None  # what the last impose wrote (``RECORD``)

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

    def _framed(self, lines: list[str]) -> dict[str, tuple[int, int]]:
        """The line ranges the firm's frame will replace in this draft, by name
        (``firm_frame.FRONT_NAME``, ``CLOSING_NAME``)."""
        if self.frame is None:
            return {}
        doc = "\n".join(lines)
        _d, said = firm_frame.apply(doc, self.frame, {**firm_frame.draft_values(doc, "", ""), **self.values},
                                    self.variant)  # fmt: skip
        where = firm_frame.regions(lines)
        if where is None:
            return {}
        out = {}
        for name, span in ((firm_frame.FRONT_NAME, where.front), (firm_frame.CLOSING_NAME, where.closing)):
            if any(s.startswith(f"the {name} is") for s in said) and span[1] > span[0]:
                out[name] = span
        return out

    def owned_head(self, lines: list[str]) -> set[int]:
        """The head lines code wrote this time, per ``rec`` (WHY 2026-11-30
        review: a title or caption line code left as drafted stays under the
        audit and can be repaired; only what code wrote is left out)."""
        rec, cut, out = self.rec or {}, self.head_end(lines), set()
        at = next((i for i in range(cut) if _ATTORNEYS_FOR.match(_plain(lines[i]))), None)
        if rec.get("attorney_block") and at is not None:
            out |= set(range(at))
        ids, cap = rec.get("identification") or [], rec.get("caption") or []
        for i in range(cut):
            if response_title.id_key(lines[i]) in ids or response_title.caption_row_owned(lines[i], cap):
                out.add(i)
        court = response_title.court_line(lines, cut) if "court_name" in cap else None
        title = response_title.title_line(lines, cut) if rec.get("title") == "set" else None
        return out | {i for i in (court, title) if i is not None}

    # ---- the views ---------------------------------------------------------------------
    def _view(self, doc: str, keep_request: bool) -> str:
        body, sep, notes = doc.partition("=== ATTORNEY NOTES ===")
        lines = body.splitlines()
        drop = self.owned_head(lines)
        for a, b in self._framed(lines).values():
            drop |= set(range(a, b))
        repl: dict[int, list[str]] = {}
        for i, j, _n, _inline in self.restated(lines):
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
    def put_requests(self, lines: list[str], given: dict[int, str]) -> tuple[list[str], list[int]]:
        """Each restated request's text set to ``given[number]``; the numbers changed."""
        changed: list[int] = []
        for i, j, n, inline in reversed(self.restated(lines)):
            want = given.get(n)
            if want is None:
                continue
            have = " ".join(" ".join([inline, *lines[i + 1 : j]]).split())
            if have == " ".join(want.split()):
                continue
            label = lines[i][: self._req().match(lines[i]).end()].rstrip()  # type: ignore[union-attr]
            lines[i:j] = [label, "", want, ""]
            changed.append(n)
        return lines, sorted(changed)

    def transplant(self, before: str, after: str) -> str:
        """``after`` with every code region as it is in ``before``: the restated
        requests by number, the frame's regions by name, and the head written
        again by code line by line (never a block of lines copied across, so a
        repair that moved or dropped the identification block cannot leave two
        heads)."""
        bbody = before.partition("=== ATTORNEY NOTES ===")[0].splitlines()
        abody, sep, notes = after.partition("=== ATTORNEY NOTES ===")
        lines = abody.splitlines()
        given = {n: "\n".join([x for x in [inl] if x.strip()] + bbody[i + 1 : j]).strip("\n")
                 for i, j, n, inl in self.restated(bbody)}  # fmt: skip
        lines, _ = self.put_requests(lines, given)
        was, now = self._framed(bbody), self._framed(lines)
        for name, (a, b) in sorted(now.items(), key=lambda kv: kv[1], reverse=True):  # the later first
            if name in was:
                lines[a:b] = bbody[was[name][0] : was[name][1]]
        out = "\n".join(lines).rstrip("\n") + "\n" + ("\n" + sep + notes if sep else "")
        return self.impose(out, self.cap, self.form, self.block)[0] if self.rec is not None else out

    def impose(self, doc: str, cap: dict[str, Any] | None, form: str | None, block: list[str]) -> tuple[str, dict]:
        """``doc`` with the head and the restated requests written by code, and
        what was set or left (``RECORD``, also kept as ``rec``)."""
        self.cap, self.form, self.block = cap, form, list(block)
        body, sep, notes = doc.partition("=== ATTORNEY NOTES ===")
        lines = body.splitlines()
        lines, requests = self.put_requests(lines, served_mod.numbered(self.served.request_text))
        rec: dict[str, Any] = {"requests_restated": requests}
        rec["attorney_block"] = _put_block(lines, self.head_end(lines), block)
        cut = self.head_end(lines)  # after the block: it may change the line count
        rec["caption"] = response_title.put_caption(lines, cut, (cap or {}).get("fields") or {})
        rec["identification"] = _ids(lines, cut, self.served)
        new = response_title.title(form, self.served) if form else None
        if form:
            rec["title"] = "set" if new and response_title.put_title(lines, cut, new) else "left"
        else:
            rec["title"] = "unreadable" if self.form_state == "unreadable" else "no_form"
        self.rec = rec
        out = "\n".join(lines).rstrip("\n") + "\n"
        return out + ("\n" + sep + notes if sep else ""), rec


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
    if [_plain(lines[i]) for i in above] != [_plain(x) for x in block]:
        lines[:at] = [*block]
    return True  # the lines above "Attorneys for" are the firm's authored block


def served_of(run: Any, unit: Any) -> Any:
    """The unit's served set, or None (not a served-plan unit)."""
    plan = run._state().get("units") or []
    p = next((x for x in plan if x.get("key") == unit.key and isinstance(x.get("served"), int)), None)
    if p is None:
        return None
    from .forms import lane_hook

    return served_mod.frozen(run.data, run.job.job_dir, lane_hook.by_operator(run.firm.data))[p["served"]]


def for_unit(run: Any, unit: Any) -> Owned | None:
    """A discovery response unit's regions, or None for anything else."""
    if run.cls != "discovery_response" or not unit.key:
        return None
    s = served_of(run, unit)
    if s is None or s.set_type not in _RESPONSE_LABELS or s.set_type not in response_title.KINDS:
        return None
    from . import library_pick

    frame = firm_frame.read(library_pick.pick_base(run).styles)
    lines = run._block_lines()
    cp, rp = Path(run.data) / "caption.json", Path(unit.data) / RECORD
    state, form = response_title.form_state(run.firm.skeleton(run.cls))
    return Owned(
        s, frame, {"date": run._long_date(), "signer": lines[0] if lines else ""}, unit.variant or "",
        cap=json.loads(cp.read_text(encoding="utf-8")) if cp.is_file() else None, form=form, form_state=state,
        block=list(lines), rec=json.loads(rp.read_text(encoding="utf-8")) if rp.is_file() else None,
    )  # fmt: skip


def impose(run: Any, unit: Any, doc: str, owned: Owned | None = None) -> str:
    """``doc`` with its code regions written (idempotent); the record kept in
    the unit's ``RECORD``. ``doc`` as given for any other unit."""
    owned = owned or for_unit(run, unit)
    if owned is None:
        return doc
    out, rec = owned.impose(doc, owned.cap, owned.form, owned.block)
    _put(Path(unit.data) / RECORD, rec)
    if rec.get("title") == "unreadable":  # SMD paged after the child (response_title.alert_unreadable)
        _put(Path(run.data) / response_title.UNREADABLE_FILE, {"why": "the skeleton names a filed form code cannot read"})
    return out


def _put(p: Path, obj: Any) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(p)


def notes(unit_data: Path) -> list[str]:
    """What the attorney is told about the code regions: a title code did not set."""
    p = Path(unit_data) / RECORD
    rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    note = response_title.NOTES.get(str(rec.get("title") or ""))
    return [note] if note else []


__all__ = ["CONTEXT", "RECORD", "Owned", "for_unit", "impose", "notes", "served_of"]
