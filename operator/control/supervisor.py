"""The Supervisor: one cold read of the whole finished work, as a person watching every delivery would read it.

It is started by the flow only once the Checklist passed these exact bytes. Code lays out what it reads
(supervisor_inputs.py), hands it one brief (supervisor_brief.md, where all the judgment is) and believes nothing it
says that is not on a page: a finding marked W (wrong or false) stands only when its words are, word for word, at
their place in the finished file, and the words they are held against are at theirs in another paper. One that is not
is dropped; it does not void the read. B (beyond the ask, or a judgment) is kept for the record and stops nothing.
Whether the work is accepted is not asked: it is when no W stands.

FORM ``verdict/2``. One object, and nothing else:

    {"findings": [{"mark": "W"|"B", "property": <an id of properties.txt, or "open">, "kind": <one of KINDS>,
                   "file", "place", "quote", "against": {"where", "place", "quote"}, "why"}],
     "resolved": [{"id", "resolved": "yes"|"no", "file", "place", "quote", "why"}],   one for each earlier finding
     "remember": [{"type": "sibling"|"habit", "file", "place", "says"}]}

READ 2 AND LATER are given each earlier W, what the Lead answered to it, and code's own comparison with the files as
last read. An earlier W that still stands keeps its id; a new one on words that did not change says so (``late``).

THE SAME WORK IS LAID OUT ONCE. ``laid.json``, beside the folder, says for which work, and holds what the answer is
checked with; until the work, the thread or the earlier findings change, the ask is the same ask.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from control import checklist as cl
from control import checklist_run as cr
from control import supervisor_inputs as si
from control.flow import JUDGMENT, OPEN, WRONG
from control.ports import Answered, Ask, Item, Limit
from control.state import State
from control.supervisor_memory import SIBLING, Entry, Memory, ProposedLine, one_sentence

STEP, FORM = "supervisor", "verdict/2"
BRIEF = Path(__file__).with_name("supervisor_brief.md")
MISSING, NOT_THE_WAY = "missing", "not_the_firms_way"
KINDS = ("wrong", MISSING, "inconsistent", NOT_THE_WAY)
HABIT = "habit"

#: What a W says of the list it got past: the property passed and should not have, or no property covers it.
PROPERTY_DEFECT, MISSING_PROPERTY = "property_defect", "missing_property"

_FINDING = {"mark", "property", "kind", "file", "place", "quote", "against", "why"}
_AGAINST = {"where", "place", "quote"}
_RESOLVED = {"id", "resolved", "file", "place", "quote", "why"}
_REMEMBER = {"type", "file", "place", "says"}


def _plain(text: str) -> str:
    return " ".join(text.split())


def _none(_ctx: cr.Ctx) -> None:
    return None


def _no_lines(_ctx: cr.Ctx) -> Mapping[str, str]:
    return {}


def _rows(value: Any, keys: set[str], texts: set[str]) -> bool:
    return isinstance(value, list) and all(
        isinstance(r, dict) and set(r) == keys and all(isinstance(r[k], str) for k in texts) for r in value
    )


def in_form(answers: list[dict[str, Any]], earlier: set[str]) -> dict[str, Any] | None:
    """The one object of the form, or None. Every earlier finding is answered once, and nothing else is."""
    said = answers[0] if len(answers) == 1 else {}
    if set(said) != {"findings", "resolved", "remember"}:
        return None
    found, resolved, remember = said["findings"], said["resolved"], said["remember"]
    if not (_rows(found, _FINDING, _FINDING - {"against"}) and _rows(resolved, _RESOLVED, _RESOLVED)):
        return None
    if not _rows([f["against"] for f in found], _AGAINST, _AGAINST) or not _rows(remember, _REMEMBER, _REMEMBER):
        return None
    if not all(f["mark"] in (WRONG, JUDGMENT) and f["kind"] in KINDS for f in found):
        return None
    if not all(r["resolved"] in ("yes", "no") for r in resolved) or sorted(r["id"] for r in resolved) != sorted(
        earlier
    ):
        return None
    return said if all(r["type"] in (SIBLING, HABIT) for r in remember) else None


@dataclass
class _Laid:
    """The papers as they were handed over, and whether words are in them."""

    folder: Path
    head: dict[str, Any]
    _read: dict[str, dict[str, str]] = field(default_factory=dict)

    def paper(self, rel: str) -> dict[str, str]:
        if rel not in self._read:
            self._read[rel] = si.read_paper(self.folder / rel)
        return self._read[rel]

    def named(self, name: str, groups: frozenset[str]) -> list[str]:
        """The papers meant: by their path in the folder, or by the name of the file they were made from."""
        near = {r: p for r, p in self.head["papers"].items() if p["group"] in groups}
        return [name] if name in near else [r for r, p in near.items() if p["name"] == name]

    def at(self, name: str, place: str, quote: str, groups: frozenset[str]) -> tuple[str, str] | None:
        """The paper and the place in it that hold these words; None when they are not there, word for word."""
        words, spot = _plain(quote), _plain(place).strip("[]")
        if not any(c.isalnum() for c in words):
            return None
        hits = (r for r in self.named(name, groups) if words in _plain(self.paper(r).get(spot, "")))
        return next(((r, spot) for r in hits), None)

    def anywhere(self, name: str, quote: str, groups: frozenset[str]) -> tuple[str, str] | None:
        hits = (self.at(r, place, quote, groups) for r in self.named(name, groups) for place in self.paper(r))
        return next((h for h in hits if h), None)

    def file(self, rel: str) -> str:
        return self.head["papers"][rel]["name"]


_OURS = frozenset({si.FINISHED})


def stands(laid: _Laid, f: Mapping[str, Any], moved: bool = False) -> dict[str, Any] | None:
    """The finding with its words found on both sides, or None. ``moved``: an earlier finding, whose words may be at
    another place by now."""
    against, where = f["against"], si.EVIDENCE
    if f["kind"] == NOT_THE_WAY:  # only the business's own paper or the signer's own words show its way
        where = frozenset({si.EXAMPLE, si.EMAIL, si.THREAD})
    ours = laid.at(f["file"], f["place"], f["quote"], _OURS)
    theirs = laid.at(against["where"], against["place"], against["quote"], where)
    if moved:
        ours = ours or laid.anywhere(f["file"], f["quote"], _OURS)
        theirs = theirs or laid.anywhere(against["where"], against["quote"], where)
        theirs = theirs or laid.anywhere(against.get("name", ""), against["quote"], where)
    if f["kind"] == MISSING and not f["quote"].strip():
        rel = next(iter(laid.named(f["file"], _OURS)), None)
        ours = (rel, "") if rel else None
    if ours is None or theirs is None:
        return None
    if theirs[0] in laid.named(laid.file(ours[0]), _OURS) and ours[1] == theirs[1]:
        return None  # one place cannot show itself wrong, whichever of its papers it is read in
    return {
        "mark": WRONG, "property": f["property"], "kind": f["kind"], "file": laid.file(ours[0]), "paper": ours[0],
        "place": ours[1] or f["place"], "quote": f["quote"], "why": f["why"],
        "against": {"where": theirs[0], "place": theirs[1], "quote": against["quote"], "name": laid.file(theirs[0])},
    }  # fmt: skip


def _id(f: Mapping[str, Any]) -> str:
    against = f["against"]
    said = [f["mark"], f["file"], f["place"] if not f["quote"] else "", _plain(f["quote"]), against["where"], _plain(against["quote"])]  # fmt: skip
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def _same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """The same finding told again: one file, one thing it is held against, and the same words or place."""
    held = [(f["file"], f["against"]["where"], _plain(f["against"]["quote"])) for f in (a, b)]
    return held[0] == held[1] and (_plain(a["quote"]) == _plain(b["quote"]) or a["place"] == b["place"])


def _open_findings(earlier: list[list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Every W of the earlier reads by id, as it was last told."""
    return {f["id"]: f for read in earlier for f in read}


@dataclass(frozen=True)
class Supervisor:
    """What it needs that no row's home holds. The limit and the model are the workspace's own; neither has a default
    (what one read costs is to be measured on the Proof Bench first)."""

    limit: Limit
    model_key: str
    memory: Memory
    eyes: si.Eyes
    #: The paper the work was started from, once the Document Starter records it.
    starting: Callable[[cr.Ctx], Path | None] = _none
    #: The profile lines served to this work, by the item id the Checklist asked each under.
    lines: Callable[[cr.Ctx], Mapping[str, str]] = _no_lines

    # -- the ask --

    def ask(self, ctx: cr.Ctx, done: cr.Checked, earlier: list[list[dict[str, Any]]]) -> Ask:
        home, brief = self._home(ctx), BRIEF.read_text(encoding="utf-8")
        was = _open_findings(earlier)
        items = [Item(f["property"], i, f["why"]) for i, f in was.items()]
        key = self._key(ctx, brief, earlier)
        head = _head(home)
        if head.get("key") != key:
            head = self._lay(ctx, done, earlier, brief, key)
        return Ask(STEP, head["ask_id"], items, home / "in", FORM, self.limit, self.model_key)

    @staticmethod
    def _home(ctx: cr.Ctx) -> Path:
        return State(ctx.row_home).supervisor_folder("in").parent

    @staticmethod
    def _key(ctx: cr.Ctx, brief: str, earlier: list[list[dict[str, Any]]]) -> str:
        """What the folder was laid for: this work, this thread, these earlier findings, this brief."""
        said = hashlib.sha256(json.dumps([ctx.work, brief, earlier], sort_keys=True).encode())
        thread = [ctx.row_home / "inputs" / "request" / n for n in ("thread.txt", "request.txt")]
        for path in [*thread, ctx.row_home / "thread" / "after-claim.json"]:
            said.update(path.read_bytes() if path.is_file() else b"\0")
        return said.hexdigest()

    def _lay(
        self, ctx: cr.Ctx, done: cr.Checked, earlier: list[list[dict[str, Any]]], brief: str, key: str
    ) -> dict[str, Any]:
        home = self._home(ctx)
        (home / "laid.json").unlink(missing_ok=True)
        # Only what the Checklist's reader left open: a line it answered is not read a second time.
        left = {i for _, i in done.does_not_apply} | {n.item for n in done.not_verified}
        lines = {i: text for i, text in self.lines(ctx).items() if i in left}
        told = si.Told(self.starting(ctx), lines, self.memory.shown(_matter(ctx), ctx.row_home.name), brief)
        folder = si.lay(ctx, home / "in", self.eyes, told)
        passed = self._properties(folder, done)
        changed = self._earlier(ctx, folder, earlier) if earlier else None
        folder.done()
        self._keep(home, folder, len(earlier))
        said = json.dumps([STEP, FORM, brief, sorted(_open_findings(earlier)), folder.sources])
        head = {
            "key": key, "ask_id": hashlib.sha256(said.encode()).hexdigest(), "papers": folder.papers, "passed": passed,
            "changed": changed,
        }  # fmt: skip
        part = home / "laid.json.part"
        part.write_text(json.dumps(head, indent=1), encoding="utf-8")
        part.replace(home / "laid.json")  # last: a folder half laid is laid again
        return head

    @staticmethod
    def _properties(folder: si.Folder, done: cr.Checked) -> list[str]:
        """The Checklist's own words for each property it asked about, for tagging a finding, with what its row could
        not settle and in which file: a look or a cover code could not judge is for this read. Returns those that
        passed."""
        says = {n.property: n.says for n in done.not_verified} | {p.id: p.says for p in cl.load().properties}
        left: dict[str, dict[str, None]] = {}
        for n in done.not_verified:
            if n.file or n.why:
                left.setdefault(n.property, {})[": ".join(x for x in (n.file, n.why) if x)] = None
        more = {i: f" ({'; '.join(every)})" for i, every in left.items()}
        short = {o.property for o in done.outcomes if o.outcome != cr.PASS}
        asked = list(dict.fromkeys(o.property for o in done.outcomes))
        paper = [(i, f"{'not verified' if i in short else 'passed'}: {says.get(i, i)}{more.get(i, '')}") for i in asked]
        folder.paper("properties.txt", si.TOLD, "properties", paper, "what was checked before you, by its id")
        return [i for i in asked if i not in short]

    @staticmethod
    def _earlier(ctx: cr.Ctx, folder: si.Folder, earlier: list[list[dict[str, Any]]]) -> dict[str, list[str]]:
        """Lays the earlier findings and code's comparison with the files as last read; the places that changed."""
        kept = ctx.kept
        paper = []
        for i, f in _open_findings(earlier).items():
            against, answer = f["against"], (kept.get(f"{STEP}:{i}") or {}).get("because")
            said = [f"file: {f['file']} | {f['place']}", f"quote: {f['quote'] or '(missing)'}",
                    f"against: {against['where']} | {against['place']}: {against['quote']}", f"why: {f['why']}"]  # fmt: skip
            if answer:
                said.append(
                    f"the one who did the work kept it as it was, because: {json.dumps(answer, ensure_ascii=False)}"
                )
            paper.append((i, "\n  " + "\n  ".join(said)))
        folder.paper("earlier.txt", si.TOLD, "earlier", paper, "what you found wrong before, each by its id")
        last = State(ctx.row_home).home / STEP / "reads" / str(len(earlier) - 1)
        found = {}
        for rel in [r for r, p in folder.papers.items() if p["group"] == si.FINISHED]:
            before = last / Path(rel).name
            found[rel] = si.changes(si.read_paper(before) if before.is_file() else {}, folder.read(rel))
        paper = si.change_paper({r: c for r, c in found.items() if not r.endswith((".look.txt", ".hidden.txt"))})
        paper = paper or [("nothing", "no words changed since your last read")]
        folder.paper("changed.txt", si.TOLD, "changed", paper, "all that changed since your last read")
        return {rel: [c.at for c in every if c.at] for rel, every in found.items()}

    @staticmethod
    def _keep(home: Path, folder: si.Folder, read: int) -> None:
        """The finished papers as this read has them, for the next to be compared with."""
        kept = home / "reads" / str(read)
        shutil.rmtree(kept, ignore_errors=True)
        kept.mkdir(parents=True)
        for rel in [r for r, p in folder.papers.items() if p["group"] == si.FINISHED]:
            shutil.copyfile(folder.root / rel, kept / Path(rel).name)

    # -- the answer --

    def findings(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
        """Every W that stands and every B, or None when the answer is not in form."""
        was = _open_findings(earlier)
        said = in_form(got.answers, set(was))
        if said is None:
            return None
        laid = self._laid(ctx, got)
        out: dict[str, dict[str, Any]] = {}
        for r in said["resolved"]:
            if r["resolved"] == "no" and (f := _still(laid, was[r["id"]], r)) is not None:
                out[r["id"]] = {**f, "late": False}
        known = {*laid.head["passed"], *(p.id for p in cl.load().properties)}
        for f in said["findings"]:
            f = {**f, "property": f["property"] if f["property"] in known else OPEN}
            if f["mark"] == JUDGMENT:
                out.setdefault(_id(f), {**f, "late": False})
            elif (found := stands(laid, f)) is not None:
                same = next((i for i, e in was.items() if _same(e, found)), None)
                out.setdefault(same or _id(found), {**found, "late": same is None and _late(laid, found)})
        return [{**f, "id": i, "cause": _cause(laid, f)} for i, f in out.items()]

    def _laid(self, ctx: cr.Ctx, got: Answered) -> _Laid:
        home = self._home(ctx)
        head = _head(home)
        if head.get("ask_id") != got.ask_id:
            raise cr.Fault("supervisor_inputs_gone")  # what it read is not here to look its words up in
        return _Laid(home / "in", head)

    def remember(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> tuple[ProposedLine, ...]:
        """Writes the siblings it named and hands back the habits, for the User Profile to take or refuse. The same
        answer told twice is written once."""
        said, matter = in_form(got.answers, set(_open_findings(earlier))), _matter(ctx)
        if said is None:
            return ()
        laid, row, habits = self._laid(ctx, got), ctx.row_home.name, []
        shas = {f.name: f.sha256 for f in ctx.files}
        for r in said["remember"]:
            name = next(iter(laid.named(r["file"], _OURS)), "")
            file = laid.file(name) if name else ""
            if not one_sentence(r["says"]) or file not in shas:
                continue
            if r["type"] == HABIT:
                habits.append(ProposedLine(row, file, r["place"], r["says"].strip()))
            elif matter:
                now = ctx.ports.clock.now()
                self.memory.add(Entry(SIBLING, matter, row, shas[file], r["place"], r["says"].strip(), now))
        return tuple(habits)


def _head(home: Path) -> dict[str, Any]:
    path = home / "laid.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _matter(ctx: cr.Ctx) -> str:
    return str(ctx.row.get("matter_id") or ctx.row.get("matter_number") or "")


def _still(laid: _Laid, was: dict[str, Any], r: Mapping[str, str]) -> dict[str, Any] | None:
    """An earlier finding said to stand: with the words given for it now, else with its own, wherever they are."""
    now = {
        **was,
        "why": r["why"] or was["why"],
        "file": r["file"] or was["file"],
        "place": r["place"],
        "quote": r["quote"],
    }
    given = stands(laid, now, moved=True) if r["quote"].strip() else None
    return given or stands(laid, was, moved=True)


def _late(laid: _Laid, f: Mapping[str, Any]) -> bool:
    changed = laid.head["changed"]
    if changed is None:
        return False
    places = changed.get(f["paper"], [])
    return f["place"] not in places if f["quote"].strip() else not places


def _cause(laid: _Laid, f: Mapping[str, Any]) -> str:
    if f["mark"] != WRONG:
        return ""
    if f["property"] == OPEN:
        return MISSING_PROPERTY
    return PROPERTY_DEFECT if f["property"] in laid.head["passed"] else ""


__all__ = ["FORM", "KINDS", "MISSING_PROPERTY", "PROPERTY_DEFECT", "STEP", "Supervisor", "in_form", "stands"]
