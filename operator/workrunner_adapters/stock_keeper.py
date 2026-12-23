"""The library keeper: keeps a firm's Document Library stocked with each roster attorney's own finished papers.

    python -m workrunner_adapters.stock_keeper run    <workrunner dir> [--seat-app hermes-<slug>] [--budget-s N] [--kind K]
    python -m workrunner_adapters.stock_keeper dry    <workrunner dir> [--seat-app ...] [--kind K]
    python -m workrunner_adapters.stock_keeper health <workrunner dir> [--seat-app ...]
    python -m workrunner_adapters.stock_keeper purge  <workrunner dir> --matter <id>
    python -m workrunner_adapters.stock_keeper probe  <workrunner dir> --matter <id>

WHY (2026-12-21). Every document the Operator makes starts from the firm's Document Library, in the firm's own
format and the signing attorney's own voice. Stocking it with each attorney's own finals was hand work; this is
that loop as a standing job on the firm's ops workspace, with no model: the firm's matters listed, each kind's
candidates judged (``jobs.firmbase.own_papers``: not the Operator's paper, by the seat's write record and the
file's owner and marks, ``uploader.verdict``; the kind's length; one roster signer), planned against what the
library holds (three per kind, set type and attorney; a byte budget per kind) and submitted one at a time
through the root writer every firm acceptance goes through (``jobs.library_stock_seat``).

A PASS is everything above once. It is resumable: listing chunks, verdicts and submissions are saved as they
are made (``stock_keeper_state``), and an invocation stops at its budget (:data:`BUDGET_S`) and the next one
goes on. Open and Pending matters are listed again each pass; a Closed one once ever. Freshness is "a complete
pass of every kind under the rules as they are now": while the last one is newer than :data:`FRESH_S`, of every
kind, and ran under the same rules file (its digest, :func:`rules_digest`, read with no import), ``run`` exits
making no seat call at all. A kind whose rule is new (or that a ``--kind`` pass, or a seat on an older image,
left out) is not covered, so the next tick runs a pass: verdicts are kept per kind, file and
version, so nothing is reset and only the new kind's files are judged. A kind the seat's jobs package does not
know yet is answered ``kind_not_on_seat`` before any download and nothing of it is kept.

It stops stocking for the run, and says so, when the roster cannot be read (never read as "nobody"), when the
library's ledger cannot be read, when the Document Library is authored and its folder could not be found
(``library_unreadable``: never the whole matter in its place), or when the seat answers that it does not accept
examples yet. A file version is submitted at most :data:`stock_plan.MAX_TRIES` times; an answer that may still
install (``accepted_pending_install``, ``timeout``) holds its slot, and its bytes, until the ledger shows it or
one further pass has not (``stock_plan.age_pending``). A download that failed is judged again next run, and
after :data:`MAX_FAILS` runs kept as ``unreadable``. Every pass re-judges the examples the library holds that
came from a firm's matter: one judged the Operator's is a ``STOCKBAD`` line for the hourly triage, retired by
SMD with ``library_retire``; one it cannot check (no source matter and no listing row) is counted.

``health`` prints, with no seat call: ``STOCKRUN <epoch of the last complete pass or 0> <code>``, a
``STOCKBAD <kind> <file id> <code>`` per held example judged the Operator's, ``STOCKUNCHECKED <count>`` of the
held examples it could not check, ``STOCKUNLISTED <count>`` of the matters whose listing failed
:data:`MAX_FAILS` runs running and was given up for the pass (tried again by the next), then ``STOCKLISTED``.
A submission the library refuses by its request's shape (:data:`DEFECT_CODES`) is a defect in our code, not
an unfit paper: the file is not refused for good, the picks after it are still tried, each version is sent at
most twice (``defects.json``, then counted ``defect_held``), and the pass ends ``submit_defect``. A seat with no
write record yet ends ``no_record``. No stop leaves state that stops the next run without a fresh seat read. Off (the switch ``workrunner.stock_keeper`` in
ops-machine/workspaces.json absent or false), ``run`` and ``dry`` do nothing and ``health`` prints
``STOCKRUN 0 off``. Codes, ids and counts only; never a name or a word.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from workrunner_adapters import stock_keeper_state as S
from workrunner_adapters import stock_plan as P

FRESH_S = 20 * 3600
BUDGET_S = 20 * 60
#: A seat answer that says it does not accept examples yet (overlay establish_intake/library_accept.py
#: ``EXAMPLES_HELD``; a test holds this to that sentence).
EXAMPLES_OFF_MARK = "logic_in_code.library_examples"
#: Answers that say the seat could not take a submission now: the run stops stocking, the file stays unsent.
NOT_NOW = ("broker_unreachable", "unreadable", "made_failed", "made_no_payload")
_SEAT_ERRORS = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)
#: Runs a file version's download, or a matter's listing, may fail running before it is given up.
MAX_FAILS = 3
#: A file's failure to be judged, and the code it is kept under once it failed MAX_FAILS runs (until its
#: version changes): a failed download, and no answer for it at all (its batch failed on the seat, or left it out).
GIVE_UP = {"download_failed": "unreadable", "judge_failed": "unjudgeable"}
#: Answers that say the keeper's request was malformed, not that the paper is unfit: a defect to fix in code.
#: The file is never refused for good on one; the pass ends ``submit_defect`` and the next daily pass retries.
#: Each one spends a try (``stock_plan.MAX_TRIES``): it is never refunded.
DEFECT_STATUSES = ("sha_mismatch",)
DEFECT_CODES = ("bad_request", "not_base64", "no_spool", "sha_mismatch")


class Stop(Exception):
    """The run ends with this code (``stock_keeper_state.CODES``)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Keeper:
    """One invocation of a pass. ``seat`` is a ``seat_stock.StockSeat`` (or a stand-in with its calls)."""

    seat: Any
    root: Path
    dry: bool = False
    budget_s: float = BUDGET_S
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], float] = time.time
    log: Callable[[str], None] = print
    counts: dict[str, int] = field(default_factory=dict)
    pass_id: Any = 0
    #: Only these kinds this invocation (``--kind``); empty, every kind with a rule.
    kinds: tuple[str, ...] = ()
    #: The kinds the seat's own jobs package did not know this invocation (``seat_stock_scripts.SEAT_BEHIND``).
    behind: set[str] = field(default_factory=set)
    #: False for a retry of the kinds a seat did not know (:func:`behind_retry`): the last pass's matters and
    #: listings are used as they are, never read again, so a seat behind for a kind costs no hourly re-listing.
    relist: bool = True

    # -- the store -------------------------------------------------------------------------------

    def _get(self, name: str, default: Any) -> Any:
        got = S.read_json(self.root / name, default)
        return got if isinstance(got, type(default)) else default

    def _put(self, name: str, value: Any) -> None:
        S.write_json(self.root / name, value)

    def _bump(self, code: str, by: int = 1) -> None:
        self.counts[code] = self.counts.get(code, 0) + by

    def _call(self, fn: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
        from workrunner_adapters.seat_errors import transient

        try:
            got = fn(*args)
        except _SEAT_ERRORS as exc:  # a code, never the message (it may carry the command line or a path)
            return {"ok": False, "error": _exc_code(exc), "transient": transient(exc)}
        if not isinstance(got, dict) or got.get("error") == "no_payload":  # no answer came back: maybe the link
            return {**(got if isinstance(got, dict) else {}), "ok": False, "error": "no_payload", "transient": True}
        return got

    def _out_of_time(self) -> bool:
        return self.clock() >= self.deadline

    # -- the pass --------------------------------------------------------------------------------

    def run(self) -> str:
        """One invocation: the pass begun or resumed, to its end or its budget. Its code."""
        self.deadline = self.clock() + self.budget_s
        state = self._get("pass.json", {})
        if not state.get("started"):
            state.update(started=self.now(), code="running")
            self._put("pass.json", state)
        self.pass_id = state["started"]
        try:
            code = self._pass(state)
        except Stop as stop:
            code = stop.code
        return self._end(state, code)

    def _end(self, state: dict[str, Any], code: str) -> str:
        state["code"], state["counts"] = code, dict(sorted(self.counts.items()))
        if code in ("ok", "owner_shared", "owner_mixed", "submit_defect", "no_record"):
            # The kinds this pass covered: a kind it did not (a new rule, a pass for one kind, a kind the seat
            # does not know yet) leaves the pass not fresh, so the next tick runs a pass that covers it.
            covered = set(self.kinds or _all_kinds()) - self.behind
            if not self.relist:  # a retry of the behind kinds: the pass it retries keeps its time and its kinds
                covered |= set(state.get("kinds") or [])
                rest_whole = bool(state.get("rest_whole"))
            else:
                rest_whole = not self.kinds
                state["complete_at"] = int(self.now())
            state.update(started=0, kinds=sorted(covered), behind=sorted(self.behind), rules=rules_digest())
            state.update(rest_whole=rest_whole, whole=rest_whole and not self.behind)
        self._put("pass.json", state)
        self.log(f"stock keeper: {code} " + " ".join(f"{k}={v}" for k, v in sorted(self.counts.items())))
        return code

    def _need(self, got: dict[str, Any], code: str) -> dict[str, Any]:
        if not got.get("ok"):
            raise Stop(code)
        return got

    def _pass(self, state: dict[str, Any]) -> str:
        roster = self._need(self._call(self.seat.roster), "roster_unreadable")["names"]
        ledger = self._need(self._call(self.seat.ledger), "ledger_unreadable")
        if not self.dry:
            self._call(self.seat.sweep)  # made folders a killed or failed run left on the seat
        matters = self._matters(state)
        lib = self._get("matters.json", {}).get("library") or {}
        record = self._record()
        # A verdict is kept under the roster AND whether a record existed: one appearing later re-judges each.
        tag = self._retag(P.roster_tag(roster, bool(record.get("read"))))
        if not self._list(matters, state):
            return "running"
        rows = self._rows(matters)
        written = P.written(record["rows"], bool(record.get("read")), record.get("first_ts") or "")
        owner, owner_code = P.owner(rows, written)
        firm = P.firm_digests(self._get("verdicts.json", {}), written)
        ctx = P.Context(
            roster, written, owner, firm, lib, tag, owner_code == "owner_known", record.get("seat_since") or ""
        )
        self._resettle(rows, ctx)
        if not self._judge(P.wanted(rows, ctx, self._get("verdicts.json", {}), self.counts, self.kinds), ctx):
            return "running"
        ctx = replace(ctx, firm=P.firm_digests(self._get("verdicts.json", {}), written))  # this pass's firm files
        self._tally()
        state["bad"] = self._recheck(ledger, rows, ctx, state)
        if self.counts.get("failed"):
            return "running"  # a file not yet judged may be the newest: nothing is stocked past it
        if not self._stock(ledger, rows, ctx):
            return "running"
        if self.counts.get("unlisted"):
            return "running"  # not whole: the pass completes once every matter was listed and every file judged
        return self._code(record, owner_code)

    def _code(self, record: dict[str, Any], owner_code: str) -> str:
        """The completed pass's code: a defect first, then a seat whose record cannot tell our files apart."""
        if self.counts.get("submit_defect_sent"):
            return "submit_defect"
        if not (record.get("read") and record.get("first_ts")):
            return "no_record"  # a new firm: no write record yet, so none of its files is told apart by one
        return owner_code if owner_code in ("owner_shared", "owner_mixed") else "ok"

    def _resettle(self, rows: list[dict[str, Any]], ctx: P.Context) -> None:
        """Cached verdicts an owner or the seat's start decided, settled again with this pass's inputs; the few
        that need their file again are dropped (judged this pass)."""
        verdicts = self._get("verdicts.json", {})
        new, again = P.resettle(rows, verdicts, ctx)
        if new or again:
            verdicts.update(new)
            for k in again:
                verdicts.pop(k, None)
            self._put("verdicts.json", verdicts)
        self._bump("resettled", len(new))
        self._bump("rejudged", len(again))

    def _tally(self) -> None:
        """How the kept verdicts were decided by owner and seat start, for the pass's counts."""
        codes = [str(v.get("ours_code")) for v in self._get("verdicts.json", {}).values()]
        for code in ("firm_before_seat", "firm_by_owner", "before_record_owner_unknown"):
            self.counts[f"kept_{code}"] = codes.count(code)

    def _retag(self, tag: str) -> str:
        """The roster's tag; verdicts kept under another roster's go (each file is judged again)."""
        verdicts = self._get("verdicts.json", {})
        kept = {k: v for k, v in verdicts.items() if k.endswith(f"|{tag}")}
        if len(kept) != len(verdicts):
            self._put("verdicts.json", kept)
        return tag

    def _matters(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """The firm's matters, read once a pass."""
        doc = self._get("matters.json", {})
        fresh = (doc.get("library") or {}).get("state") != "unreadable"  # an unreadable one is never reused
        if fresh and (doc.get("read_at", 0) >= state["started"] or not self.relist) and doc.get("matters"):
            return list(doc["matters"])
        since = (datetime.now(timezone.utc) - timedelta(days=365 * P.recent_years())).date().isoformat()
        got = self._need(self._call(self.seat.matters, since), "seat_unreachable")
        doc = {"read_at": self.now(), "matters": got.get("matters") or [], "library": got.get("library") or {}}
        if doc["library"].get("state") == "unreadable":
            # Never kept: a cached unreadable library would stop every later run without a fresh read.
            raise Stop("library_unreadable")  # never the whole matter in the folder's place
        self._put("matters.json", doc)
        self._prune({str(m.get("id")) for m in doc["matters"]})
        return list(doc["matters"])

    def _prune(self, keep: set[str]) -> None:
        """A cached listing of a matter the firm no longer lists is removed: it is not stocked from."""
        for path in (self.root / "listing").glob("*.json") if (self.root / "listing").is_dir() else []:
            if path.stem not in keep:
                path.unlink()
        listed = self._get("listed.json", {})
        self._put("listed.json", {m: t for m, t in listed.items() if m in keep})

    def _record(self) -> dict[str, Any]:
        """The write record's document rows, read on from the cursor. A seat with no record speaks for no file
        (its database does not exist: ``record_absent``); a record that exists and could not be read
        (``record_unreadable``: locked, corrupt) or reached this run stops it: judging without it would read the
        firm's papers that carry the generic style names as ours, and keep those verdicts."""
        doc = self._get("record.json", {"rows": [], "cursor": ["", ""], "first_ts": "", "read": False})
        while True:
            ts, rid = (list(doc.get("cursor") or ["", ""]) + ["", ""])[:2]
            got = self._call(self.seat.record, ts, rid)
            if got.get("ok") and got.get("absent"):
                doc["read"] = False
                self._bump("record_absent")
                break
            if got.get("error") == "record_unreadable":
                raise Stop("record_unreadable")
            if not got.get("ok"):
                raise Stop("seat_unreachable")
            new = got.get("rows") or []
            doc["rows"] = list(doc.get("rows") or []) + [
                r for r in new if r.get("path") or r.get("phase") == "delivered"
            ]
            doc["first_ts"], doc["read"] = got.get("first_ts") or doc.get("first_ts") or "", True
            doc["seat_since"] = got.get("seat_since") or doc.get("seat_since") or ""
            if new:
                doc["cursor"] = [new[-1]["ts"], new[-1]["id"]]
            if not got.get("more") or not new:
                break
        self._put("record.json", doc)
        return doc

    def _list(self, matters: list[dict[str, Any]], state: dict[str, Any]) -> bool:
        """Every matter due listed; False when the budget ran out first. A failed one keeps its old rows; one
        that failed :data:`MAX_FAILS` runs running is given up for this pass (``unlisted_given_up``, its count
        in ``state`` and ``STOCKUNLISTED``) and tried again by the next."""
        from workrunner_adapters.seat_stock import CHUNK

        listed, fails = self._get("listed.json", {}), self._get("listfails.json", {})
        gave_up = {m for m, f in fails.items() if isinstance(f, dict) and f.get("given_up") == self.pass_id}
        due = [
            str(m["id"])
            for m in matters
            if str(m["id"]) not in gave_up
            and (
                (m.get("status") == "Closed" and str(m["id"]) not in listed)
                or (m.get("status") != "Closed" and str(m["id"]) not in listed)
                or (
                    self.relist
                    and m.get("status") != "Closed"
                    and listed.get(str(m["id"]), 0) < float(state["started"])
                )
            )
        ]
        for at in range(0, len(due), CHUNK):
            if self._out_of_time():
                return False
            chunk = due[at : at + CHUNK]
            got = self._call(self.seat.listing, chunk)
            answers = got.get("listed") if got.get("ok") else {}
            for mid in chunk:
                rows = (answers or {}).get(mid)
                if rows is None:
                    self._list_failed(mid, fails, gave_up)
                    continue
                fails.pop(mid, None)
                self._put(f"listing/{mid}.json", {"rows": rows})
                listed[mid] = self.now()
                self._bump("listed")
            self._put("listed.json", listed)
            self._put("listfails.json", fails)
        state["unlisted_given_up"] = len(gave_up)
        self._bump("unlisted_given_up", len(gave_up))
        return True

    def _list_failed(self, mid: str, fails: dict[str, Any], gave_up: set[str]) -> None:
        had = fails.get(mid)
        n = int((had if isinstance(had, dict) else {}).get("runs") or 0) + 1
        if n >= MAX_FAILS:
            fails[mid] = {"runs": 0, "given_up": self.pass_id}
            gave_up.add(mid)
        else:
            fails[mid] = {"runs": n}
            self._bump("unlisted")

    def _rows(self, matters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in matters:
            doc = self._get(f"listing/{m['id']}.json", {})
            out += [{**r, "matter_id": str(m["id"])} for r in doc.get("rows") or [] if isinstance(r, dict)]
        return out

    def _judge(self, items: list[dict[str, Any]], ctx: P.Context) -> bool:
        """Each wanted file judged on the seat, in batches, every verdict saved as it comes; False out of time. A
        batch the call itself failed on, the same way again (not the connection: ``transient``), is judged a file
        at a time, so one file whose request cannot be judged never fails the rest; a file that then fails alone
        while another succeeds is given up at once (``final``), never after MAX_FAILS wasted runs."""
        from workrunner_adapters.seat_stock import JUDGE_BATCH

        verdicts = self._get("verdicts.json", {})
        for at in range(0, len(items), JUDGE_BATCH):
            if self._out_of_time():
                return False
            batch = items[at : at + JUDGE_BATCH]
            got = self._judged(batch, ctx)
            if got.get("ok") or got.get("transient") or len(batch) < 2:
                self._settle(batch, got, ctx, verdicts, final=False)
            else:
                self._bump(f"judge_error_{_token(got.get('error'))}")
                if not self._alone(batch, ctx, verdicts):
                    self._put("verdicts.json", verdicts)
                    return False
            self._put("verdicts.json", verdicts)
        return True

    def _judged(self, batch: list[dict[str, Any]], ctx: P.Context) -> dict[str, Any]:
        items = [b["item"] for b in batch]
        firm = P.firm_for(items, ctx.firm)  # only the digests this batch can use: never the firm's whole set
        return self._call(self.seat.judge, items, ctx.roster, ctx.owner, firm, ctx.exclusive, ctx.seat_since)

    def _alone(self, batch: list[dict[str, Any]], ctx: P.Context, verdicts: dict[str, Any]) -> bool:
        """The batch judged a file at a time; False out of time. When every file fails alone too, the call is
        what fails, not the files: each is counted a failed run as before (``judge_failed_alone``)."""
        got = []
        for b in batch:
            if self._out_of_time():
                break
            got.append((b, self._judged([b], ctx)))
        some = any(g.get("ok") for _b, g in got)
        if not some:
            self._bump("judge_failed_alone")
        for b, g in got:
            self._settle([b], g, ctx, verdicts, final=some and not g.get("transient"))
        return len(got) == len(batch)

    def _settle(
        self, batch: list[dict[str, Any]], got: dict[str, Any], ctx: P.Context, verdicts: dict[str, Any], final: bool
    ) -> None:
        """Each file's answer kept. No answer for it (its call failed, or left it out) is a failure of this file,
        given up after MAX_FAILS runs like a failed download, or at once when ``final``."""
        if not got.get("ok"):
            self._bump(f"judge_error_{_token(got.get('error'))}")
        by_id = {(j.get("file_id"), j.get("kind")): j for j in (got.get("judged") or []) if got.get("ok")}
        for b in batch:
            found = by_id.get((b["item"]["file_id"], b["item"].get("kind")))
            if found is None:
                found = {"code": "judge_failed", "ours": None, "ours_code": "not_judged", "final": final}
            self._keep(b, P.settle(found, b["item"], ctx), verdicts)

    def _keep(self, b: dict[str, Any], found: dict[str, Any], verdicts: dict[str, Any]) -> None:
        """One verdict kept by its key (a held file with no version: on the item, for this pass alone). A failed
        download is not kept until it has failed :data:`MAX_FAILS` runs; then it is kept as ``unreadable``."""
        from jobs.firmbase.uploader import UNSURE
        from workrunner_adapters.seat_stock_scripts import SEAT_BEHIND

        if found.get("code") == SEAT_BEHIND:  # nothing judged: kept for no pass, judged once the seat knows the kind
            self._bump(SEAT_BEHIND)
            self.behind.add(str(b["item"].get("kind") or ""))
            return
        if found.get("code") in GIVE_UP:
            fails = self._get("fails.json", {})
            tag = _fail_tag(b["item"])
            fails[tag] = MAX_FAILS if found.pop("final", False) else int(fails.get(tag) or 0) + 1
            self._put("fails.json", fails)
            if fails[tag] < MAX_FAILS:
                self._bump("failed")
                return
            found = {**found, "code": GIVE_UP[str(found["code"])]}
        self._bump(found["code"] if found.get("code") in GIVE_UP.values() else "judged")
        if found.get("ours_code") in UNSURE:
            self._bump(str(found["ours_code"]))
        if b["key"]:
            verdicts[b["key"]] = {**found, "matter_id": b["item"]["matter_id"], "created": b["item"].get("created")}
        else:
            b["fresh"] = found  # no version to keep it by: judged again next pass

    def _recheck(
        self, ledger: dict[str, Any], rows: list[dict[str, Any]], ctx: P.Context, state: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """The held examples from a firm's matter judged again: each one the Operator wrote. The ones that cannot
        be checked are counted (``state["unchecked"]``, ``STOCKUNCHECKED``)."""
        sources = self._get("sources.json", {})
        items, state["unchecked"] = P.held_items(ledger, rows, ctx, self._get("verdicts.json", {}), sources)
        self._bump("held_unchecked", state["unchecked"])
        fails = self._get("fails.json", {})
        for i in items:
            if not i["cached"] and int(fails.get(_fail_tag(i["item"])) or 0) >= MAX_FAILS:
                i["fresh"] = {"code": "unjudgeable", "ours": None}  # given up at this version: not judged again
                self._bump("held_unjudgeable")
        if not self._judge([i for i in items if not i["cached"] and "fresh" not in i], ctx):
            raise Stop("running")
        verdicts = self._get("verdicts.json", {})
        bad = []
        for it in items:
            got = it.get("fresh") or verdicts.get(it["key"]) or {}
            if got.get("ours"):
                bad.append({"kind": it["kind"], "file_id": it["item"]["file_id"], "code": got.get("ours_code")})
        self._bump("held_operator", len(bad))
        return bad

    def _stock(self, ledger: dict[str, Any], rows: list[dict[str, Any]], ctx: P.Context) -> bool:
        """Each kind's plan submitted, one pick at a time; False out of time. Stop on a seat that takes none."""
        submitted = P.age_pending(self._get("submitted.json", {}), ledger, self.pass_id)
        if not self.dry:
            self._put("submitted.json", submitted)
        tries = self._get("tries.json", {})
        planned = P.planned(
            rows, ledger, self._get("verdicts.json", {}), submitted, self.counts, ctx, tries, self.kinds
        )
        held = [t for t, n in self._get("defects.json", {}).items() if int(n or 0) >= P.MAX_TRIES]
        self._bump("defect_held", len(held))  # versions our request's shape spent: a defect to fix, not a paper
        self._bump("planned", len(planned))
        if self.dry:
            return True
        for pick in planned:
            if self._out_of_time():
                return False
            self._submit_one(pick, submitted)
        return True

    def _submit_one(self, pick: dict[str, Any], submitted: dict[str, Any]) -> None:
        """One pick submitted. It is marked ``sending`` first: a keeper killed while the root writer has it never
        sends it again (the mark holds its slot, ``stock_plan.HOLDING``); an answer that nothing was taken clears it."""
        fid = pick["file_id"]
        slot = {k: pick.get(k) for k in ("kind", "set_type", "attorney_key", "sha256", "made_sha", "size")}
        submitted[fid] = {**slot, "status": "sending", "at": int(self.now()), "pass": self.pass_id}
        self._put("submitted.json", submitted)
        sources = self._get("sources.json", {})
        sources[fid] = pick["matter_id"]  # kept after the ledger shows it: the ledger does not name the matter
        self._put("sources.json", sources)
        tries = self._get("tries.json", {})
        tag = f"{fid}|{pick.get('version') or ''}"
        tries[tag] = int(tries.get(tag) or 0) + 1
        self._put("tries.json", tries)
        answer = self._call(self.seat.submit, pick)
        status = str(answer.get("status") or "seat_error")
        reasons = [str(r) for r in answer.get("reasons") or []]
        if answer.get("made_sha"):
            submitted[fid]["made_sha"] = str(answer["made_sha"])  # the sha the ledger will hold
        self._bump(f"submit_{status}")
        defect = status in DEFECT_STATUSES or (status == "refused" and bool(reasons) and reasons[0] in DEFECT_CODES)
        if defect:
            # Our request's shape, not the paper: never refused for good, never refunded (each one spends a try,
            # so a version is sent at most MAX_TRIES times), and the picks after it are still tried.
            del submitted[fid]
            self._bump("submit_defect_sent")
            defects = self._get("defects.json", {})
            defects[tag] = int(defects.get(tag) or 0) + 1
            self._put("defects.json", defects)
        elif status in (*NOT_NOW, "seat_error", "made_changed") or (
            status == "rejected" and any(EXAMPLES_OFF_MARK in r for r in reasons)
        ):
            del submitted[fid]  # nothing was taken: a changed file is judged again at its new version
            tries[tag] -= 1
            self._put("tries.json", tries)
        else:
            submitted[fid]["status"] = status
            if status == "refused":
                submitted[fid]["code"] = _token(reasons[0] if reasons else "")  # which refusal, for the record
                self._bump(f"refused_{submitted[fid]['code']}")
        self._put("submitted.json", submitted)
        if status == "rejected" and any(EXAMPLES_OFF_MARK in r for r in reasons):
            raise Stop("examples_not_enforced")
        if status in NOT_NOW or status == "seat_error":
            raise Stop("seat_unreachable")


def _fail_tag(item: dict[str, Any]) -> str:
    return f"{item['file_id']}|{item.get('version') or ''}"


def _exc_code(exc: BaseException) -> str:
    """An exception as a code: its type in snake case (seat_errors ``error_code``, its cause dropped), and for an
    OS error its errno name (``o_s_error_e2big``: an argument past what the OS takes)."""
    from workrunner_adapters.seat_errors import error_code

    code = error_code(exc).split(":", 1)[0]
    name = errno.errorcode.get(exc.errno or 0, "") if isinstance(exc, OSError) else ""
    return _token(f"{code}_{name.lower()}" if name else code)


def _token(value: Any) -> str:
    text = str(value or "unknown")
    return text if re.fullmatch(r"[a-z0-9_]{1,40}", text) else "unknown"


# -- the command -------------------------------------------------------------------------------------


def _all_kinds() -> tuple[str, ...]:
    from jobs.firmbase import own_papers

    return own_papers.kinds()


#: The keeper's rules, one file: every library slot has its rule or its stated reason there (the parity test).
RULES_FILE = Path(__file__).resolve().parents[1] / "runners" / "jobs" / "jobs" / "firmbase" / "hunt_rules.py"


def rules_digest() -> str:
    """The rules a pass ran under, read as bytes: freshness is decided with no import of the rules' code (the
    hourly line's fresh exit stays a file read)."""
    try:
        return hashlib.sha256(RULES_FILE.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def fresh(workrunner: Path, now: float, kinds: tuple[str, ...] = ()) -> bool:
    """A complete pass newer than :data:`FRESH_S`, of every kind, under the rules as they are now. A pass under
    other rules (one before a kind's rule came in, or one older than this record), a ``--kind`` pass, or one the
    seat did not know a kind in is not fresh: the next tick runs a pass, so a newly ruled kind waits no day for
    it. ``kinds``: only these need covering (a ``--kind`` run)."""
    done = S.read_json(S.home(workrunner) / "pass.json", {})
    at = done.get("complete_at") if isinstance(done, dict) else None
    if not (isinstance(at, (int, float)) and now - at < FRESH_S and not done.get("started")):
        return False
    if not done.get("rules") or done.get("rules") != rules_digest():
        return False
    covered = done.get("kinds") if isinstance(done.get("kinds"), list) else []
    return done.get("whole") is True if not kinds else set(kinds) <= set(covered)


def behind_retry(workrunner: Path, now: float) -> tuple[str, ...]:
    """The kinds to retry alone, with no re-listing: the last pass was whole but for kinds the seat did not know,
    is fresh, and ran under these rules. Empty otherwise (the tick runs a whole pass, or nothing)."""
    done = S.read_json(S.home(workrunner) / "pass.json", {})
    if not isinstance(done, dict) or done.get("started") or not done.get("rest_whole"):
        return ()
    at = done.get("complete_at")
    if not (isinstance(at, (int, float)) and now - at < FRESH_S and done.get("rules") == rules_digest()):
        return ()
    return tuple(str(k) for k in done.get("behind") or [])


def _repo() -> Path:
    return Path(os.environ.get("OPS_REPO") or Path(__file__).resolve().parents[2])


def _stock_seat(seat_app: str) -> Any:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_stock import StockSeat

    return StockSeat(RealSeat(seat_app, _repo(), log=lambda _m: None))


def keep(
    workrunner: Path,
    seat_app: str,
    dry: bool,
    budget_s: float,
    seat: Any = None,
    now: float | None = None,
    kinds: tuple[str, ...] = (),
) -> str:
    """``run``: off and fresh exit before any seat call; a run already going exits too.

    ``dry`` runs whatever the switch says: it is the reading taken BEFORE a workspace is switched on, it
    submits nothing, and only a person starts it (the cron line runs ``run``)."""
    if not dry and not S.switched_on(_repo(), seat_app):
        return "off"
    at = time.time() if now is None else now
    if not dry and fresh(workrunner, at, kinds):
        return "fresh"
    retry = () if dry or kinds else behind_retry(workrunner, at)
    root = S.home(workrunner, dry)
    with S.locked(root) as mine:
        if not mine:
            return "busy"
        got = seat if seat is not None else _stock_seat(seat_app)
        return Keeper(got, root, dry=dry, budget_s=budget_s, kinds=retry or kinds, relist=not retry).run()


#: The reader pass and the verbs its agent answers with (stock_reader.py), and its count-only reading.
READER_CMDS = ("reader", "reader-dry", "keep", "not")


def _reader(args: argparse.Namespace) -> int:
    from workrunner_adapters import stock_reader as R

    if args.cmd == "reader-dry":
        print(R.dry(args.workrunner))
    elif args.cmd == "reader":
        line = R.run(args.workrunner, args.seat_app, _repo())
        R.remember(args.workrunner, line)
        print(line)
    elif args.cmd == "not":
        R.verdict(args.workrunner, args.id, "not")
        print("STOCKREADER not")
    else:
        said = R.keep(args.workrunner, args.seat_app, args.id, args.attorney, args.kind, args.why, args.describe)
        print(f"EXAMPLE {said}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.stock_keeper")
    ap.add_argument("cmd", choices=("run", "dry", "health", "purge", "probe", *READER_CMDS))
    ap.add_argument("workrunner", type=Path)
    ap.add_argument("--seat-app", default=os.environ.get("OPS_SEAT_APP", ""))
    ap.add_argument("--budget-s", type=float, default=BUDGET_S)
    ap.add_argument("--matter", default="")
    ap.add_argument("--kind", default="", help="run or dry for this one kind (its pass covers it alone)")
    for flag in ("--id", "--attorney", "--why", "--describe"):  # the reader's verbs (stock_reader.py)
        ap.add_argument(flag, default="")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd in READER_CMDS:
        return _reader(args)
    if args.cmd == "health":
        on = bool(args.seat_app) and S.switched_on(_repo(), args.seat_app)
        print("\n".join(S.health_lines(args.workrunner, on)))
        return 0
    if args.cmd in ("purge", "probe"):
        if not args.matter:
            ap.error("--matter is required")
        if args.cmd == "purge":
            print(f"purged {S.purge(args.workrunner, args.matter)} file(s)")
        left = S.probe(args.workrunner, args.matter)
        print(f"{len(left)} file(s) name the matter")
        return 1 if left else 0
    if not args.seat_app.startswith("hermes-"):
        ap.error("--seat-app hermes-<slug> (or OPS_SEAT_APP) is required")
    if args.kind and args.kind not in _all_kinds():
        ap.error(f"--kind: one of {', '.join(_all_kinds())}")
    kinds = (args.kind,) if args.kind else ()
    print(f"stock keeper: {keep(args.workrunner, args.seat_app, args.cmd == 'dry', args.budget_s, kinds=kinds)}")
    return 0


__all__ = ["BUDGET_S", "EXAMPLES_OFF_MARK", "FRESH_S", "Keeper", "Stop", "fresh", "keep", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
