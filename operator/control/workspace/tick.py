"""One tick of the workspace: every request in hand is moved on as far as it can be now, then one new one is taken.

A tick never waits. The Lead's runs and the check are programs of their own (runs.py), begun here and looked at again
on the next tick. Two ticks at once never touch the same request: each holds the pass's lock while it moves it, and one
that finds the lock held only tells the seat that the request is still being worked on.

    take     the seat is asked for the pass, under a name written down first
    lay      the request's folder is laid
    lead     the Lead has a run under way, or is told what is new and given one
    check    control.workspace.check has the finished work
    deliver  ready: the files go to the seat, then the result, after any act on the matter's own files
    held     nothing more is spent; new mail, or SMD's correction as a request of its own, is what moves it
    settle   taken: the corrections and habits go to the Profile, and the seat is asked until the request is closed
    idle     not in hand

EVERY ROAD ENDS. Each step has its bound in limits.py; how a check ended is read from its own ``ending.json``. A step
that raises is tried again on the next tick and let go of after ``STEP_S``: the seat, hearing nothing, offers the
request again, and its own bounds end that. ``pass.json`` is written before each act, and every act may be done twice.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sys
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from control import flow
from control.coordinator.limits import CLOSED, WITH_WORKSPACE
from control.state import State, may_file
from control.supervisor_memory import Memory
from control.workspace import home as hm
from control.workspace import lead as ld
from control.workspace import limits, wiring
from control.workspace.home import AT_WORK, CHECK, DELIVER, HELD, IDLE, LAY, LEAD, SETTLE, TAKE, Pass
from control.workspace.seat import Answer

#: The seat's words for a pass that is not this workspace's any more, or never was.
GONE = ("not_holder", "stale_pass", "taken", "held_for", "not_offered", "no_such_request")

#: Why a request is held, beside the check's own codes.
LEAD_OVER_SPEND, LEAD_RUNS_SPENT, LEAD_SILENT = "lead_over_spend", "lead_runs_spent", "lead_gave_no_answer"
LEAD_LOST, CHECK_LOST = "lead_lost", "check_lost"
NOT_READY, NO_ACTS = "not_what_was_ready", "acts_not_set_up"


class Tick:
    def __init__(self, setup: wiring.Setup, say: Callable[[str], None] = lambda _line: None) -> None:
        self.s, self.say = setup, say

    def __call__(self) -> None:
        for p in hm.passes(self.s.root):
            with hm.locked(p.lock) as mine:
                p.load()
                if mine:
                    self.move(p)
                elif p.step in AT_WORK and p.get("token"):
                    self.s.seat.sync(p.request_id, p["token"])
        self.take_one()

    # -- one new request --

    def take_one(self) -> None:
        with hm.locked(self.s.root / "take.lock") as mine:
            busy = sum(p.step in AT_WORK and not p.get("behind") for p in hm.passes(self.s.root))
            if not mine or busy >= limits.AT_ONCE:
                return
            got = self.s.seat.offers()
            for offer in got.get("offers") or [] if got.get("ok") else []:
                p = Pass(self.s.root, str(offer["request_id"]))
                with hm.locked(p.lock) as free:
                    p.load()
                    if not free or p.step != IDLE:
                        continue
                    p.asking(int(offer["pass_n"]))
                    self.move(p)
                    if p.step != IDLE:
                        return

    # -- moving one on --

    def move(self, p: Pass) -> None:
        """As far as it goes now. A fault is said by its type only: its message may hold a client's words."""
        steps = {TAKE: self.take, LAY: self.lay, LEAD: self.lead, CHECK: self.check, DELIVER: self.deliver,
                 HELD: self.held, SETTLE: self.settle}  # fmt: skip
        try:
            self.keep(p)
            if p.step not in (TAKE, SETTLE, IDLE):
                self.beat(p)
            before = ""
            while p.step in steps and p.step != before:
                before = p.step
                steps[p.step](p)
                if p.step != before:
                    p.save(cannot=None)
        except hm.NotLaid as exc:
            self.cannot(p, exc.code)
        except Exception as exc:  # noqa: BLE001 - one request's fault must not stop the others; it is bounded
            self.cannot(p, f"fault:{type(exc).__name__}")

    def cannot(self, p: Pass, why: str) -> None:
        """This step cannot be done now. It is tried again until its time is over, then the request is let go."""
        if p.step == IDLE:
            return
        now, was = self.s.ports.clock.now(), p.get("cannot") or {}
        since = was["since"] if was.get("step") == p.step else now
        p.save(cannot={"step": p.step, "since": since, "why": why})
        self.say(f"{p.request_id} {p.step} cannot: {why}")
        if now - since >= limits.STEP_S:
            p.save(step=IDLE, cannot=None)

    def hold(self, p: Pass, code: str, why: str = "") -> None:
        p.save(step=HELD, held={"code": code, "why": why})
        self.say(f"{p.request_id} held: {code}")

    def told(self, p: Pass, *words: str, **now: Any) -> None:
        """Back to the Lead with these words."""
        p.save(step=LEAD, tell=[*(p.get("tell") or []), *words], **now)

    # -- the seat --

    def beat(self, p: Pass) -> None:
        """Still at it; and what the seat's record holds now, mail that came since among it."""
        got = self.s.seat.sync(p.request_id, p["token"], **self.held_words(p))
        if got.get("ok"):
            matter = got.get("matter_id") or p.get("matter_id")
            now = {"emails": got["emails"], "mail_seq": got["mail_seq"], "correction": got.get("correction") or ""}
            now |= {k: got[k] for k in ("delivered", "origin") if k in got}
            p.save(matter_id=matter, **now)
            if got["state"] != WITH_WORKSPACE and p.step != DELIVER:
                p.save(step=IDLE)
        elif got.get("error") in GONE:
            p.save(step=IDLE)

    @staticmethod
    def held_words(p: Pass) -> dict[str, Any]:
        """Said on every beat of a held request; the seat raises it once. A code it could not take as one is made one:
        a hold that is not heard is a request nobody knows is stuck."""
        if p.step != HELD:
            return {}
        held = p.get("held") or {}
        code = re.sub(r"[^a-z0-9_.:-]", "_", str(held.get("code") or "").lower()).lstrip("_.:-")[:80]
        return {"held": True, "code": code or "held", "why": str(held.get("why") or "")}

    def take(self, p: Pass) -> None:
        got = self.s.seat.take(p.request_id, p["wanted"], f"{self.s.machine}:{p['nonce']}")
        if got.get("ok"):
            self.taken(p, got)
        elif got.get("error") in GONE:
            p.save(step=IDLE)
        else:
            self.cannot(p, str(got.get("error")))

    def taken(self, p: Pass, got: Answer) -> None:
        new = got["mail_seq"] > p.get("told_seq", 0)
        kept = {k: got.get(k) for k in ("token", "pass_n", "mail_seq", "emails", "matter_id", "origin", "follows")}
        kept |= {k: got.get(k) or [] for k in ("already_sent", "refused_before", "delivered")} | {"manifest": None}
        kept["matter_id"] = kept["matter_id"] or p.get("matter_id")
        kept["correction"] = str(got.get("correction") or "")
        if not p.get("lead"):
            p.save(step=LAY, told_seq=0, **kept)
        elif p.get("held") and not new:
            p.save(step=HELD, **kept)  # nothing has changed since it was held
        elif (p.get("lead") or {}).get("running"):
            p.save(step=LEAD, **kept)
        else:
            self.again(p, **kept)

    def again(self, p: Pass, **now: Any) -> None:
        """More came, or the work was not taken: the counts start afresh, the money does not."""
        State(p.home).reopen()
        lead = {**(p.get("lead") or self.fresh()), "silent": 0, "lost": 0, "runs": 0}
        codes = [c for c in now.get("refused_before") or [] if c in ld.REFUSED]
        words = [ld.refused({"error": c}) for c in dict.fromkeys(codes)]
        if ld.ELSEWHERE in codes:
            hm.lay_sent(self.s, p, now["emails"])
        self.told(p, *(words or [ld.GO_ON]), lead=lead, held=None, **now)

    # -- the folder --

    def lay(self, p: Pass) -> None:
        hm.lay(self.s, p)
        self.told(p, ld.first(self.s, p), lead=self.fresh(), **self.caught_up(p))

    @staticmethod
    def caught_up(p: Pass) -> dict[str, Any]:
        return {"told_seq": p["mail_seq"], "told_correction": p.get("correction") or ""}

    @staticmethod
    def fresh() -> dict[str, Any]:
        return {"n": 0, "runs": 0, "session": str(uuid.uuid4()), "usd": 0.0, "running": False, "silent": 0, "lost": 0}

    # -- the Lead --

    def lead(self, p: Pass) -> None:
        if p["lead"]["running"]:
            ended = self.s.leads.ended(self.run(p, "lead", p["lead"]["n"]))
            if ended is None:
                return
            self.heard(p, ended.usd, ended.lost)
        if p.step == LEAD and not p["lead"]["running"] and not self.behind(p):
            self.start(p)

    def behind(self, p: Pass) -> bool:
        """Whether a row of the older route is at work on the same matter or conversation: the pass waits for as long
        as that lasts, which is no fault of its own and is not counted."""
        row = self.s.older.ahead(p) if self.s.older else ""
        if row:
            self.say(f"{p.request_id} waits for {row}")
        return bool(row)

    @staticmethod
    def run(p: Pass, what: str, n: int) -> Path:
        return p.path.parent / "runs" / p.request_id / f"{what}-{n}"

    def left(self, lead: Mapping[str, Any]) -> float:
        """Of what the request may cost."""
        return self.s.lead_usd - lead["usd"]

    def start(self, p: Pass) -> None:
        lead = p["lead"]
        left = self.left(lead)
        if left < limits.LEAD_LEAST_USD:
            return self.hold(p, LEAD_OVER_SPEND)
        if lead["runs"] >= limits.LEAD_RUNS:
            return self.hold(p, LEAD_RUNS_SPENT)
        words, now = list(p.get("tell") or []), {}
        if p["mail_seq"] > p["told_seq"]:
            hm.catch_up(self.s, p)
            words, now = [*words, ld.new_mail(p)], self.caught_up(p)
        (p.home / ld.ANSWER).unlink(missing_ok=True)
        lead = {**lead, "n": lead["n"] + 1, "runs": lead["runs"] + 1, "running": True}
        p.save(lead=lead, tell=[], telling=words, answer=None, manifest=None, **now)
        run = self.run(p, "lead", lead["n"])
        self.s.leads.start(run, "\n\n".join(words), lead["session"], left, limits.LEAD_S)

    def heard(self, p: Pass, usd: float, lost: bool) -> None:
        """A run is over. An answer that can be used is used however the run ended. Nothing is counted before what
        the answer asks for is done, so a tick that dies here is done again."""
        spent = usd > p["lead"]["usd"]
        lead, answer = {**p["lead"], "running": False, "usd": max(usd, p["lead"]["usd"])}, ld.read(self.s, p)
        if answer is not None and answer.raw.get("asks_firm") is True and self.left(lead) >= limits.LEAD_LEAST_USD:
            answer.faults.append(ld.TOO_SOON)
        if lost and answer is None and not spent:
            # It never began: the same words again on the next tick, for as long as a step may take.
            p.save(lead={**lead, "n": lead["n"] - 1, "runs": lead["runs"] - 1}, tell=p["telling"])
            raise hm.NotLaid("lead_not_to_be_had")
        p.save(cannot=None)
        if answer is not None and not answer.faults:
            lead |= {"silent": 0, "lost": 0}
            return self.use(p, answer, lead)
        if answer is not None and p["mail_seq"] > p["told_seq"]:
            return self.told(p, lead=lead)  # its answer was right for the mail it knew
        if lost and answer is None:
            return self.cut_off(p, lead)
        lead["silent"] += 1
        if lead["silent"] >= limits.SILENT_RUNS:
            p.save(lead=lead)
            return self.hold(p, LEAD_SILENT)
        self.told(p, ld.not_in_form(answer.faults) if answer else ld.NO_ANSWER, lead=lead)

    def cut_off(self, p: Pass, lead: dict[str, Any]) -> None:
        lead["lost"] += 1
        if lead["lost"] >= limits.LOST_RUNS:
            p.save(lead=lead)
            return self.hold(p, LEAD_LOST)
        again = [w for w in p["telling"] if w != ld.CUT_OFF]
        self.told(p, ld.CUT_OFF, *again, lead=lead)

    def use(self, p: Pass, answer: ld.Answer, lead: dict[str, Any]) -> None:
        if answer.say == ld.LAY:
            return self.lay_out(p, answer.raw, lead)
        now = {"lead": lead, "answer": answer.raw, "manifest": None}
        if answer.work:
            ld.write_result(p, answer.raw)
            hm.lay_row(self.s, p)
            p.save(step=CHECK, check={"n": lead["n"], "started": False, "lost": 0}, **now)
        else:
            p.save(step=DELIVER, **now)

    def lay_out(self, p: Pass, raw: Mapping[str, Any], lead: dict[str, Any]) -> None:
        """The matter settled with the seat, and the shelf and lines of the kinds it named."""
        matter = str(raw.get("matter_id") or "")
        if matter and matter != p.get("matter_id"):
            got = self.s.seat.matter(p.request_id, p["token"], matter)
            if got.get("error") == "outside_failed" and str(got.get("code")).startswith("no_such"):
                return self.told(p, ld.no_such("the matter", str(got["code"])), lead=lead)
            if not got.get("ok"):
                raise hm.NotLaid(str(got.get("error")))
            p.save(matter_id=matter)
        hm.lay_matter(self.s, p)
        kinds = [str(k) for k in raw.get("kinds") or []]
        try:
            hm.lay_shelf(self.s, p, kinds, str(raw.get("signer") or ""))
        except hm.NotSettled as exc:
            return self.told(p, ld.no_such("who signs", exc.code), lead=lead)
        hm.lay_lines(self.s, p)
        hm.lay_row(self.s, p)
        self.told(p, ld.laid(p), lead=lead)

    # -- the check --

    def check(self, p: Pass) -> None:
        check, attempt = p["check"], str(p["check"]["n"])
        run = self.run(p, "check", check["n"])
        if check["started"]:
            if self.s.checks.ended(run) is None:
                return
            if (got := State(p.home).ending()).get("attempt") == attempt and got["ending"] != flow.WAITING:
                return self.checked(p, got)
            check = {**check, "lost": check["lost"] + 1}
            if check["lost"] >= limits.LOST_RUNS:
                return self.hold(p, CHECK_LOST)
        p.save(check={**check, "started": True})
        self.s.checks.start(run, p.home, attempt, limits.CHECK_S)

    def checked(self, p: Pass, got: Mapping[str, Any]) -> None:
        if got["ending"] == flow.SEND_BACK:
            return self.told(p, ld.sent_back(got["findings"]))
        if p["mail_seq"] > p["told_seq"]:
            State(p.home).reopen()
            return self.told(p)
        if got["ending"] != flow.READY:
            return self.hold(p, got["code"], got["why"])
        holds, flags = wiring.proven(self.s, p.home)
        p.save(flags=[asdict(f) for f in flags])
        if holds:
            return self.hold(p, holds[0].code, ", ".join(holds[0].entry_ids))
        p.save(step=DELIVER, acted=False)

    def held(self, p: Pass) -> None:
        if p["mail_seq"] > p["told_seq"]:
            self.again(p)

    # -- back to the seat --

    def deliver(self, p: Pass) -> None:
        if p.get("manifest") is None:
            if p["mail_seq"] > p["told_seq"]:
                State(p.home).reopen()
                return self.told(p)
            if not self.acted(p):
                return None
            made = ld.manifest(p, p["answer"])
            if ld.Answer(raw=p["answer"]).work and not self.ready(p, made):
                return self.hold(p, NOT_READY)
            p.save(manifest=made)
        got = self.send(p, p["manifest"])
        if got.get("ok") or got.get("error") == "result_already_accepted":
            self.accepted(p)
        else:
            self.refused(p, got)
        return None

    @staticmethod
    def ready(p: Pass, made: Mapping[str, Any]) -> bool:
        """The gate: these very files and this very reply."""
        reply = hashlib.sha256(made["reply_text"].encode()).hexdigest()
        return may_file(p.home, [i["sha256"] for i in made["items"]], reply)

    def acted(self, p: Pass) -> bool:
        """Whether what the work does to the matter's own files is done, and seen to be. The reply says it was."""
        acts = p["answer"].get("acts") or []
        if not acts:
            return True
        if self.s.act is None:
            self.hold(p, NO_ACTS)
            return False
        if not p.get("acted"):
            if code := self.s.act(p, acts):
                self.hold(p, code)
                return False
            p.save(acted=True)
        row = hm.read_json(p.home / "row.json") or {}
        got = flow.after_act(p.home, self.s.ports, listed=self.s.parts_for(row).listed, row=row)
        if got.ending == flow.HOLD:
            self.hold(p, got.code, got.why)
        return got.ending == flow.DONE

    def send(self, p: Pass, made: Mapping[str, Any]) -> Answer:
        files = (hm.read_json(p.home / "result.json") or {}).get("files") or []
        for item, f in zip(made["items"], files, strict=False):
            got = self.s.seat.blob(p.request_id, p["token"], item["sha256"], Path(f["path"]))
            if not got.get("ok") and got.get("error") != "wrong_state":  # taken already: the result says so
                return got
        return self.s.seat.result(p.request_id, p["token"], dict(made))

    def refused(self, p: Pass, got: Answer) -> None:
        code = str(got.get("error"))
        self.say(f"{p.request_id} not taken: {code}")
        if code in GONE:
            p.save(step=IDLE)
        elif code == "new_mail":
            p.save(manifest=None)
            self.beat(p)
        elif code == "mail_being_sorted":
            p.save(cannot=None)  # nothing is wrong with the work: the same result again on the next tick
        elif code == "not_those_bytes":
            self.hold(p, NOT_READY)
        elif code in ld.REFUSED:
            if code == ld.ELSEWHERE:
                hm.lay_sent(self.s, p, p["emails"])
            self.told(p, ld.refused(got), manifest=None)
            self.beat(p)  # it may have been refused for good
        else:
            self.cannot(p, code)

    # -- taken --

    def accepted(self, p: Pass) -> None:
        """What is still to be kept of it is written down apart: the request may come back, with more work, first."""
        raw = p["answer"]
        owed = {k: raw[k] for k in ("corrections", "withdraws") if raw.get(k)}
        if ld.Answer(raw=raw).work:
            files = (hm.read_json(p.home / "result.json") or {}).get("files") or []
            hm.write_json(p.home / "delivered.json", [{"file_id": f["revises"]} for f in files if f.get("revises")])
            owed["proposed"] = State(p.home).ending().get("proposed") or []
        p.save(step=SETTLE, accepted=self.s.ports.clock.now(), owed=owed)
        self.keep(p)

    def keep(self, p: Pass) -> None:
        """The corrections and the habits of taken work, to the Profile. One that cannot be had is asked again on
        every tick, whatever the request itself is doing."""
        owed = p.get("owed")
        if not owed:
            return
        try:
            if "corrections" in owed or "withdraws" in owed:
                p.save(not_kept=wiring.refusals(wiring.correct(self.s, p, owed)))
            wiring.propose(self.s, owed.get("proposed") or [])
        except Exception as exc:  # noqa: BLE001 - the Profile's fault must not hold up the request; it is bounded
            self.say(f"{p.request_id} not kept yet: {type(exc).__name__}")
            if self.s.ports.clock.now() - p["accepted"] < limits.SETTLE_S:
                return
        p.save(owed=None)

    def settle(self, p: Pass) -> None:
        got = self.s.seat.sync(p.request_id, p["token"])
        over = got.get("ok") and got["state"] == CLOSED
        if over:
            Memory(self.s.memory).close(p.home.name)
            shutil.rmtree(hm.side(p), ignore_errors=True)  # a paid reading under way ends itself: it is not in hand
            hm.over(p, self.s.ports.clock.now())
        if over or got.get("error") in GONE or self.s.ports.clock.now() - p["accepted"] >= limits.SETTLE_S:
            p.save(step=IDLE)


def main() -> int:
    """What it prints is codes and ids: an exception's own words may be a client's, and only its type is said."""
    try:
        setup = wiring.live()
        if setup is None:
            print("ops-control: this workspace has no control set up")
            return 0
        Tick(setup, print)()
    except Exception as exc:  # noqa: BLE001 - a program run every minute: the next run is the retry
        print(f"ops-control: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

__all__ = ["Tick", "main"]
