"""`tasks litigate <task_dir>` for a staff reassignment: one task, resumable.

    staff -> select -> matters -> settle -> tasks -> events -> report

No model is called: ``cents`` is 0 by construction. ``staff`` and ``select``
only read. NOTHING IS WRITTEN WITHOUT AN APPROVED LIST: a task whose spec carries
none stops before ``matters``, the first write, held ``awaiting_go`` with the
list of what would move (``Verdict.plan``), and an administrator's yes queues a
second task that carries that list. A proof run stops there too. Every write is journaled (``write.py``) and read back.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from ... import proof_mode
from ...arrivals import getter, paged
from .. import firm as firm_mod, task as task_mod
from ..deadlines.book import Rules
from ..outcome import REASON, LitigationFailed, LitigationHold, Verdict
from ..tools import dump
from . import assisting, events as events_mod, named, select as select_mod, spec as spec_mod
from .select import swapped
from .write import ATTEMPTS, POLL_SECONDS, POLLS, Journal, Writer, converge

STAGES = ("staff", "select", "matters", "settle", "tasks", "events", "report")
#: How long the practice system is given to move the person's tasks itself
#: after the matters move (it took under a minute on 2026-10-15).
SETTLE_SECONDS = 90.0
#: Events written and read back per round: a run cut short by the sitting's
#: wall keeps every finished round's read-backs (one person had 1,827 upcoming
#: events on 2026-12-14, each write a fresh read and a PUT).
EVENT_CHUNK = 100


class ReassignRun:
    def __init__(
        self,
        task_dir: Path,
        *,
        inputs_dir: str | None = None,
        seat_factory: Callable[[], Any] | None = None,
        log: Callable[[str], None] = print,
        poll_seconds: float = POLL_SECONDS,
        settle_seconds: float = SETTLE_SECONDS,
        write_pause: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.task = task_mod.load(task_dir)
        if self.task.report != "reassign" or not self.task.reassign:
            raise task_mod.LitigationTaskError("not a staff reassignment task")
        self.spec: dict[str, Any] = self.task.reassign
        self.approved: dict[str, Any] | None = self.spec["approved"]
        self.firm = firm_mod.load(inputs_dir)
        self.data = self.task.data
        self.data.mkdir(parents=True, exist_ok=True)
        self.log = log
        self._seat_factory, self._seat = seat_factory, None
        self.poll_seconds, self.settle_seconds, self.sleep = poll_seconds, settle_seconds, sleep
        self.journal = Journal(self.data)
        self.write_pause = write_pause

    # ---- plumbing --------------------------------------------------------------
    @property
    def seat(self) -> Any:
        if self._seat is None:
            if self._seat_factory is None:
                from document_deliverables.seat.wire.seat import open_seat

                self._seat = open_seat(self.task.slug)
            else:
                self._seat = self._seat_factory()
        return self._seat

    @property
    def get(self) -> Callable[..., Any]:
        return getter(self.seat)

    def _writer(self) -> Writer:
        client = self.seat.client
        return (
            Writer(client, self.journal) if self.write_pause is None else Writer(client, self.journal, self.write_pause)
        )

    def _load(self, name: str) -> dict[str, Any]:
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def _state(self) -> dict[str, Any]:
        p = self.data / "state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def _put(self, key: str, value: Any) -> None:
        st = self._state()
        st[key] = value
        dump(self.data / "state.json", st)

    def _converge(
        self, keys: list[str], write: Callable[[str], Any], check: Callable[[str], bool]
    ) -> tuple[list[str], int]:
        return converge(keys, write, check, attempts=ATTEMPTS, polls=POLLS, pause=self.poll_seconds, sleep=self.sleep)

    # ---- stages -------------------------------------------------------------------
    def _staff(self) -> None:
        rows = [r for r in paged(self.get, "/staff") if isinstance(r, dict)]
        try:
            r = (spec_mod.of_approved if self.approved else spec_mod.resolve_all)(self.spec, rows)
        except spec_mod.Unresolved as u:
            dump(self.data / "unresolved.json", {"role": u.role, "kind": u.kind, "name": u.name, "matches": u.matches})
            raise LitigationHold(str(u)) from u
        names = {str(s["id"]).strip().lower(): spec_mod.full_name(s) for s in rows if isinstance(s.get("id"), str)}
        dump(
            self.data / "resolve.json",
            {
                "from": [{"name": p.name, "ids": list(p.ids)} for p in r["from"]],
                "from_ids": sorted({i for p in r["from"] for i in p.ids}),
                "to_name": r["to"].name,
                "to_id": r["to_id"],
                "attorneys": [p.name for p in r["attorneys"]],
                "attorney_ids": sorted({i for p in r["attorneys"] for i in p.ids}),
                "names": names,
            },
        )

    def _select(self) -> None:
        resolved = self._load("resolve.json")
        if self.approved:
            plan = select_mod.run_approved(self.seat, self.data, resolved, self.spec, self.log)
        else:
            # The litigation test reads no date; ``today`` only sizes the report's windows.
            rules = Rules({}, self.firm.court_rx, int(self.firm.get("min_court_hits")), dt.date.today())
            plan = select_mod.run(self.seat, self.data, resolved, self.spec, rules, self.log)
        dump(self.data / "plan.json", plan)
        keep_to = [u for u in plan.get("unresolved") or [] if u["how"] == named.KEEP_TO]
        if keep_to:
            raise LitigationHold(f"case_unresolved: {len(keep_to)} of the named cases")
        try:
            self._plan_events()
        except Exception as exc:
            if not self.approved:  # the list must name every event it would move
                raise LitigationFailed(
                    f"read_incomplete: the calendar listing could not be read ({type(exc).__name__}); resumable"
                ) from exc
            # The calendar never stops approved cases: planned again at ``events``.
            (self.data / "events_plan.json").unlink(missing_ok=True)
            self.log(f"[select] the calendar listing raised {type(exc).__name__}; planned again at the events stage")

    def _plan_events(self) -> None:
        """Which upcoming calendar events move (``events.py``), planned with the
        cases so a proof run reports them too."""
        res, plan = self._load("resolve.json"), self._load("plan.json")
        day = events_mod.today(str(self.firm.get("timezone")))
        rows = events_mod.listing(self.get, day)
        cases = {m["id"] for m in plan["move"]}
        from_ids, every = set(res["from_ids"]), self.spec["all_events"]
        if self.approved:
            on_list = set(self.approved["events"])
            ev = events_mod.plan_approved(rows, day, from_ids, cases, every, on_list)
        else:
            ev = events_mod.plan(rows, day, from_ids, cases, every, {m["id"] for m in plan["left"]})
        dump(self.data / "events_plan.json", ev)

    def _wait_for_yes(self) -> None:
        """The stop before the first write of a task no list was approved for. Nothing to move needs no yes."""
        plan, ev = self._load("plan.json"), self._load("events_plan.json")
        if plan["move"] or ev["move"]:
            raise LitigationHold(f"awaiting_go: the list of {len(plan['move'])} case(s) waits for a yes")

    def _list(self) -> dict[str, Any]:
        """What the administrator is shown and what a yes approves (the broker's ``plan`` field): staff names, case
        numbers, ids and counts. {} until the cases are selected, and on an approved run."""
        if self.approved or not (self.data / "plan.json").is_file():
            return {}
        res, plan = self._load("resolve.json"), self._load("plan.json")
        has_events = (self.data / "events_plan.json").is_file()
        ev = self._load("events_plan.json") if has_events else {"move": [], "repeating": 0, "outside": {}}
        cases = {m["id"] for m in plan["move"]}
        person = {i: p["name"] for p in res["from"] for i in p["ids"]}
        return {
            "from": [p["name"] for p in res["from"]],
            "from_ids": res["from_ids"],
            "idle": [p["name"] for p in res["from"] if not set(p["ids"]) & set(plan["from_with_cases"])],
            "to": res["to_name"],
            "to_id": res["to_id"],
            "attorneys": res["attorneys"],
            "cases": [
                {
                    "id": m["id"],
                    "number": m["number"],
                    "from": list(dict.fromkeys(person[i] for i in m["from_on"])),
                    "attorney": res["names"].get(m["resp"], ""),
                }
                for m in plan["move"]
            ],
            "left": plan["left"],
            "seen": plan["seen"],
            "outside": plan["outside"],
            "tasks": sum(len(m["baseline"]) for m in plan["move"]),
            "events": {
                **events_mod.where(ev["move"], cases),
                "repeating": ev["repeating"],
                "staying": sum(ev["outside"].values()),
                "ids": [e for e, _mid in ev["move"]],
            },
            "unresolved": plan["unresolved"],
            "unread": plan["unread"],
        }

    def _matter(self, mid: str) -> dict[str, Any]:
        row = self.get(f"/matters/{mid}")
        return row if isinstance(row, dict) else {}

    def _matters(self) -> None:
        """Main and additional list both (``assisting.py``): each write is built
        from a fresh read and sends the full desired state of both; a matter is
        moved only when the read-back shows no FROM id in either and TO on it."""
        res, plan = self._load("resolve.json"), self._load("plan.json")
        to, from_ids = res["to_id"], set(res["from_ids"])
        keys, skipped = [], []
        for m in plan["move"]:
            try:
                row = self._matter(m["id"])
            except Exception:  # noqa: BLE001 - unreadable now is still ours to move; converge reads it again
                keys.append(m["id"])
                continue
            if assisting.names_from(row, from_ids) or assisting.moved(row, from_ids, to):
                keys.append(m["id"])
            else:  # someone else changed it since select: no FROM person is on it now
                skipped.append(m["number"])
        writer, by_id, gone = self._writer(), {m["id"]: m for m in plan["move"]}, set()

        def write(mid: str) -> None:
            row = self._matter(mid)
            if assisting.moved(row, from_ids, to):
                return
            if not assisting.names_from(row, from_ids):  # someone else's since the check above: left as it is
                gone.add(mid)
                return
            main, extra = assisting.state(row)
            before = {"main": main, "additional": extra, "tasks": by_id[mid]["baseline"]}
            writer.send("PATCH", f"/matters/{mid}", assisting.body(main, extra, from_ids, to), before=before)

        not_moved, reads = self._converge(
            keys, write, lambda mid: mid in gone or assisting.moved(self._matter(mid), from_ids, to)
        )
        skipped += [by_id[k]["number"] for k in keys if k in gone]
        dump(self.data / "matters.json", {"moved": [k for k in keys if k not in not_moved and k not in gone],
                                          "not_moved": [by_id[k]["number"] for k in not_moved], "skipped": skipped,
                                          "reads": reads})  # fmt: skip

    def _settle(self) -> None:
        if self._load("matters.json")["moved"]:
            self.sleep(self.settle_seconds)

    def _task_writer(self, owner_of: dict[str, str], from_ids: set[str], to: str) -> Callable[[str], None]:
        from smokeball_connector.task_update import full_replace_body

        writer = self._writer()

        def write(tid: str) -> None:
            t = self.get(f"/tasks/{tid}")
            ids = select_mod.task_ids(t)
            if not set(ids) & from_ids or not owner_of.get(tid):
                return
            body = full_replace_body(t, assignee_ids=swapped(ids, from_ids, to), staff_id=owner_of[tid])
            before = {"assignees": ids, "owner": str(t.get("staffId") or "").lower()}
            writer.send("PUT", f"/tasks/{tid}", body, before=before)

        return write

    def _task_shows(self, from_ids: set[str], to: str) -> Callable[[str], bool]:
        def check(tid: str) -> bool:
            t = self.get(f"/tasks/{tid}")
            if t.get("isDeleted") or t.get("isCompleted"):
                return True  # closed by someone meanwhile: nothing left to move
            ids = select_mod.task_ids(t)
            return to in ids and not set(ids) & from_ids

        return check

    def _tasks(self) -> None:
        res, plan, moved = self._load("resolve.json"), self._load("plan.json"), self._load("matters.json")["moved"]
        to, from_ids = res["to_id"], set(res["from_ids"])
        by_id = {m["id"]: m for m in plan["move"]}
        stragglers, owner_of, matter_of, auto = [], {}, {}, 0
        for mid in moved:
            rows = select_mod.open_tasks(self.get, mid)
            now = {t["id"]: select_mod.task_ids(t) for t in rows}
            auto += sum(
                1 for tid in by_id[mid]["baseline"] if tid in now and to in now[tid] and not set(now[tid]) & from_ids
            )
            for tid, ids in now.items():
                if set(ids) & from_ids:
                    stragglers.append(tid)
                    owner_of[tid], matter_of[tid] = by_id[mid]["resp"], by_id[mid]["number"]
        not_moved, reads = self._converge(
            stragglers, self._task_writer(owner_of, from_ids, to), self._task_shows(from_ids, to)
        )
        left: dict[str, int] = {}
        for tid in not_moved:
            left[matter_of[tid]] = left.get(matter_of[tid], 0) + 1
        dump(self.data / "tasks.json", {"auto": auto, "swept": len(stragglers) - len(not_moved),
                                        "not_moved": dict(sorted(left.items())), "reads": reads})  # fmt: skip

    def _events(self) -> None:
        """After the tasks, so a case's own work has moved first. Each event is
        written from a fresh read and read back in the bounded loop; one that
        shows is recorded at once, so a cut-short run resumes with the rest."""
        if not (self.data / "events_plan.json").is_file():  # planned before the calendar step, or its listing raised
            try:
                self._plan_events()
            except Exception as exc:  # the cases and tasks have moved; only the calendar waits
                raise LitigationFailed(
                    f"read_incomplete: the calendar listing could not be read ({type(exc).__name__}); resumable"
                ) from exc
        res, ev = self._load("resolve.json"), self._load("events_plan.json")
        day = events_mod.today(str(self.firm.get("timezone")))  # today, not the plan's day: a resume may be later
        mover = events_mod.Mover(self.get, self._writer().send, set(res["from_ids"]), res["to_id"], self.data, day)
        cases = set(self._load("matters.json")["moved"])
        move, fell = events_mod.in_moved_cases(ev, cases, set((self.approved or {"cases": []})["cases"]))
        done = events_mod.done_ids(self.data)
        todo = [e for e in move if e not in done]
        not_moved, reads = [], 0
        for i in range(0, len(todo), EVENT_CHUNK):  # chunked, so each chunk's read-backs are recorded before the next
            still, n = converge(todo[i : i + EVENT_CHUNK], mover.write, mover.check, attempts=ATTEMPTS, polls=POLLS,
                                pause=self.poll_seconds, sleep=self.sleep, check_first=False)  # fmt: skip
            not_moved, reads = not_moved + still, reads + n
        refused = [e for e in not_moved if e in mover.refused]
        left = {events_mod.REPEATING: len(refused),
                events_mod.READ_BACK: len(not_moved) - len(refused)}  # fmt: skip
        why = events_mod.done_ids(self.data)
        dump(self.data / "events.json", {
            "to_move": len(move), "outside_since": fell,
            "moved": sum(1 for e in move if why.get(e) == events_mod.MOVED),
            "skipped": sum(1 for e in move if why.get(e) == events_mod.LEFT),
            "not_moved": {k: v for k, v in left.items() if v}, "reads": reads,
        })  # fmt: skip

    # ---- the walk and the verdict -------------------------------------------------
    def _walk(self) -> Verdict:
        fns = (self._staff, self._select, self._matters, self._settle, self._tasks, self._events, lambda: None)
        for name, fn in zip(STAGES, fns):
            if name == "matters" and proof_mode.active():  # a proof run stops before the first write
                return Verdict(proof_mode.OUTCOME, stage="matters", counts=self._counts(), detail=self._detail())
            if name == "matters" and not self.approved:
                self._wait_for_yes()
            if self._state().get(name, {}).get("status") != "done":
                self.log(f"[{name}] start")
                fn()
                self._put(name, {"status": "done"})
        return self._delivered()

    def _counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        if (self.data / "plan.json").is_file():
            plan = self._load("plan.json")
            c.update(matters_read=int(plan["matters_read"]), cases_to_move=len(plan["move"]),
                     tasks_naming_from=sum(len(m["baseline"]) for m in plan["move"]),
                     cases_left=len(plan["left"]), cases_since=int(plan.get("joined_since") or 0),
                     cases_skipped=int(plan.get("gone_since") or 0),
                     cases_outside_scope=sum(int(o["n"]) for o in plan["outside"]))  # fmt: skip
        if (self.data / "matters.json").is_file():
            m = self._load("matters.json")
            c.update(cases_moved=len(m["moved"]), cases_not_moved=len(m["not_moved"]), 
                     cases_skipped=c.get("cases_skipped", 0) + len(m["skipped"]))  # fmt: skip
        if (self.data / "tasks.json").is_file():
            t = self._load("tasks.json")
            c.update(tasks_auto_moved=int(t["auto"]), tasks_swept=int(t["swept"]), tasks_moved=int(t["auto"]) + int(t["swept"]),
                     tasks_not_moved=sum(int(v) for v in t["not_moved"].values()))  # fmt: skip
        if (self.data / "events_plan.json").is_file():
            ev = self._load("events_plan.json")
            c.update(events_naming_from=int(ev["naming_from"]), events_to_move=len(ev["move"]),
                     events_repeating=int(ev["repeating"]),
                     events_outside_scope=sum(int(v) for v in ev["outside"].values()))  # fmt: skip
        if (self.data / "events.json").is_file():  # the stage's own scope: only events on cases that moved
            e = self._load("events.json")
            c.update(events_to_move=int(e["to_move"]), events_moved=int(e["moved"]), events_skipped=int(e["skipped"]),
                     events_outside_scope=c.get("events_outside_scope", 0) + int(e["outside_since"]),
                     events_not_moved=sum(int(v) for v in e["not_moved"].values()))  # fmt: skip
        return c

    def _detail(self) -> dict[str, Any]:
        """What the wake names: staff names, matter numbers, counts. Never a
        client's name or a task's words."""
        d: dict[str, Any] = {}
        if (self.data / "unresolved.json").is_file():
            d["unresolved"] = self._load("unresolved.json")
        if (self.data / "resolve.json").is_file():
            r = self._load("resolve.json")
            d.update({"from": [p["name"] for p in r["from"]], "to": r["to_name"], "attorneys": r["attorneys"]})
        d.update({"litigation_only": self.spec["litigation_only"], "statuses": self.spec["statuses"]})
        if (self.data / "plan.json").is_file():
            plan, r = self._load("plan.json"), self._load("resolve.json")
            by = d["outside_by_attorney"] = {}
            for o in plan["outside"]:
                who = o["attorney"] or "no responsible attorney"
                by[who] = by.get(who, 0) + o["n"]
            moved_from = set(plan["from_moved_ids"])
            d["from_with_nothing"] = [p["name"] for p in r["from"] if not set(p["ids"]) & moved_from]
        if (self.data / "matters.json").is_file():
            d["cases_not_moved"] = self._load("matters.json")["not_moved"]
        if (self.data / "tasks.json").is_file():
            d["tasks_not_moved"] = self._load("tasks.json")["not_moved"]
        if (self.data / "events_plan.json").is_file():
            ev = self._load("events_plan.json")
            d.update(events_scope=ev["scope"], events_outside=ev["outside"])
        if (self.data / "events.json").is_file():
            e = self._load("events.json")
            d["events_not_moved"] = e["not_moved"]
            if int(e["outside_since"]):
                d["events_outside"] = {**d.get("events_outside", {}), "case not moved": int(e["outside_since"])}
        return d

    def _delivered(self) -> Verdict:
        """Delivered only when the read-back shows every change took. A case or
        task that did not take holds the task as ours (``readback_mismatch``,
        SMD paged, the firm told SMD is finishing it) and reopens the stage it
        stuck in, so the next run retries only what is left: on 2026-10-30 a
        hand run whose 7 writes were all refused before sending reported
        "delivered" with the read-back "confirmed"."""
        c = self._counts()
        cases, tasks, events = c.get("cases_not_moved", 0), c.get("tasks_not_moved", 0), c.get("events_not_moved", 0)
        if cases or tasks or events:
            self.reopen(["matters"] if cases else ["tasks"] if tasks else ["events"])
            also = f" and {events} calendar event(s)" if events else ""
            raise LitigationHold(
                f"readback_mismatch: {cases} of {c.get('cases_to_move', 0)} case(s) and {tasks} task(s){also} "
                "did not take the change on the read-back"
            )
        reads = sum(int(self._load(n).get("reads") or 0) for n in ("matters.json", "tasks.json", "events.json"))
        nothing = not c.get("cases_to_move") and not c.get("events_to_move")
        proof = {"readback": "confirmed", "rows": reads, "nothing_to_file": nothing,
                 "review": "code_only", "review_cents": 0, "review_model": ""}  # fmt: skip
        return Verdict("delivered", stage="report", counts=c, detail=self._detail(), proof=proof)

    def _current(self) -> str:
        st = self._state()
        return next((s for s in STAGES if st.get(s, {}).get("status") != "done"), "report")

    def reopen(self, stages: list[str]) -> None:
        """Reopen the named stages and every stage after the earliest. The
        write stages re-read before they write, so a reopened move is safe."""
        known = [x for x in stages if x in STAGES]
        if not known:
            return
        for x in STAGES[min(STAGES.index(k) for k in known) :]:
            self._put(x, {"status": "reopened"})
        if "select" in known or "staff" in known:
            import shutil

            shutil.rmtree(self.data / "select", ignore_errors=True)

    def run(self) -> Verdict:
        try:
            v = self._walk()
        except LitigationHold as h:
            v = Verdict("held", stage=self._current(), reason=str(h), counts=self._counts(), detail=self._detail())
        except LitigationFailed as exc:
            v = Verdict("failed", stage=self._current(), reason=str(exc), counts=self._counts())
        except Exception as exc:  # noqa: BLE001 - the verdict carries a sentence; the trace goes to the log
            self.log(traceback.format_exc())
            v = Verdict("failed", stage=self._current(), counts=self._counts(),
                        reason=f"unexpected: {type(exc).__name__} at {self._current()}: {str(exc)[:300]}")  # fmt: skip
        if v.reason and not REASON.match(v.reason):
            v.reason = f"unexpected: {v.reason}"
        v.cents = 0
        v.writes = self.journal.results()
        if v.verdict in ("held", "delivered"):  # delivered: nothing would move, and the reply says why
            v.plan = self._list()
        v.matters_total, v.matters_reread = v.counts.get("matters_read", 0), v.counts.get("cases_moved", 0)
        return v
