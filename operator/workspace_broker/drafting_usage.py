"""What a firm's drafting cost in a billing cycle: every rule of the drafting cost limit, and the invoice report.

The firm pays for drafting at its actual AI cost, up to an agreed amount a cycle (``drafting_cost_limit`` in its
``customer.yaml``; a seat without the block has no limit). The workspace reports what each request's runs cost
(``workrunner_adapters/usage_report.py``), ``drafting_usage_store`` keeps it, and this module alone says what is billed
and what is free, the total, the amount in force, when new drafting waits, which email is due and what a yes approves.

* BILLED: the runs that made a delivered document, and its first check. FREE: every fix and its re-check, a step run
  again after a stop (its last run counts), a request that delivered no document, a correction, anything waived.
* NOT RECORDED: a run whose step no record names has its own line. A run known only at its limit is never billed.
* A request belongs whole to the cycle it began in. Its cycle is the firm's one billing cycle (``cycle_window``).

    python3 -m workspace_broker.drafting_usage --cycle 2027-01-20 [--opening 120.50 --through 2027-01-31 --who W --why Y]
    python3 -m workspace_broker.drafting_usage --waive <request id> --who W --why Y
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import seat_config, seat_layout
from .cycle_window import ANCHOR_KEY, Window, cycle_window
from .medchron_ledger import cycle_from_customer_yaml
from .participant_fence import SMD_DOMAINS
from .recipient_policy import domain_of, normalize_address
from .work_kinds import JOB_LANES

BLOCK = "drafting_cost_limit"
NOT_RECORDED = "not recorded"
REPORTED, METERED, LIMIT = "reported", "metered", "limit"

# ---- the steps ---------------------------------------------------------------------------------------------

_PASSES = ("", " again")
#: The first making of the document and its first check, and the same once more when the client wrote again.
BILLED_STEPS = frozenset(s + p for s in ("lead", "worker", "checker", "verdict of checker") for p in _PASSES)
_ROUNDS = tuple(n + p for p in ("", " again", " refused") for n in ("", " 2"))
#: Every fix and its re-check, and the Coordinator's own steps, which start no agent.
FREE_STEPS = frozenset(s + r for s in ("fix", "confirm", "verdict of confirm") for r in _ROUNDS) | {"finish", "routine"}

#: The runs of an agent, one a step. Every other run is a program the step started.
AGENT_RUNS = frozenset({"eight", "worker", "monitor"})
#: The programs whose result is kept for the request, so a step run again goes on from it and does not redo it.
KEPT_RUNS = frozenset({"prepare", "recipe"})

# ---- where a run's cost goes -------------------------------------------------------------------------------

BILLED, UNDERWAY, FREE, UNPLACED, AT_LIMIT = "billed", "underway", "free", "step not recorded", "at its limit"
WAIVED, CORRECTION, FIX, RUN_AGAIN = "waived", "correction", "fix or re-check", "run again after a stop"
NOTHING_DELIVERED, INCLUDED, UNKNOWN_STEP = "no document delivered", "sent with included work", "step not classified"
#: What the Lead says of a change to a document already delivered. All but a new change are free.
NEW_CHANGE = "new change"
#: A delivery that files no document (``handover_settle``).
ANSWER = "answer"

OTHER_DOCUMENT = "other document"
#: The document a kind of work makes, where it makes only one.
KIND_DOCUMENT = {"medchron": "medical chronology", "demand": "demand letter"}
COUNTS = ("files", "duplicates", "pages", "scanned_pages")


class LimitUnread(ValueError):
    """The firm's block is authored and cannot be read: nothing waits, and SMD is told once."""


class InvoiceRefused(ValueError):
    """No invoice figure yet: ``requests`` are open, or ``runs`` have no step and no opening amount stands for them."""

    def __init__(self, requests: list[str], runs: list[str]) -> None:
        still_open = [f"{len(requests)} request(s) begun in the cycle are still open"] if requests else []
        no_step = [f"{len(runs)} run(s) have no recorded step and no opening amount is entered"] if runs else []
        super().__init__("; ".join(still_open + no_step))
        self.requests, self.runs = requests, runs


@dataclass(frozen=True)
class Settings:
    per_cycle_usd: float
    tell_at_usd: float
    ask_step_usd: float
    work_kinds: frozenset[str]
    copy_to: tuple[str, ...] = ()


@dataclass(frozen=True)
class Run:
    """One paid run. ``kind`` and its number are its name's (``recipe-2``)."""

    name: str
    step: str
    usd: float
    basis: str
    models: Mapping[str, float]
    at: str = ""
    #: The first run of the same work, when this one went on from it.
    resumes: str = ""
    #: What kind of work a ready-made program does, when the workspace says.
    work_kind: str = ""

    @property
    def kind(self) -> str:
        return self.name.rpartition("-")[0]

    @property
    def order(self) -> tuple[str, int]:
        n = self.name.rpartition("-")[2]
        return self.at, int(n) if n.isdigit() else 0


@dataclass(frozen=True)
class Request:
    id: str
    work_kinds: frozenset[str]
    begun_at: str
    delivered: bool
    open: bool
    form: str = ""
    document_type: str = OTHER_DOCUMENT
    #: The conversation held an earlier delivery when this request came, and what the Lead said of the change.
    follows_delivery: bool = False
    change: str = ""
    waived_by: str = ""
    counts: Mapping[str, int | None] = field(default_factory=dict)
    runs: tuple[Run, ...] = ()


# ---- the setting -------------------------------------------------------------------------------------------


def settings_of(doc: Mapping[str, Any]) -> Settings | None:
    """The firm's block, None when it has none. Raises :class:`LimitUnread` for one that does not read."""
    if BLOCK not in doc:
        return None
    raw = doc[BLOCK]
    if not isinstance(raw, dict):
        raise LimitUnread(f"{BLOCK} is not a block")
    per, tell, ask = (_authored_usd(raw, k) for k in ("per_cycle_usd", "tell_at_usd", "ask_step_usd"))
    if tell > per:
        raise LimitUnread(f"{BLOCK}: tell_at_usd is above per_cycle_usd")
    work_kinds, copy = raw.get("work_kinds"), raw.get("copy_to", [])
    if not isinstance(work_kinds, list) or not work_kinds or any(k not in JOB_LANES for k in work_kinds):
        raise LimitUnread(f"{BLOCK}: work_kinds must list kinds of work")
    if not isinstance(copy, list) or not all(isinstance(c, str) and c.count("@") == 1 for c in copy):
        raise LimitUnread(f"{BLOCK}: copy_to must list addresses")
    return Settings(per, tell, ask, frozenset(work_kinds), tuple(copy))


def _authored_usd(raw: Mapping[str, Any], key: str) -> float:
    if not is_usd(raw.get(key)) or not raw[key]:
        raise LimitUnread(f"{BLOCK}: {key} must be an amount above zero")
    return float(raw[key])


def is_usd(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < math.inf


def settings_from_customer_yaml(path: str | Path) -> Settings | None:
    return settings_of(_load(path))


def _load(path: str | Path) -> dict[str, Any]:
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception as exc:  # one that cannot be read may hold the block
        raise LimitUnread(f"the seat's settings cannot be read: {type(exc).__name__}") from exc
    if not isinstance(doc, dict):
        raise LimitUnread("the seat's settings are not a mapping")
    return doc


def cycle_of(at: str, customer_yaml: str | Path) -> Window:
    """The firm's billing cycle ``at`` (UTC) falls in. With no cycle day the bill would silently follow the month."""
    day, first = cycle_from_customer_yaml(customer_yaml)
    if day is None:
        raise LimitUnread(f"no {ANCHOR_KEY} is set, so the billing cycle is not known")
    return cycle_window(at, day, first)


# ---- what is billed ----------------------------------------------------------------------------------------


def is_drafting(work_kinds: Iterable[str], settings: Settings) -> bool:
    """Whether the whole request is work the limit covers."""
    kinds = frozenset(work_kinds)
    return bool(kinds) and kinds <= settings.work_kinds


def replaced(runs: Iterable[Run]) -> frozenset[str]:
    """The runs another took the place of: an agent's step run again, a program such a step started that its last run
    started again, and work begun afresh rather than gone on with."""
    runs = sorted((r for r in runs if r.step != NOT_RECORDED), key=lambda r: r.order)
    last = {r.step: r for r in runs if r.kind in AGENT_RUNS}
    out = {r.name for r in runs if r.kind in AGENT_RUNS and last[r.step] is not r}
    began = {(r.step, r.kind): r.resumes or r.name for r in runs if r.kind == "recipe"}
    for r in runs:
        if r.kind == "recipe":
            afresh = began[r.step, r.kind] != (r.resumes or r.name)
        else:
            maker = last.get(r.step)
            afresh = r.kind not in AGENT_RUNS | KEPT_RUNS and maker is not None and r.at < maker.at
        if afresh:
            out.add(r.name)
    return frozenset(out)


def place(request: Request, settings: Settings) -> list[tuple[Run, str, str]]:
    """Where each run's cost goes: ``(run, where, why it is free)``; none for a request with no drafting in it."""
    if not request.work_kinds & settings.work_kinds:
        return []
    again, whole = replaced(request.runs), is_drafting(request.work_kinds, settings)
    return [(r, *_place(request, r, r.name in again, whole, settings)) for r in request.runs]


def _place(request: Request, run: Run, again: bool, whole: bool, settings: Settings) -> tuple[str, str]:
    if run.basis == LIMIT:
        return AT_LIMIT, ""
    if run.step == NOT_RECORDED:
        return UNPLACED, ""
    if why := _free(request, run, again, whole or run.work_kind in settings.work_kinds):
        return FREE, why
    return (BILLED if request.delivered else UNDERWAY), ""


def _free(request: Request, run: Run, again: bool, covered: bool) -> str:
    if request.waived_by:
        return WAIVED
    if not covered:  # no exact split of an agent that did both, so its cost is SMD's
        return INCLUDED
    if request.follows_delivery and request.change != NEW_CHANGE:
        return CORRECTION
    if run.step in FREE_STEPS:
        return FIX
    if run.step not in BILLED_STEPS:
        return UNKNOWN_STEP
    if again:
        return RUN_AGAIN
    made = request.form != ANSWER if request.delivered else request.open
    return "" if made else NOTHING_DELIVERED


def document_type(made: Iterable[str], listed: str, work_kinds: Iterable[str], library_kinds: Iterable[str]) -> str:
    """What was made, in the firm's own Library kinds: the Worker's word when it is one of them, else the request's
    listed class, else the one document its kind of work makes. A word that is none of these is never kept: it could
    hold a client's name."""
    known = {_folded(k) for k in library_kinds}
    if found := next((k for k in map(_folded, made) if k in known), ""):
        return found.replace("_", " ")
    if listed:
        return _folded(listed).replace("_", " ")
    kinds = list(work_kinds)
    return KIND_DOCUMENT.get(kinds[0], OTHER_DOCUMENT) if len(kinds) == 1 else OTHER_DOCUMENT


def _folded(kind: str) -> str:
    return re.sub(r"[\s_-]+", "_", str(kind).strip().casefold())


# ---- the cycle's figures -----------------------------------------------------------------------------------


@dataclass
class Totals:
    """A cycle's figures, in dollars. ``total`` is what the limit is measured against."""

    billed: float = 0.0
    underway: float = 0.0
    opening: float = 0.0
    opening_entered: bool = False
    in_force: float = 0.0
    unplaced: float = 0.0
    at_limit: float = 0.0
    free: dict[str, float] = field(default_factory=dict)
    by_document: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_model: dict[str, dict[str, Any]] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTS, 0))
    #: Billed requests with a count nobody recorded, by the count.
    uncounted: dict[str, int] = field(default_factory=dict)
    open: list[str] = field(default_factory=list)
    #: What SMD is paged about: runs at a step nobody classified, and runs known only at their limit.
    unknown_steps: list[str] = field(default_factory=list)
    unpriced: list[str] = field(default_factory=list)
    no_step: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        return round(self.opening + self.billed + self.underway, 6)


def amount_in_force(settings: Settings, approved: Iterable[float]) -> float:
    """The agreed amount, or the highest one approved in the same cycle."""
    return max([settings.per_cycle_usd, *approved])


def totals(
    requests: Iterable[Request], settings: Settings, *, opening: float | None = None, approved: Iterable[float] = ()
) -> Totals:
    """The figures of the requests begun in one cycle. ``opening``: its opening amount, None when none is entered."""
    t = Totals(opening=opening or 0.0, in_force=amount_in_force(settings, approved))
    t.opening_entered = opening is not None
    for request in requests:
        placed = place(request, settings)
        if request.open and request.work_kinds & settings.work_kinds:
            t.open.append(request.id)
        for run, where, why in placed:
            _add(t, request, run, where, why)
        if any(where == BILLED for _r, where, _w in placed):
            for name in COUNTS:
                n = request.counts.get(name)
                if n is None:
                    t.uncounted[name] = t.uncounted.get(name, 0) + 1
                t.counts[name] += n or 0
    return t


def _add(t: Totals, request: Request, run: Run, where: str, why: str) -> None:
    called = f"{request.id}/{run.name}"
    if where == AT_LIMIT:
        t.at_limit, t.unpriced = t.at_limit + run.usd, [*t.unpriced, called]
    elif where == UNPLACED:
        t.unplaced, t.no_step = t.unplaced + run.usd, [*t.no_step, called]
    elif where == FREE:
        t.free[why] = t.free.get(why, 0.0) + run.usd
        if why == UNKNOWN_STEP:
            t.unknown_steps.append(called)
    else:
        kind = t.by_document.setdefault(request.document_type, {BILLED: 0.0, UNDERWAY: 0.0, "requests": set()})
        kind[where] += run.usd
        kind["requests"].add(request.id)
        if where == UNDERWAY:
            t.underway += run.usd
            return
        t.billed += run.usd
        for model, usd in run.models.items():
            row = t.by_model.setdefault(model, {BILLED: 0.0, "requests": set()})
            row[BILLED] += usd
            row["requests"].add(request.id)


def invoice_figure(t: Totals) -> float:
    """What the cycle is invoiced for: never above the amount in force. Raises :class:`InvoiceRefused`."""
    runs = [] if t.opening_entered else sorted(t.no_step)
    if t.open or runs:
        raise InvoiceRefused(sorted(t.open), runs)
    return round(min(t.billed + t.opening, t.in_force), 2)


# ---- the hold, the two emails, the yes ---------------------------------------------------------------------


def waits(work_kinds: Iterable[str], *, begun: bool, follows_delivery: bool, t: Totals, settings: Settings) -> bool:
    """Whether a request waits for the firm's yes: all of it is drafting, it is new work, it has not begun, and the
    cycle's total has reached the amount in force."""
    return is_drafting(work_kinds, settings) and not begun and not follows_delivery and t.total >= t.in_force


CAP_EMAIL, WARNING_EMAIL = "cap_email", "warning_email"


def email_due(t: Totals, settings: Settings, sent: Iterable[tuple[str, float]]) -> str:
    """The email the total calls for, "" for none. ``sent``: this cycle's, each with the amount in force it was sent
    at. The warning goes only as the cycle's first; the cap email once for each amount in force."""
    sent = set(sent)
    if t.total >= t.in_force:
        return "" if (CAP_EMAIL, t.in_force) in sent else CAP_EMAIL
    return WARNING_EMAIL if t.total >= settings.tell_at_usd and not sent else ""


def asked_usd(t: Totals, settings: Settings) -> float:
    """The amount the cap email asks the firm to approve."""
    return t.in_force + settings.ask_step_usd


def may_approve(sender: str, admins: Iterable[str]) -> bool:
    """A firm administrator: on ``scope.admins``, and not SMD, which never approves the firm's spending."""
    who = normalize_address(sender)
    return bool(who) and who in {normalize_address(a) for a in admins} and domain_of(who) not in SMD_DOMAINS


@dataclass(frozen=True)
class Asked:
    """This cycle's newest cap email: the thread it is in and the amount it named."""

    conversation_id: str
    usd: float


APPROVED, NOTHING_CHANGES, NOT_A_YES = "approved", "nothing_changes", "not_a_yes"


def approval(
    said: str, amount: Any, words: str, *, conversation_id: str, asked: Asked | None, t: Totals, settings: Settings
) -> tuple[str, float]:
    """What an administrator's email approves: ``(outcome, amount in force after it)``. ``said`` (``yes``, ``no`` or
    ``unclear``) and ``amount`` are the reading of it; ``words`` are the person's own.

    A plain yes counts only in the cap email's thread, for the amount that email named. An amount stands when it is in
    the words as a figure; else the lower of it and what was asked, so a misreading never approves more."""
    if said != "yes":
        return NOT_A_YES, t.in_force
    if amount is None:
        if asked is None or not conversation_id or conversation_id != asked.conversation_id:
            return NOT_A_YES, t.in_force
        usd = asked.usd
    elif not is_usd(amount) or not amount:
        return NOT_A_YES, t.in_force
    else:
        usd = float(amount)
        if round(usd, 2) not in _figures(words):
            usd = min(usd, asked.usd if asked else asked_usd(t, settings))
    return (APPROVED, usd) if usd > t.in_force else (NOTHING_CHANGES, t.in_force)


def _figures(words: str) -> set[float]:
    found = re.findall(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)[ ]?([kK]\b)?", words)
    return {round(float(n.replace(",", "")) * (1000 if k else 1), 2) for n, k in found}


# ---- the report --------------------------------------------------------------------------------------------


def report(t: Totals, window: Window, opening: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The invoice report: ids and figures only."""
    try:
        invoice: dict[str, Any] = {"usd": invoice_figure(t)}
    except InvoiceRefused as exc:
        lists = {"open_requests": exc.requests, "runs_with_no_recorded_step": exc.runs}
        invoice = {"usd": None, "refused": str(exc)} | {k: v for k, v in lists.items() if v}
    return {
        "cycle": {"label": window.label, "start": window.start[:10], "ends_before": window.end[:10]},
        "invoice": invoice,
        "amount_in_force_usd": round(t.in_force, 2),
        "billed_usd": round(t.billed, 2),
        "underway_usd": round(t.underway, 2),
        "opening_usd": round(t.opening, 2),
        "opening": dict(opening) if opening else None,
        "free_usd": {k: round(v, 2) for k, v in sorted(t.free.items())},
        "step_not_recorded_usd": round(t.unplaced, 2),
        "known_only_at_limit_usd": round(t.at_limit, 2),
        "by_document_type": _table(t.by_document),
        "by_model": _table(t.by_model),
        "counts": dict(t.counts),
        "requests_without_a_count": dict(t.uncounted),
        "steps_not_classified": sorted(t.unknown_steps),
        "runs_without_a_price": sorted(t.unpriced),
    }


def _table(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    shown = {n: {k: len(v) if isinstance(v, set) else round(v, 2) for k, v in row.items()} for n, row in rows.items()}
    return dict(sorted(shown.items()))


def main(argv: list[str] | None = None) -> int:
    from . import drafting_usage_store as store

    ap = argparse.ArgumentParser(prog="python3 -m workspace_broker.drafting_usage")
    ap.add_argument("--cycle", type=date.fromisoformat, help="any day of the cycle, YYYY-MM-DD")
    ap.add_argument("--opening", type=float, help="enter the cycle's opening amount, in dollars")
    ap.add_argument("--through", type=date.fromisoformat, help="the last day the opening amount covers")
    ap.add_argument("--waive", metavar="REQUEST", help="bill nothing for this request")
    ap.add_argument("--who", default="", help="who decided it")
    ap.add_argument("--why", default="", help="and why")
    ap.add_argument("--db", default=seat_layout.AUDIT_DB, help="the broker's audit database")
    ap.add_argument("--customer-yaml", default=seat_layout.CUSTOMER_YAML)
    a = ap.parse_args(argv)
    if (a.cycle is None) == (a.waive is None):
        ap.error("give --cycle or --waive")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    try:
        if a.waive:
            store.waive(a.db, a.waive, who=a.who, why=a.why, at=now)
            print(json.dumps({"waived": a.waive}))
            return 0
        settings = settings_from_customer_yaml(a.customer_yaml)
        if settings is None:
            raise ValueError(f"this firm has no {BLOCK}")
        window = cycle_of(f"{a.cycle}T00:00:00.000Z", a.customer_yaml)
        if a.opening is not None:
            store.enter_opening(a.db, window, a.opening, through=a.through, who=a.who, why=a.why, at=now)
        t, opening = store.cycle_totals(a.db, window, settings)
        print(json.dumps(report(t, window, opening), indent=1))
    except (ValueError, sqlite3.Error) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
