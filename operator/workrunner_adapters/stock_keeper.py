"""The library keeper: keeps a firm's Document Library stocked with each roster attorney's own finished papers.

    python -m workrunner_adapters.stock_keeper run    <workrunner dir> [--seat-app hermes-<slug>] [--budget-s N]
    python -m workrunner_adapters.stock_keeper dry    <workrunner dir> [--seat-app ...]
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
pass since": while the last one is newer than :data:`FRESH_S`, ``run`` exits making no seat call at all.

It stops stocking for the run, and says so, when the roster cannot be read (never read as "nobody"), when the
library's ledger cannot be read, or when the seat answers that it does not accept examples yet. A file is never
submitted twice; an answer that may still install (``accepted_pending_install``, ``timeout``) is waited for in
the ledger. Every pass re-judges the examples the library holds that came from a firm's matter: one judged the
Operator's is a ``STOCKBAD`` line for the hourly triage, retired by SMD with ``library_retire``.

``health`` prints, with no seat call: ``STOCKRUN <epoch of the last complete pass or 0> <code>``, a
``STOCKBAD <kind> <file id> <code>`` per held example judged the Operator's, then ``STOCKLISTED``. Off (the
switch ``workrunner.stock_keeper`` in ops-machine/workspaces.json absent or false), ``run`` and ``dry`` do
nothing and ``health`` prints ``STOCKRUN 0 off``. Codes, ids and counts only; never a name or a word.
"""

from __future__ import annotations

import argparse
import os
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

    # -- the store -------------------------------------------------------------------------------

    def _get(self, name: str, default: Any) -> Any:
        got = S.read_json(self.root / name, default)
        return got if isinstance(got, type(default)) else default

    def _put(self, name: str, value: Any) -> None:
        S.write_json(self.root / name, value)

    def _bump(self, code: str, by: int = 1) -> None:
        self.counts[code] = self.counts.get(code, 0) + by

    def _call(self, fn: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
        try:
            got = fn(*args)
        except _SEAT_ERRORS as exc:
            return {"ok": False, "error": type(exc).__name__}
        return got if isinstance(got, dict) else {"ok": False, "error": "no_payload"}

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
        try:
            code = self._pass(state)
        except Stop as stop:
            code = stop.code
        return self._end(state, code)

    def _end(self, state: dict[str, Any], code: str) -> str:
        state["code"], state["counts"] = code, dict(sorted(self.counts.items()))
        if code in ("ok", "owner_shared"):
            state.update(complete_at=int(self.now()), started=0)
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
        matters = self._matters(state)
        record = self._record()
        if not self._list(matters, float(state["started"])):
            return "running"
        rows = self._rows(matters)
        lib = self._get("matters.json", {}).get("library") or {}
        written = P.written(record["rows"], bool(record.get("read")))
        owner, owner_code = P.owner(rows, written, record.get("first_ts") or "")
        ctx = P.Context(roster, written, owner, P.firm_digests(self._get("verdicts.json", {})), lib)
        if not self._judge(P.wanted(rows, ctx, self._get("verdicts.json", {}), self.counts), ctx):
            return "running"
        ctx = replace(ctx, firm=P.firm_digests(self._get("verdicts.json", {})))  # this pass's firm files known
        state["bad"] = self._recheck(ledger, rows, ctx)
        if not self._stock(ledger, rows):
            return "running"
        if self.counts.get("unlisted") or self.counts.get("unjudged"):
            return "running"  # not whole: the pass completes once every matter was listed and every file judged
        return "owner_shared" if owner_code == "owner_shared" else "ok"

    def _matters(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """The firm's matters, read once a pass."""
        doc = self._get("matters.json", {})
        if doc.get("read_at", 0) >= state["started"] and doc.get("matters"):
            return list(doc["matters"])
        since = (datetime.now(timezone.utc) - timedelta(days=365 * P.recent_years())).date().isoformat()
        got = self._need(self._call(self.seat.matters, since), "seat_unreachable")
        doc = {"read_at": self.now(), "matters": got.get("matters") or [], "library": got.get("library") or {}}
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
        (``record_unreadable``); a record that could not be reached this run stops it: judging without it
        would read the firm's papers that carry the generic style names as ours."""
        doc = self._get("record.json", {"rows": [], "cursor": ["", ""], "first_ts": "", "read": False})
        while True:
            ts, rid = (list(doc.get("cursor") or ["", ""]) + ["", ""])[:2]
            got = self._call(self.seat.record, ts, rid)
            if got.get("error") == "record_unreadable":
                doc["read"] = False
                self._bump("record_unread")
                break
            if not got.get("ok"):
                raise Stop("seat_unreachable")
            new = got.get("rows") or []
            doc["rows"] = list(doc.get("rows") or []) + [r for r in new if r.get("path")]
            doc["first_ts"], doc["read"] = got.get("first_ts") or doc.get("first_ts") or "", True
            if new:
                doc["cursor"] = [new[-1]["ts"], new[-1]["id"]]
            if not got.get("more") or not new:
                break
        self._put("record.json", doc)
        return doc

    def _list(self, matters: list[dict[str, Any]], started: float) -> bool:
        """Every matter due listed; False when the budget ran out first. A failed one keeps its old rows."""
        listed = self._get("listed.json", {})
        due = [
            str(m["id"])
            for m in matters
            if (m.get("status") == "Closed" and str(m["id"]) not in listed)
            or (m.get("status") != "Closed" and listed.get(str(m["id"]), 0) < started)
        ]
        from workrunner_adapters.seat_stock import CHUNK

        for at in range(0, len(due), CHUNK):
            if self._out_of_time():
                return False
            chunk = due[at : at + CHUNK]
            got = self._call(self.seat.listing, chunk)
            answers = got.get("listed") if got.get("ok") else {}
            for mid in chunk:
                rows = (answers or {}).get(mid)
                if rows is None:
                    self._bump("unlisted")
                    continue
                self._put(f"listing/{mid}.json", {"rows": rows})
                listed[mid] = self.now()
                self._bump("listed")
            self._put("listed.json", listed)
        return True

    def _rows(self, matters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in matters:
            doc = self._get(f"listing/{m['id']}.json", {})
            out += [{**r, "matter_id": str(m["id"])} for r in doc.get("rows") or [] if isinstance(r, dict)]
        return out

    def _judge(self, items: list[dict[str, Any]], ctx: P.Context) -> bool:
        """Each wanted file judged on the seat, in batches, every verdict saved as it comes; False out of time."""
        from workrunner_adapters.seat_stock import JUDGE_BATCH

        verdicts = self._get("verdicts.json", {})
        failed = 0
        for at in range(0, len(items), JUDGE_BATCH):
            if self._out_of_time():
                return False
            batch = items[at : at + JUDGE_BATCH]
            got = self._call(self.seat.judge, [b["item"] for b in batch], ctx.roster, ctx.owner, sorted(ctx.firm))
            if not got.get("ok"):
                failed += len(batch)
                continue
            by_id = {(j.get("file_id"), j.get("kind")): j for j in got.get("judged") or []}
            for b in batch:
                found = by_id.get((b["item"]["file_id"], b["item"].get("kind")))
                if found is None:
                    failed += 1
                elif b["key"]:
                    verdicts[b["key"]] = {**found, "matter_id": b["item"]["matter_id"]}
                else:
                    b["fresh"] = found  # no version to keep it by: judged again next pass
            self._put("verdicts.json", verdicts)
        self._bump("unjudged", failed)
        self._bump("judged", len(items) - failed)
        return True

    def _recheck(self, ledger: dict[str, Any], rows: list[dict[str, Any]], ctx: P.Context) -> list[dict[str, Any]]:
        """The held examples from a firm's matter judged again: each one the Operator wrote."""
        items = P.held_items(ledger, rows, ctx, self._get("verdicts.json", {}))
        if not self._judge([i for i in items if not i["cached"]], ctx):
            raise Stop("running")
        verdicts = self._get("verdicts.json", {})
        bad = []
        for it in items:
            got = it.get("fresh") or verdicts.get(it["key"]) or {}
            if got.get("ours"):
                bad.append({"kind": it["kind"], "file_id": it["item"]["file_id"], "code": got.get("ours_code")})
        self._bump("held_operator", len(bad))
        return bad

    def _stock(self, ledger: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
        """Each kind's plan submitted, one pick at a time; False out of time. Stop on a seat that takes none."""
        submitted = self._get("submitted.json", {})
        planned = P.planned(rows, ledger, self._get("verdicts.json", {}), submitted, self.counts)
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
        slot = {k: pick.get(k) for k in ("kind", "set_type", "attorney_key", "sha256")}
        submitted[fid] = {**slot, "status": "sending", "at": int(self.now())}
        self._put("submitted.json", submitted)
        answer = self._call(self.seat.submit, pick)
        status = str(answer.get("status") or "seat_error")
        reasons = [str(r) for r in answer.get("reasons") or []]
        self._bump(f"submit_{status}")
        if status in (*NOT_NOW, "seat_error", "made_changed") or (
            status == "rejected" and any(EXAMPLES_OFF_MARK in r for r in reasons)
        ):
            del submitted[fid]  # nothing was taken: a changed file is judged again at its new version
        else:
            submitted[fid]["status"] = status
        self._put("submitted.json", submitted)
        if status == "rejected" and any(EXAMPLES_OFF_MARK in r for r in reasons):
            raise Stop("examples_not_enforced")
        if status in NOT_NOW or status == "seat_error":
            raise Stop("seat_unreachable")


# -- the command -------------------------------------------------------------------------------------


def fresh(workrunner: Path, now: float) -> bool:
    done = S.read_json(S.home(workrunner) / "pass.json", {})
    at = done.get("complete_at") if isinstance(done, dict) else None
    return isinstance(at, (int, float)) and now - at < FRESH_S and not done.get("started")


def _repo() -> Path:
    return Path(os.environ.get("OPS_REPO") or Path(__file__).resolve().parents[2])


def _stock_seat(seat_app: str) -> Any:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_stock import StockSeat

    return StockSeat(RealSeat(seat_app, _repo(), log=lambda _m: None))


def keep(
    workrunner: Path, seat_app: str, dry: bool, budget_s: float, seat: Any = None, now: float | None = None
) -> str:
    """``run`` / ``dry``: off and fresh exit before any seat call; a run already going exits too."""
    if not S.switched_on(_repo(), seat_app):
        return "off"
    if not dry and fresh(workrunner, time.time() if now is None else now):
        return "fresh"
    root = S.home(workrunner, dry)
    with S.locked(root) as mine:
        if not mine:
            return "busy"
        return Keeper(seat if seat is not None else _stock_seat(seat_app), root, dry=dry, budget_s=budget_s).run()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.stock_keeper")
    ap.add_argument("cmd", choices=("run", "dry", "health", "purge", "probe"))
    ap.add_argument("workrunner", type=Path)
    ap.add_argument("--seat-app", default=os.environ.get("OPS_SEAT_APP", ""))
    ap.add_argument("--budget-s", type=float, default=BUDGET_S)
    ap.add_argument("--matter", default="")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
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
    print(f"stock keeper: {keep(args.workrunner, args.seat_app, args.cmd == 'dry', args.budget_s)}")
    return 0


__all__ = ["BUDGET_S", "EXAMPLES_OFF_MARK", "FRESH_S", "Keeper", "Stop", "fresh", "keep", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
