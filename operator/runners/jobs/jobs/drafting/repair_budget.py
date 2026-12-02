"""Code owns a served set's repair budget, and what happens when it runs out.

WHY (2026-11-05). A District discovery set's repairs looped, each round paid,
until the set failed ``audit_unrepaired`` and SMD stopped it by hand. The
rounds had a ceiling and no price, and running out had one ending, a failure
somebody had to notice. Now:

* **The budget.** A fixed number of repair rounds and a dollar cap per job,
  from the firm's ``budget`` section (``repair_rounds``, ``repair_cap_usd``),
  with defaults (``DEFAULT_ROUNDS``; a quarter of ``per_job_cap_usd``). The
  dollars are what the job's own usage ledger priced between the first audit
  of each set and the end of its repairs, summed over the job's sets
  (``repair-budget.json``). Checked before every round: a round already
  started finishes, so the cap is overrun by at most one round.
* **Running out, in one clear state.** Code decides by the kinds of the
  findings left (``decide``):

  - a kind that changes what a request asks for or states (``HOLD_KINDS``:
    an invented or drifting premise, a misquotation, a wrong figure, a
    response that does not restate or skips the served item) HOLDS the job
    for SMD before anything is filed: ``audit_unrepaired``, failed and
    resumable, which alerts SMD as every drafting failure does;
  - a form defect only (``FILE_KINDS``: a compound request, a term the set
    does not define) FILES what passed: each item's own text and the finding
    go to the attorney notes under a heading code writes
    (``notes.OPEN_ITEMS_HEADING``), and SMD gets one alert
    (``REPAIR_ALERT``) naming the job, the set and the finding kinds.

  A kind this module does not know holds: the safer reading wins. Each kind's
class is ``CLASSES`` (2026-12-02): a WRONG-content kind never leaves, a FORM
kind is one the firm's own finished documents carry. A response's
NOT_VERBATIM and MISSING_ITEM rows are settled by code where code can answer
them exactly (``repair_code``) before this decision; one left here is a
restatement code could not set back, or a response the drafter never wrote.

What a hold names (2026-12-02): every finding kind left with the requests it
sits on ("INVENTED at Nos. 4, 7"), in the job's reason, and the same list
with the section headings in ``audit-refused.json`` in the job's data, on the
seat. A request's words never go in either.

The same ending applies to findings parked because a repair was refused for
adding a fact (``repair_guard``): they are unresolved like any other.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, NoReturn

from .outcome import DraftingFailed
from .repair_guard import FindingId, Guard, kind_of, unit_text

#: The job's shared files (``SPEND``, ``EXHAUSTED``) are read and rewritten by one set at a time.
_LOCK = threading.Lock()

DEFAULT_ROUNDS = 8
#: Without an authored ``repair_cap_usd``, repairs may spend this share of the job's cap.
CAP_SHARE = 0.25
WRONG, FORM = "wrong content", "form"
#: Every finding kind, by what it says about the document.
CLASSES = {
    "DRIFTS": WRONG,  # a premise, a definition or a figure that misstates the file
    "INVENTED": WRONG,  # a fact no source holds
    "ARITHMETIC": WRONG,  # a wrong figure
    "NOT_VERBATIM": WRONG,  # a restatement that is not the served request
    "MISSING_ITEM": WRONG,  # a served request with no response
    "UNASKED": WRONG,  # a response to a number the served set does not ask (``asked``)
    "MECHANICAL": WRONG,  # a quotation the record does not hold, or words after it changed
    "COMPOUND": FORM,  # one request asking more than one thing
    "UNDEFINED": FORM,  # a capitalized term the set does not define
}
HOLD_KINDS = frozenset(k for k, v in CLASSES.items() if v == WRONG)
FILE_KINDS = frozenset(k for k, v in CLASSES.items() if v == FORM)
SPEND = "repair-budget.json"
OPEN = "repair-open.json"
EXHAUSTED = "repair-exhausted.json"
#: Why a set held: each finding left, by kind, request and section (on the seat only).
REFUSED = "audit-refused.json"
#: The most request numbers a reason names per kind (a reason is cut at 500 characters).
REASON_ITEMS = 8
#: ``proof.gate.CODES``: the page SMD gets when a set filed with unresolved items.
REPAIR_ALERT = "repair_unconverged"
#: What the attorney reads for each kind that can be filed unresolved.
KIND_WORDS = {
    "COMPOUND": "asks more than one thing in one request",
    "UNDEFINED": "uses a capitalized term the set's definitions do not define",
}


def decide(kinds: set[str]) -> str:
    """``"file"`` when every kind is a form defect, else ``"hold"``."""
    return "file" if kinds and kinds <= FILE_KINDS else "hold"


def _read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _write(p: Path, obj: Any) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(p)


@dataclass
class Plan:
    """One set's share of its job's repair budget."""

    rounds: int
    cap_usd: float
    spent: Callable[[], float]  # this set's priced calls, now (the job's ledger for a one-document job)
    job_data: Path
    unit_data: Path
    key: str
    label: str
    job_id: str
    #: Any set's priced calls by its key (``finish.Finish.unit_spent``), for the
    #: open windows of the other sets drafting at once; None: ``spent`` for all.
    meter: Callable[[str], float] | None = None
    #: A response unit's served set as the review checks it (``served.review_map``); None otherwise.
    served: dict[str, Any] | None = None

    # ---- the dollars --------------------------------------------------------------------
    def _spend(self) -> dict[str, Any]:
        return _read(self.job_data / SPEND) or {}

    def begin(self) -> None:
        """The first audit is not a repair: the meter starts after it. Once
        per set, so a resume keeps what earlier runs spent."""
        with _LOCK:
            st = self._spend()
            if self.key not in st:
                st[self.key] = {"start": round(self.spent(), 6)}
                _write(self.job_data / SPEND, st)

    def _end(self) -> None:
        with _LOCK:
            st = self._spend()
            row = st.get(self.key) or {}
            if "end" not in row and "start" in row:
                row["end"] = round(self.spent(), 6)
                st[self.key] = row
                _write(self.job_data / SPEND, st)

    def repair_usd(self) -> float:
        """Every set's spend inside its own repair window, summed. A keyed set's
        meter is its own calls (``unit_spent``), so sets drafting at once never
        count each other's spend. A window from a meter a resume no longer
        reads (a deploy between) counts as nothing, never as negative."""
        meter = self.meter or (lambda _key: self.spent())
        return sum(
            max(0.0, float(r["end"] if "end" in r else meter(k)) - float(r["start"]))
            for k, r in self._spend().items()
            if "start" in r
        )

    def over(self, version: int) -> str | None:
        """Why no further round may start, or None."""
        if version > self.rounds:
            return f"after {self.rounds} repairs"
        usd = self.repair_usd()
        if usd >= self.cap_usd:
            return f"after {version - 1} repair(s), with the job's ${self.cap_usd:.2f} repair cap spent"
        return None

    # ---- the ending ---------------------------------------------------------------------
    def close(self, guard: Guard, audit_md: str, draft_md: str, version: int, why: str) -> int:
        """End the set's repairs: ``version`` when nothing is unresolved or
        every unresolved item may be filed with the notes; else the hold."""
        self._end()
        left = guard.open_rows(audit_md) + guard.parked_rows(audit_md)
        if not left:
            return version
        kinds = {kind_of(f) for f, _ in left}
        found = [f for f, _ in left]
        if decide(kinds) == "hold":
            self.hold(found, why, version)
        items = [self._item(f, ln, guard, draft_md) for f, ln in left]
        _write(self.unit_data / OPEN, items)
        with _LOCK:
            rec = _read(self.job_data / EXHAUSTED) or []
            row = {"job_id": self.job_id, "set": self.label, "kinds": sorted(kinds), "count": len(left), "why": why}
            rec = [r for r in rec if r.get("set") != self.label] + [{**row, "where": where(found)}]
            _write(self.job_data / EXHAUSTED, rec)
        return version

    def hold(self, found: list[FindingId], why: str, version: int) -> NoReturn:
        """The set holds: what is left, by kind and request, recorded on the
        seat (``REFUSED``) and named in the reason. Kinds and request numbers
        only, never a claim or a request's words: a reason reaches SMD's alerts."""
        with _LOCK:
            rec = [r for r in (_read(self.job_data / REFUSED) or []) if r.get("set") != self.label]
            row = {"set": self.label, "version": version, "why": why, "findings": [refused_row(f) for f in found]}
            _write(self.job_data / REFUSED, [*rec, row])
        raise DraftingFailed(
            f"audit_unrepaired: {len(found)} audit finding(s) ({where(found)}) in the {self.label} {why}; "
            f"see audit-v{version}.md"
        )

    def _item(self, fid: FindingId, line: str, guard: Guard, draft_md: str) -> dict[str, str]:
        head, n, kind = fid
        frozen = {(str(r["key"][0]), r["key"][1]): str(r["text"]) for r in guard.rejected}
        text = (frozen.get((head, n)) or frozen.get((head, None))) if guard.parked(fid) else None
        if not text:
            text = unit_text(draft_md, (head, n)) if n is not None else ""
        detail = line.split("|")[-1].strip() if "|" in line else ""
        return {
            "where": head + ("" if n is None else f", No. {n}"),
            "text": " ".join(text.split())[:600],
            "kind": KIND_WORDS.get(kind, kind.lower()),
            "finding": " ".join(detail.split())[:300],
        }


def refused_row(f: FindingId) -> dict[str, Any]:
    """One finding left, as ``REFUSED`` keeps it: its class, kind, request and section."""
    kind = kind_of(f)
    return {"class": CLASSES.get(kind, WRONG), "kind": kind, "item": f[1], "section": None if kind == f[0] else f[0]}


def where(found: list[FindingId]) -> str:
    """Each kind left with the requests it sits on, for a reason ("INVENTED at
    Nos. 4, 7; MECHANICAL x1"). Kinds and numbers only."""
    by: dict[str, list[int | None]] = {}
    for f in found:
        by.setdefault(kind_of(f), []).append(f[1])
    return "; ".join(_kind_at(kind, by[kind]) for kind in sorted(by))


def _kind_at(kind: str, at: list[int | None]) -> str:
    if kind == "MECHANICAL":
        return f"MECHANICAL x{len(at)}"
    nums = sorted({n for n in at if n is not None})
    loose = sum(1 for n in at if n is None)
    part = []
    if nums:
        shown = ", ".join(str(n) for n in nums[:REASON_ITEMS]) + (" and more" if len(nums) > REASON_ITEMS else "")
        part.append(("No. " if len(nums) == 1 else "Nos. ") + shown)
    if loose:
        part.append(f"{loose} outside a request")
    return f"{kind} at {', '.join(part)}"


def _served(run: Any, unit: Any) -> dict[str, Any] | None:
    """The unit's served set as the review checks it, for a response job."""
    review = getattr(run, "served_review", None)
    if getattr(run, "cls", None) != "discovery_response" or not unit.key or not callable(review):
        return None
    try:
        whole: Any = review()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    got = whole.get(unit.key) if isinstance(whole, dict) else None
    return got if isinstance(got, dict) else None


def plan(run: Any, unit: Any, default_rounds: int = DEFAULT_ROUNDS) -> Plan:
    """The firm's repair budget for one set of ``run`` (a ``DraftingRun``)."""
    b = run.firm.data["budget"]
    # A keyed set is metered by its own calls (sets draft at once, 2026-11-23); a
    # one-document job, or a run that cannot meter by set, by the job's ledger.
    by_set = getattr(run, "unit_spent", None) if unit.key else None
    return Plan(
        rounds=int(b.get("repair_rounds", default_rounds)),
        cap_usd=float(b.get("repair_cap_usd", CAP_SHARE * float(b["per_job_cap_usd"]))),
        spent=(lambda: by_set(unit.key)) if by_set else run.budget.refresh,
        job_data=run.data,
        unit_data=unit.data,
        key=unit.key or "_",
        label=unit.label,
        job_id=str(run.job.job_id),
        meter=by_set,
        served=_served(run, unit),
    )


def open_items(unit_data: Path) -> list[dict[str, str]]:
    """What a set filed unresolved (``notes.attorney_notes`` writes them)."""
    return list(_read(unit_data / OPEN) or [])


# ---- the daemon's half: the child cannot page, so root reads and pages ------------------
def alert_exhausted(lane: Any, job_id: str) -> None:
    """After the child runs: one alert per job when a set filed with
    unresolved items, the set and the kinds named, never their words."""
    from ..proof import watch

    p = lane.job_dir(job_id) / "data" / EXHAUSTED
    rec = _read(p) if p.is_file() else None
    if not rec:
        return
    detail = "; ".join(f"{r['set']}: {r['count']} unresolved ({','.join(r['kinds'])})" for r in rec)
    if watch.alert(lane, job_id, REPAIR_ALERT, f"job {job_id}: {detail}"):
        p.replace(p.with_name(EXHAUSTED + ".alerted"))


__all__ = [
    "CAP_SHARE",
    "CLASSES",
    "REFUSED",
    "where",
    "DEFAULT_ROUNDS",
    "FILE_KINDS",
    "HOLD_KINDS",
    "Plan",
    "REPAIR_ALERT",
    "alert_exhausted",
    "decide",
    "open_items",
    "plan",
]
