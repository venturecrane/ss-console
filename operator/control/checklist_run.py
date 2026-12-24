"""Runs the property list over one piece of finished work. Knows no property: each row names its own callable.

WHAT A ROW'S CALLABLE IS (``runs`` in control/checklist.toml). Its module and name are looked up when the row is
run, so a new one is added by writing it.

    code:       def name(ctx: Ctx, row: Property) -> list[Found]
    reasoning:  def name(ctx: Ctx, row: Property, answers: tuple[dict, ...]) -> list[Ask | Found]
    reading:    def name(problem: str) -> bool        # False when that problem breaks the row

- Always at least one entry. An empty list is a fault, never a pass: say ``Found("met")``.
- ``Found.status`` is "met", "broken" or "not_verified"; the last carries one of the row's own
  ``not_verified_when`` codes. The callable never decides an outcome. ``Found.item`` is stable from one attempt to
  the next: rounds are counted per property and item.
- Every ``Item`` of a reasoning row's asks carries ``row.id`` and an ``item`` of its own. Material a quote may come
  from is labelled ``asking.label(file, place)``.
- A reasoning callable is called again with the answers so far, up to :data:`ASK_ROUNDS` times, and may ask more (a
  second reading of one item, a page asked for). For one item asked twice, "broken" stands.
- Both kinds are called from the top on every tick, so the same work must give the same ``ask_id``.

WHAT THE RUNNER DOES WITH A READING. Its planted copies are judged first (:class:`Plants`): a reading that missed one
is void and is put once to the other model; missed again, its items are not verified. Every "broken" is then put to
the other model and stands only if that model says so too. A finding the lead answered with a quote
(``result.json`` ``kept``) is settled by one more read (:class:`Rebuttals`).

THE MONEY is one sum per request, over all its rounds, each read priced at what such a read usually costs. What does
not fit is left not verified, the property worth least first. It never holds the work.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from control import checklist as cl
from control.asking import ANSWERS, MALFORMED, NOT_SHOWN, UNFINISHED, Asking, Stop, put_again
from control.ports import Ask, Ports
from control.state import Outcome, State

#: On which attempt the same finding holds: the lead has had two to fix it.
HOLD_ON_ROUND = 3
#: How many times a reasoning row may be asked for its asks.
ASK_ROUNDS = 3

PASS, NOT_VERIFIED = "pass", "not_verified"
#: The hold code when a finding outlived its rounds; any other hold of the checklist's has the property's own id.
PROPERTY_NOT_MET = "property_not_met"
#: Why a property is not verified, beside its row's own codes: the money was spent; its readers missed what was
#: planted; its callable is not written yet (work with one of these is never ready to file for real).
OVER_SPEND, READ_NOT_TRUSTED, NOT_BUILT = "over_spend", "read_not_trusted", "not_built"


class Fault(Exception):
    """The control itself is at fault: nothing is filed, and it is tried again until the bound."""


@dataclass(frozen=True)
class Filed:
    path: Path
    name: str
    sha256: str  # "" when the file could not be read


@dataclass(frozen=True)
class Ctx:
    """What a row reads."""

    row_home: Path
    row: Mapping[str, Any]  # the request's own row
    result: Mapping[str, Any]  # the lead's result.json; empty when it could not be read
    files: tuple[Filed, ...]
    bytes: str  # the files and the reply, as one sha256
    work: str  # the same with all else the result says
    ports: Ports
    sent_back: tuple[dict[str, Any], ...] = ()  # the findings this work answers; the files as they were: ``sent``
    sent: Path | None = None
    not_verified: tuple[NotVerified, ...] = ()  # filled for the "last" rows

    @property
    def reply(self) -> str:
        return str(self.result.get("message") or "")

    @property
    def reply_sha256(self) -> str:
        return hashlib.sha256(self.reply.encode()).hexdigest()

    @property
    def kept(self) -> dict[str, dict[str, Any]]:
        """The findings the lead answered in place of a change: ``{"finding": <id>, "because": {...}}`` by id."""
        given = self.result.get("kept")
        rows = given if isinstance(given, list) else []
        return {str(k.get("finding")): k for k in rows if isinstance(k, dict)}

    @property
    def acts(self) -> list[Any]:
        return list(self.result.get("acts") or [])


@dataclass(frozen=True)
class NotVerified:
    property: str
    item: str
    says: str
    code: str
    why: str = ""  # what the row could not settle, and in which file: for the Supervisor
    file: str = ""


@dataclass(frozen=True)
class Found:
    status: str  # "met" | "broken" | "not_verified"
    item: str = ""
    code: str = ""  # of a not_verified
    file: str = ""
    place: str = ""
    quote: str = ""
    why: str = ""


class Plants(Protocol):
    """control/plants_gate.py. Both give the same for the same asks, every time they are called."""

    def plant(self, row: cl.Property, asks: Sequence[Ask], read: int) -> list[Ask]:
        """Copies of some of a row's asks with known errors in them, each under an ``ask_id`` of its own; new errors
        for the second ``read``. At least one."""
        ...

    def missed(
        self, row: cl.Property, asks: Sequence[Ask], read: int, answers: Mapping[str, list[dict[str, Any]]]
    ) -> set[str]:
        """The ``ask_id`` of each of ``asks`` not to be trusted, from the copies' answers, judged per document."""
        ...


class Rebuttals(Protocol):
    """control/rebuttals.py."""

    def tie_break(self, ctx: Ctx, row: cl.Property, found: Found, kept: Mapping[str, Any]) -> Ask | None:
        """One ask of the same property and item with the lead's quote beside it; None when the quote is not there."""
        ...


@dataclass
class Checked:
    """How far the checklist got: ``ending`` is "" when every row passed or is not verified."""

    ending: str = ""  # "" | "send_back" | "hold"
    code: str = ""
    outcomes: list[Outcome] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    not_verified: list[NotVerified] = field(default_factory=list)
    does_not_apply: list[tuple[str, str]] = field(default_factory=list)  # (property, item), for the Supervisor
    #: What each reasoning property's readers answered, as it was settled, by the property.
    answers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def load_work(row_home: Path, ports: Ports, row: Mapping[str, Any]) -> Ctx:
    """The lead's result and the bytes it names. What cannot be read is left empty, for the row that asks about it."""
    try:
        raw = (row_home / "result.json").read_bytes()
        result = json.loads(raw)
    except (OSError, ValueError):
        raw, result = b"", {}
    result = result if isinstance(result, dict) else {}
    entries = result.get("files")
    files = []
    for entry in entries if isinstance(entries, list) else []:
        entry = entry if isinstance(entry, dict) else {}
        path = Path(str(entry.get("path") or ""))
        try:
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            sha = ""
        files.append(Filed(path, str(entry.get("name") or path.name), sha))
    said = "\0".join([str(result.get("message") or ""), *(f"{f.name}\0{f.sha256}" for f in files)]).encode()
    both, work = hashlib.sha256(said).hexdigest(), hashlib.sha256(raw + said).hexdigest()
    return Ctx(row_home, row, result, tuple(files), both, work, ports)


# -- the "reading" rows: they judge the readers ---------------------------------------------------------------


def answered_in_form(problem: str) -> bool:
    return problem != MALFORMED


def finished(problem: str) -> bool:
    return problem != UNFINISHED


def reading_failed(listed: cl.Checklist, problem: str) -> Outcome:
    """The outcome of the row this problem breaks: a hold, since the lead can mend no reader."""
    for row in listed.rows(cl.READING, cl.CODE):
        judge = cl.built(row)
        if judge is not None and not judge(problem):
            return Outcome(row.id, "", cl.HOLD, "code")
    raise Fault(f"no_row_for_{problem}")


def finding_id(property_id: str, item: str) -> str:
    return f"{property_id}:{item}"


# -- the run --------------------------------------------------------------------------------------------------

_Said = dict[str, dict[str, Found]]  # by property, then item


class _Read(NamedTuple):
    """One ask a reader can be trusted on, what it said, and the model that has not read it yet."""

    ask: Ask
    answers: list[dict[str, Any]]
    other: str


_Got = dict[str, list[dict[str, Any]]]  # each ask's answers, by its id


def _not_shown(answers: Iterable[dict[str, Any]]) -> bool:
    return any(a["answer"] == NOT_SHOWN for a in answers)


def _unshown(answers: Iterable[dict[str, Any]]) -> dict[str, Found]:
    return {a["item"]: Found(NOT_VERIFIED, a["item"], NOT_SHOWN, why=a["why"]) for a in answers}


@dataclass
class Run:
    listed: cl.Checklist
    asking: Asking
    state: State
    attempt: str
    budget_usd: float
    second_model: str
    plants: Plants | None = None
    rebuttals: Rebuttals | None = None
    allow_unbuilt: bool = False
    reply_only: bool = False

    def __call__(self, ctx: Ctx) -> Checked:
        """Rows in order, code before reasoning: nothing is paid for while a code row fails. Raises ``NotYet`` while
        a reader works, and :class:`Fault` or a row's own error when the control could not do its part."""
        done = Checked()
        lists = (cl.DOCUMENT, cl.ACT) if ctx.acts else (cl.DOCUMENT,)
        for when in (cl.FIRST, cl.MAIN, cl.LAST):
            for check in (cl.CODE, cl.REASONING):
                rows = [r for r in self.listed.rows(when, check, lists) if r.reply or not self.reply_only]
                now = replace(ctx, not_verified=tuple(done.not_verified))
                try:
                    found = self._code(now, rows) if check == cl.CODE else self._reasoning(now, rows, done)
                    self._settle(now, done, found)
                except Stop as stop:
                    held = reading_failed(self.listed, stop.problem)
                    done.outcomes.append(held)
                    done.ending, done.code = cl.HOLD, held.property
                if done.ending:
                    return done
        return done

    def acted(self, ctx: Ctx) -> Checked:
        """The rows about an act once it was done, by code alone."""
        done = Checked()
        self._settle(ctx, done, self._code(ctx, self.listed.rows(cl.ACTED, cl.CODE, (cl.ACT,))))
        return done

    def _built(self, row: cl.Property) -> Any:
        runs = cl.built(row)
        if runs is None and not self.allow_unbuilt:
            raise Fault(f"not_built:{row.id}")
        return runs

    def _code(self, ctx: Ctx, rows: Sequence[cl.Property]) -> list[tuple[cl.Property, Found]]:
        out = []
        for row in rows:
            runs = self._built(row)
            found = runs(ctx, row) if runs else [Found(NOT_VERIFIED, code=NOT_BUILT)]
            if not found:
                raise Fault(f"said_nothing:{row.id}")
            out += [(row, f) for f in found]
        return out

    # -- reasoning --

    def _reasoning(self, ctx: Ctx, rows: Sequence[cl.Property], done: Checked) -> list[tuple[cl.Property, Found]]:
        """Every row's asks go out together, then each row may ask more with what came back."""
        said: _Said = {row.id: {} for row in rows}
        answers: dict[str, list[dict[str, Any]]] = {row.id: [] for row in rows}
        seen: set[str] = set()
        for _ in range(ASK_ROUNDS):
            new: dict[str, list[Ask]] = {}
            for row in rows:
                runs = self._built(row)
                got = runs(ctx, row, tuple(answers[row.id])) if runs else [Found(NOT_VERIFIED, code=NOT_BUILT)]
                said[row.id].update({g.item: g for g in got if isinstance(g, Found)})
                if asks := [g for g in got if isinstance(g, Ask) and g.ask_id not in seen]:
                    new[row.id] = asks
                    if any(i.property != row.id for a in asks for i in a.items) or not all(a.items for a in asks):
                        raise Fault(f"asked_for_another:{row.id}")
            if not new:
                break
            seen.update(a.ask_id for asks in new.values() for a in asks)
            for row_id, given in self._confirmed(ctx, rows, self._trusted(ctx, rows, new, said), said).items():
                answers[row_id] += given
        else:
            raise Fault("asks_without_end")
        for row in rows:
            self._heard(row, answers[row.id], said[row.id], done)
            done.answers[row.id] = answers[row.id]
        return [(row, f) for row in rows for f in said[row.id].values()]

    def _heard(self, row: cl.Property, answers: list[dict[str, Any]], said: dict[str, Found], done: Checked) -> None:
        if any(f.code == OVER_SPEND for f in said.values()):
            said.clear()  # part of it was never read: none of it is called read
            said[""] = Found(NOT_VERIFIED, code=OVER_SPEND)
            return
        for a in answers:
            earlier, status = said.get(a["item"]), "broken" if a["answer"] == "broken" else "met"
            if earlier is None or earlier.status == "met" or (earlier.status, status) == (NOT_VERIFIED, "broken"):
                # an item asked about in parts is met only when every part of it was read
                said[a["item"]] = Found(status, a["item"], "", a["file"], a["place"], a["quote"], a["why"])
            if a["answer"] == "does_not_apply":
                done.does_not_apply.append((row.id, a["item"]))
        if not said:
            raise Fault(f"said_nothing:{row.id}")

    def _room(self) -> float:
        return self.budget_usd - self.state.spent(self.asking.step)

    def _afford(self, ctx: Ctx, rows: Sequence[cl.Property], new: dict[str, list[Ask]], said: _Said) -> None:
        """Leaves out of ``new``, worth least first, every row whose asks the request's money does not cover."""
        left = self.state.unread(ctx.work)
        room = self._room()
        price = {i: self.asking.price(asks) for i, asks in new.items() if i not in left}
        for row in sorted(rows, key=lambda r: r.worth):
            if sum(price.values()) <= room:
                break
            if price.get(row.id):  # one with nothing left to pay for is not made cheaper by leaving it
                del price[row.id]
                left = self.state.unread(ctx.work, [row.id])
        for row_id in [i for i in new if i in left]:
            del new[row_id]
            said[row_id][""] = Found(NOT_VERIFIED, code=OVER_SPEND)

    def _trusted(
        self, ctx: Ctx, rows: Sequence[cl.Property], new: dict[str, list[Ask]], said: _Said
    ) -> dict[str, list[_Read]]:
        """What was read by a reader that caught what was planted; the rest, read twice in vain, is said so."""
        out: dict[str, list[_Read]] = {}
        by_id = {r.id: r for r in rows}
        left = {i: [(a, self.second_model) for a in asks] for i, asks in new.items()}
        for read in (1, 2):
            wanted, copies, got = self._shown(ctx, rows, left, said, read)
            asks = {i: [a for a, _ in pairs] for i, pairs in left.items()}
            missed: dict[str, list[Ask]] = {}
            for i in wanted:
                bad = self.plants.missed(by_id[i], asks[i], read, got) if self.plants and copies[i] else set()
                out.setdefault(i, []).extend(_Read(a, got[a.ask_id], o) for a, o in left[i] if a.ask_id not in bad)
                if again := [a for a in asks[i] if a.ask_id in bad]:
                    missed[i] = again
            if read == 1:
                left = {
                    i: [(put_again(a, self.second_model, a.items), a.model_key) for a in m] for i, m in missed.items()
                }
                continue
            for i, m in missed.items():
                said[i].update({t.item: Found(NOT_VERIFIED, t.item, READ_NOT_TRUSTED) for a in m for t in a.items})
        return out

    def _shown(
        self, ctx: Ctx, rows: Sequence[cl.Property], left: dict[str, list[tuple[Ask, str]]], said: _Said, read: int
    ) -> tuple[dict[str, list[Ask]], dict[str, list[Ask]], _Got]:
        """One read of what is left, with its planted copies. An ask with a page nobody can draw leaves ``left``, its
        items not verified, and the errors are planted in the others: a copy of it would show no reader to be good."""
        by_id = {r.id: r for r in rows}
        while True:
            copies = {i: self._copies(by_id[i], [a for a, _ in pairs], read) for i, pairs in left.items()}
            wanted = {i: [*(a for a, _ in pairs), *copies[i]] for i, pairs in left.items()}
            self._afford(ctx, rows, wanted, said)
            got = self.asking.read(a for row in wanted.values() for a in row)
            unseen = {i: [a for a, _ in left[i] if _not_shown(got[a.ask_id])] for i in wanted}
            if not any(unseen.values()):
                return wanted, copies, got
            for i, gone in unseen.items():
                said[i].update(_unshown(x for a in gone for x in got[a.ask_id]))
                left[i] = [(a, o) for a, o in left[i] if a not in gone]
                if not left[i]:
                    del left[i]

    def _copies(self, row: cl.Property, asks: list[Ask], read: int) -> list[Ask]:
        if not row.plants:
            return []
        if self.plants is None:
            raise Fault("not_built:plants")
        copies = self.plants.plant(row, asks, read)
        if not copies or {c.ask_id for c in copies} & {a.ask_id for a in asks}:
            raise Fault(f"not_planted:{row.id}")
        return copies

    def _confirmed(
        self, ctx: Ctx, rows: Sequence[cl.Property], read: dict[str, list[_Read]], said: _Said
    ) -> dict[str, list[dict[str, Any]]]:
        """The answers by property, each "broken" the other model does not bear out turned to "met"."""
        second: dict[str, list[Ask]] = {}
        of: dict[str, str] = {}  # the first reader's ask each came from
        for i, reads in read.items():
            for r in reads:
                broken = {a["item"] for a in r.answers if a["answer"] == "broken"}
                if broken:
                    again = put_again(r.ask, r.other, [t for t in r.ask.items if t.item in broken])
                    second.setdefault(i, []).append(again)
                    of[again.ask_id] = r.ask.ask_id
        self._afford(ctx, rows, second, said)
        got = self.asking.read(a for asks in second.values() for a in asks)
        # What only the first reader was shown is not borne out, and not cleared either.
        gone = {(of[k], a["item"]) for k, given in got.items() for a in given if a["answer"] == NOT_SHOWN}
        for i, asks in second.items():
            said[i].update(_unshown(a for r in asks for a in got.get(r.ask_id, []) if a["answer"] == NOT_SHOWN))
        stands = {(a["property"], a["item"]) for given in got.values() for a in given if a["answer"] == "broken"}
        return {
            i: [
                a if a["answer"] != "broken" or (i, a["item"]) in stands else {**a, "answer": "met"}
                for r in reads
                for a in r.answers
                if (r.ask.ask_id, a["item"]) not in gone
            ]
            for i, reads in read.items()
        }

    # -- outcomes --

    def _settle(self, ctx: Ctx, done: Checked, found: Sequence[tuple[cl.Property, Found]]) -> None:
        """Each finding to its one outcome."""
        for row, f in found:
            by = "code" if row.check == cl.CODE else "checker"
            if f.status == "broken" and not self._answered_back(ctx, row, f):
                self._broken(done, row, f, by)
            elif f.status in ("met", "broken"):
                done.outcomes.append(Outcome(row.id, f.item, PASS, by))
            elif f.status == NOT_VERIFIED:
                own = (OVER_SPEND, READ_NOT_TRUSTED, NOT_SHOWN) if row.check == cl.REASONING else ()
                if f.code not in (*row.not_verified_when, *own, *([NOT_BUILT] if self.allow_unbuilt else [])):
                    raise Fault(f"may_not_be_unverified:{row.id}")
                done.outcomes.append(Outcome(row.id, f.item, NOT_VERIFIED, by))
                done.not_verified.append(NotVerified(row.id, f.item, row.says, f.code, f.why, f.file))
            else:
                raise Fault(f"unknown_status:{row.id}")

    def _answered_back(self, ctx: Ctx, row: cl.Property, f: Found) -> bool:
        """Whether the lead's quote against this finding won its one more read."""
        kept = ctx.kept.get(finding_id(row.id, f.item))
        if kept is None or self.rebuttals is None:
            return False
        ask = self.rebuttals.tie_break(ctx, row, f, kept)
        if ask is None or self.asking.price([ask]) > self._room():
            return False
        return all(a["answer"] in ANSWERS and a["answer"] != "broken" for a in self.asking.read([ask])[ask.ask_id])

    def _broken(self, done: Checked, row: cl.Property, f: Found, by: str) -> None:
        nth, outcome, code, key = 1, row.on_fail, row.id, finding_id(row.id, f.item)
        counted = row.when != cl.FIRST and row.on_fail == cl.SEND_BACK
        if counted:
            nth = self.state.failed(key, self.attempt)
            if nth >= HOLD_ON_ROUND:
                outcome, code = cl.HOLD, PROPERTY_NOT_MET
        done.outcomes.append(Outcome(row.id, f.item, outcome, by, nth, f.quote))
        done.findings.append({
            "id": key, "property": row.id, "says": row.says, "item": f.item, "file": f.file, "place": f.place,
            "quote": f.quote, "why": f.why, "round": nth, "counted": counted, "by": by,
        })  # fmt: skip
        if outcome == cl.HOLD and done.ending != cl.HOLD:
            done.ending, done.code = cl.HOLD, code
        done.ending = done.ending or cl.SEND_BACK


__all__ = [
    "HOLD_ON_ROUND",
    "NOT_BUILT",
    "OVER_SPEND",
    "PROPERTY_NOT_MET",
    "READ_NOT_TRUSTED",
    "Checked",
    "Ctx",
    "Fault",
    "Filed",
    "Found",
    "NotVerified",
    "Plants",
    "Rebuttals",
    "Run",
    "answered_in_form",
    "finding_id",
    "finished",
    "load_work",
    "reading_failed",
]
