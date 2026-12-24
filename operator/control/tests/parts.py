"""Invented rows, plants and Supervisor for the skeleton's tests: no real property, matter or person."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from control import checklist as cl
from control import checklist_run as cr
from control import flow
from control.asking import label, put_again
from control.items.code_result import PAPERS
from control.ports import Answered, Ask, Item, Limit, Ports
from control.reasoners.scripted import Saved, Scripted
from control.supervisor_memory import ProposedLine
from workrunner.standins.clock import ManualClock
from workrunner_adapters.check_questions import Material

HERE = "control.tests.parts"
LIMIT = Limit(usd=0.10, wall_s=60, rounds=1)
SECOND = "second"
LIMITS = flow.Limits(checklist_usd=1.0, supervisor_usd=5.0, second_model=SECOND)
WORDS = "The blue ledger was signed on a Tuesday."


# -- the rows' callables (named by ``runs``) --


def grey_ink(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    """Broken while the document says "grey"."""
    bad = any(b"grey" in f.path.read_bytes() for f in ctx.files)
    return [cr.Found("broken", quote="grey", why="it is grey") if bad else cr.Found("met")]


def each_shade(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    words = b" ".join(f.path.read_bytes() for f in ctx.files).decode()
    return [cr.Found("broken" if shade in words else "met", item=shade) for shade in ("grey", "ash", "fawn")]


def sees_sent(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    """Holds the flow up unless a sent-back piece of work comes with its findings and its files as they were."""
    if ctx.sent is None:
        return [cr.Found("met")]
    before = [p.read_text(encoding="utf-8") for p in ctx.sent.iterdir()]
    return [cr.Found("met")] if before == ["grey"] and ctx.sent_back[0]["quote"] == "grey" else []


def no_input(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    return [cr.Found("not_verified", code="nothing_to_read")]


def silent(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    return []


def bare(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    """What code cannot settle of the one file."""
    return [cr.Found("not_verified", "a.docx", "nothing_to_read", "a.docx", why="the ink is thin")]


def done_or_not(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    """An act was done when it says so; one that says nothing cannot be read back."""
    said = [str(a["done"]) for a in ctx.acts]
    return [cr.Found("met" if s == "yes" else "broken", f"act {n}", quote="not there") for n, s in enumerate(said)]


def crashes(ctx: cr.Ctx, row: cl.Property) -> list[cr.Found]:
    raise KeyError("words of a client")


def the_ask(row_id: str) -> Ask:
    material = [Material(kind="text", label=label("a.docx", "P1"), text=WORDS)]
    items = [Item(row_id, "one", "Is it signed?"), Item(row_id, "two", "Is it blue?")]
    return Ask("checker", f"ask-{row_id}", items, material, "items/1", LIMIT, "first")


def reads(ctx: cr.Ctx, row: cl.Property, answers: tuple[dict[str, Any], ...]) -> list[Ask | cr.Found]:
    return [the_ask(row.id)]


def reads_two(ctx: cr.Ctx, row: cl.Property, answers: tuple[dict[str, Any], ...]) -> list[Ask | cr.Found]:
    first = the_ask(row.id)
    return [first, replace(first, ask_id="other", items=[Item(row.id, "three", "Is it a ledger?")])]


def reads_in_parts(ctx: cr.Ctx, row: cl.Property, answers: tuple[dict[str, Any], ...]) -> list[Ask | cr.Found]:
    first = the_ask(row.id)
    return [first, replace(first, ask_id="other", items=first.items[:1])]


class Plants:
    def __init__(self, misses: int) -> None:
        self.misses = misses

    def plant(self, row: cl.Property, asks: Sequence[Ask], read: int) -> list[Ask]:
        more = "" if not asks or asks[0].ask_id.startswith("ask-") or read > 1 else f"-{asks[0].ask_id}"
        return [replace(a, ask_id=f"planted-{read}{more}") for a in asks[:1]]

    def missed(
        self, row: cl.Property, asks: Sequence[Ask], read: int, answers: Mapping[str, list[dict[str, Any]]]
    ) -> set[str]:
        return {a.ask_id for a in asks} if read <= self.misses else set()


class Rebuttals:
    def tie_break(self, ctx: cr.Ctx, row: cl.Property, found: cr.Found, kept: Mapping[str, Any]) -> Ask | None:
        if kept["because"]["quote"] not in WORDS:
            return None
        item = Item(row.id, found.item, "Is it so, with what the lead quotes?")
        return replace(the_ask(row.id), ask_id=f"tie-{row.id}-{found.item}", items=[item])


class Supervisor:
    def __init__(self, *habits: str) -> None:
        self.habits, self.remembered = habits, 0
        self.told: cr.Checked | None = None

    def remember(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> list[ProposedLine]:
        self.remembered += 1
        return [ProposedLine(ctx.row_home.name, "a.docx", "P1", says) for says in self.habits]

    def ask(self, ctx: cr.Ctx, done: cr.Checked, earlier: list[list[dict[str, Any]]]) -> Ask:
        self.told = done
        return Ask("supervisor", f"read-{len(earlier) + 1}", [], ctx.row_home, "verdict/1", LIMIT, "third")

    def findings(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
        return None if any("mark" not in f for f in got.answers) else got.answers


# -- the answers --


def said(row_id: str, item: str, answer: str = "met", quote: str = "") -> dict[str, Any]:
    place = "P1" if quote else ""
    file = "a.docx" if quote else ""
    return {"property": row_id, "item": item, "answer": answer, "file": file, "place": place, "quote": quote, "why": ""}


def record(ask_id: str, answers: list[dict[str, Any]], status: str = "answered", takes_s: float = 0.0) -> Saved:
    return Saved(Answered(ask_id, status, answers, 0.01), takes_s)


def both(row_id: str, ask_id: str = "") -> Saved:
    return record(ask_id or f"ask-{row_id}", [said(row_id, "one"), said(row_id, "two")])


def second(row_id: str, *items: str) -> str:
    """The id of the row's ask, these items of it, put to the second model."""
    ask = the_ask(row_id)
    return put_again(ask, SECOND, [i for i in ask.items if i.item in items]).ask_id


def verdict(read: int, *findings: dict[str, Any]) -> Saved:
    return record(f"read-{read}", list(findings))


# -- the world --


def prop(row_id: str, runs: str, **over: Any) -> cl.Property:
    base: dict[str, Any] = {
        "check": cl.CODE, "on_fail": cl.SEND_BACK, "not_verified_when": (), "plants": False, "list": cl.DOCUMENT,
        "when": cl.MAIN, "reply": False, "worth": 0,
    }  # fmt: skip
    return cl.Property(id=row_id, says="It is so", runs=runs if ":" in runs else f"{HERE}:{runs}", **{**base, **over})


def judges() -> list[cl.Property]:
    """The shipped rows that judge the readers."""
    return cl.load().rows(cl.READING, cl.CODE)


def listed(*rows: cl.Property) -> cl.Checklist:
    return cl.Checklist(1, (*rows, *judges()), "sha-of-the-list")


class World:
    """One request's row home, its clock and its saved answers; ``tick`` runs the flow once."""

    def __init__(self, home: Path, *rows: cl.Property, answers: tuple[Saved, ...] = (), misses: int = 0) -> None:
        self.home = home
        self.clock = ManualClock(home.parent / "clock.db")
        self.reasoner = Scripted(answers, self.clock)
        none: Any = None
        self.ports = Ports(none, none, self.reasoner, self.clock)
        self.parts = flow.Parts(listed(*rows), Plants(misses), Rebuttals(), Supervisor())
        self.attempt = 0
        self.limits = LIMITS
        home.mkdir(parents=True, exist_ok=True)
        self.work("blue")

    def work(
        self, text: str, *kept: dict[str, Any], message: str = "It is filed.", form: str = "new_document",
        acts: Sequence[dict[str, Any]] = (),
    ) -> str:  # fmt: skip
        """The lead says it is done: with this document, or with none where the form (code_result.py) names none."""
        self.attempt += 1
        document = self.home / "a.docx"
        document.write_text(text, encoding="utf-8")
        files = [{"path": str(document), "name": "a.docx"}] if form in PAPERS else []
        result = {"form": form, "message": message, "files": files, "kept": list(kept), "acts": list(acts)}
        (self.home / "result.json").write_text(json.dumps(result), encoding="utf-8")
        return hashlib.sha256(document.read_bytes()).hexdigest()

    def tick(self, **over: Any) -> flow.Ending:
        over = {"parts": self.parts, **over}
        return flow.run(self.home, self.ports, self.limits, attempt=str(self.attempt), **over)

    def outcome(self) -> dict[str, Any]:
        return json.loads((self.home / "control" / "outcome.json").read_text(encoding="utf-8"))

    @property
    def ready(self) -> Path:
        return self.home / "control" / "ready.json"
