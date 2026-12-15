"""Which sets each party gets, as two reads that must agree (packs/law_ca/documents/sets_decided.py): properties.

The oracle is a truth table drawn first: for every party and set, made (by name or as the usual) or not. Words are
rendered from clause templates (named sets, the usual sets, a refusal, a limit, a passing mention, an ellipsis,
"the other defendant", a role), and the honest read is derived from the truth. Then:

P1  honest A and B give lines exactly equal to the truth, with no question;
P2  one read mutated (a cell flipped, the wrong party, a party dropped, "all" for one) gives the truth (an honest C)
    or the question, never another table;
P3  both reads carrying the same wrong cell, when its quote is not the firm's (a), does not name its set (b), its
    name fits two parties (c), a named party is left uncovered (d), or a set name is outside every quote (f): the
    question;
P4  after the question, frozen cells equal round one and open cells equal the answer's truth;
P5  the reply names exactly the parties with a made cell.

``test_the_property_tests_fail_on_planted_bugs`` plants ten bugs and requires a property to fail on each, so these
properties can fail. Every name here is invented.
"""

from __future__ import annotations

import copy
import random
from collections.abc import Callable
from typing import Any

import pytest

from packs.law_ca.documents import propounded, sets_decided as sd

S, A, R, F = propounded.SROGS, propounded.RFAS, propounded.RFPS, propounded.FROGS
SETS = sd.ALL_SETS
#: Invented parties: printed name, the ways the firm writes it, and a role a test may verify.
POOL = [
    ("doe", "DOE, JANE", ["Doe", "Jane Doe", "Ms. Doe"], "driver"),
    ("acme", "ACME FREIGHT, LLC", ["Acme", "Acme Freight"], "owner"),
    ("park", "LEE PARK", ["Park", "Lee Park"], None),
    ("roe", "ROE HAULING CO.", ["Roe", "Roe Hauling"], "employer"),
]
SAY = {S: ["SROGs", "special interrogatories", "special rogs"], A: ["RFAs", "requests for admission"],
       R: ["RFPs", "document requests", "requests for production"], F: ["FROGs", "form interrogatories", "form rogs"]}  # fmt: skip
ROLE = {"driver": "the driver", "owner": "the owner", "employer": "the employer"}


def party(pid: str, name: str, role: str | None) -> dict[str, Any]:
    return {"id": pid, "name_as_printed": name, "role": {"value": role} if role else None}


class Read:
    """An honest read, built beside its truth: every cell starts not asked; each clause sets cells and quotes."""

    def __init__(self, parties: list[dict[str, Any]]) -> None:
        self.parties = parties
        self.name = {str(p["id"]): str(p["name_as_printed"]) for p in parties}
        self.refs: list[dict[str, Any]] = []
        self.cells = {(str(p["id"]), st): {"state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
                      for p in parties for st in SETS}  # fmt: skip
        self.passing: list[dict[str, str]] = []

    def ref(self, quote: str, ids: list[str]) -> int:
        who: Any = "all" if set(ids) == set(self.name) and len(ids) > 1 else [self.name[i] for i in ids]
        self.refs.append({"quote": quote, "parties": who})
        return len(self.refs) - 1

    def put(self, pid: str, st: str, state: str, basis: str, quote: str, ref: int | None) -> None:
        self.cells[(pid, st)] = {"state": state, "basis": basis, "quotes": [quote], "ref": ref}

    def read(self) -> dict[str, Any]:
        cells = [{"party": self.name[p], "set": st, **v} for (p, st), v in self.cells.items()]
        return copy.deepcopy({"refs": self.refs, "cells": cells, "passing": self.passing})


def truth_of(r: Read) -> dict[tuple[str, str], str]:
    return {k: sd.OUT_NAMED if v["state"] == "made" and v["basis"] == "named" else sd.OUT_USUAL
            if v["state"] == "made" else sd.OUT_NOT for k, v in r.cells.items()}  # fmt: skip


def lines_from_truth(truth: dict[tuple[str, str], str], parties: list[dict[str, Any]], answered: Any = ()) -> list:
    """The oracle's lines: named, the usual Word sets as general and the form as default, the answer's as answer."""
    out = []
    for p in parties:
        for st in SETS:
            o = truth[(str(p["id"]), st)]
            if o == sd.OUT_USUAL and st == F:
                out.append((str(p["id"]), st, sd.DEFAULT))
            elif o in (sd.OUT_NAMED, sd.OUT_USUAL):
                src = sd.ANSWER if (str(p["id"]), st) in answered else sd.NAMED if o == sd.OUT_NAMED else sd.GENERAL
                out.append((str(p["id"]), st, src))
    return out


def _who(rng: random.Random, r: Read, ids: list[str], spell: dict[str, str]) -> str:
    """How the words point at a group: all of them, a verified role, or names."""
    if set(ids) == set(r.name) and len(ids) > 1:
        return rng.choice(
            ["both defendants" if len(ids) == 2 else "all defendants", "all defendants", "each defendant"]
        )
    if len(ids) == 1:
        holders = [p for p in r.parties if p["role"]]
        mine = next(p for p in r.parties if p["id"] == ids[0])
        role = mine["role"]["value"] if mine["role"] else None
        if role and sum(1 for p in holders if p["role"]["value"] == role) == 1 and rng.random() < 0.4:
            return ROLE[role]
    return " and ".join(spell[i] for i in ids)


def _say(rng: random.Random, sets: list[str]) -> str:
    words = [rng.choice(SAY[st]) for st in sets]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def generate(seed: int) -> tuple[str, list[dict[str, Any]], tuple[str, ...], Read]:
    """Words, parties, the firm's usual sets and the honest read, from one drawn truth."""
    rng = random.Random(seed)
    picked = rng.sample(POOL, rng.choice([1, 2, 2, 3, 3]))
    parties = [party(pid, name, role if rng.random() < 0.6 else None) for pid, name, _, role in picked]
    spell = {pid: rng.choice(ways) for pid, _, ways, _ in picked}
    defaults = propounded.default_sets(rng.random() < 0.5)
    r, ids, out = Read(parties), [str(p["id"]) for p in parties], []
    rng.shuffle(ids)
    groups: list[list[str]] = []
    while ids:
        n = rng.randint(1, len(ids))
        groups.append(ids[:n])
        ids = ids[n:]
    for g in groups:
        kind = rng.choice(["named", "usual", "usual", "limited", "passing", "silent", "ellipsis", "other", "also"])
        if (
            kind == "ellipsis"
            and len(g) < 2
            or kind == "limited"
            and len(g) < 2
            or kind == "other"
            and len(r.name) != 2
        ):
            kind = "named"
        if kind == "other" and len(g) == 2:
            kind = "usual"
        who = _who(rng, r, g, spell)
        if kind == "named":
            sets = rng.sample(list(SETS), rng.randint(1, 3))
            q = f"Send {_say(rng, sets)} to {who}"
            i = r.ref(q, g)
            for pid in g:
                for st in sets:
                    r.put(pid, st, "made", "named", q, i)
        elif kind in ("usual", "also"):
            refused = rng.sample(list(defaults), rng.randint(1, 2)) if rng.random() < 0.35 else []
            q = f"Send discovery to {who}" + (f", but no {_say(rng, refused)}" if refused else "")
            i = r.ref(q, g)
            for pid in g:
                for st in defaults:
                    r.put(pid, st, *(("not_made", "refused") if st in refused else ("made", "usual")), q, i)
            extra = [st for st in SETS if st not in defaults]
            if kind == "also" and extra:
                q2 = f"Also {_say(rng, extra)} for {_who(rng, r, g, spell)}"
                j = r.ref(q2, g)
                for pid in g:
                    for st in extra:
                        r.put(pid, st, "made", "named", q2, j)
                q = f"{q}. {q2}"
        elif kind == "limited":
            x, only = rng.choice(g), rng.sample(list(SETS), rng.randint(1, 2))
            q1, q2 = f"Send discovery to {who}", f"{spell[x]} should only get {_say(rng, only)}"
            i, j = r.ref(q1, g), r.ref(q2, [x])
            for pid in g:
                for st in defaults:
                    r.put(pid, st, "made", "usual", q1, i)
            for st in SETS:
                if st in only:
                    r.put(x, st, "made", "named", q2, j)
                elif st in defaults:
                    r.put(x, st, "not_made", "limited", q2, i)
                else:
                    r.cells[(x, st)] = {"state": "not_made", "basis": "not_asked", "quotes": [], "ref": None}
            q = f"{q1}. {q2}"
        elif kind == "ellipsis":
            sets = rng.sample(list(SETS), rng.randint(1, 2))
            q = f"Send {_say(rng, sets)} to {spell[g[0]]}. {' and '.join(spell[p] for p in g[1:])} too"
            i = r.ref(q, g)
            for pid in g:
                for st in sets:
                    r.put(pid, st, "made", "named", q, i)
        elif kind == "other":
            first, other = g[0], next(p for p in r.name if p != g[0])
            if any(r.cells[(other, st)]["ref"] is not None for st in SETS):
                continue
            sets = rng.sample(list(SETS), 1)
            q1, q2 = f"Send {_say(rng, sets)} to {spell[first]}", "The usual sets to the other defendant"
            i, j = r.ref(q1, [first]), r.ref(q2, [other])
            for st in sets:
                r.put(first, st, "made", "named", q1, i)
            for st in defaults:
                r.put(other, st, "made", "usual", q2, j)
            q = f"{q1}. {q2}"
        elif kind == "passing":
            q = " and ".join(spell[p] for p in g) + (" was" if len(g) == 1 else " were") + " there that day"
            r.passing += [{"party": r.name[p], "quote": spell[p]} for p in g]
        else:
            continue
        out.append(q + ".")
    if not any(v["state"] == "made" for v in r.cells.values()):
        g = [str(p["id"]) for p in parties]
        q = f"Send {SAY[A][0]} to {_who(rng, r, g, spell)}"
        i = r.ref(q, g)
        for pid in g:
            r.put(pid, A, "made", "named", q, i)
        out.append(q + ".")
    return " ".join(out), parties, defaults, r


def show(d: sd.Decision, parties: list[dict[str, Any]]) -> list | str:
    return sd.lines_of(d, parties) if d.settled else "ASK"


# -- the properties, each one function a planted bug can be run against -------------------------------------


def p1(seed: int) -> None:
    words, parties, defaults, r = generate(seed)
    got = sd.settle([r.read(), r.read()], words, parties, defaults)
    assert show(got, parties) == lines_from_truth(truth_of(r), parties), (seed, words, got.gaps)


def _mutate(rng: random.Random, read: dict[str, Any], parties: list[dict[str, Any]]) -> dict[str, Any]:
    read = copy.deepcopy(read)
    how = rng.choice(["flip", "swap", "drop", "all"])
    cells = read["cells"]
    if how == "flip":
        c = rng.choice(cells)
        if c["state"] == "made":
            c.update(state="not_made", basis="not_asked", quotes=[], ref=None)
        else:
            donor = next((x for x in cells if x["state"] == "made"), None)
            c.update(
                state="made", basis="named", quotes=donor["quotes"] if donor else [], ref=donor["ref"] if donor else 0
            )
    elif how == "swap" and len(parties) > 1:
        a, b = rng.sample([str(p["name_as_printed"]) for p in parties], 2)
        st = rng.choice(SETS)
        for c in cells:
            if c["set"] == st and c["party"] in (a, b):
                c["party"] = b if c["party"] == a else a
    elif how == "drop":
        gone = rng.choice(parties)["name_as_printed"]
        read["cells"] = [c for c in cells if c["party"] != gone]
    else:
        for ref in read["refs"]:
            if isinstance(ref["parties"], list):
                ref["parties"] = "all"
                break
    return read


def p2(seed: int) -> None:
    words, parties, defaults, r = generate(seed)
    rng, truth = random.Random(seed * 7 + 1), lines_from_truth(truth_of(r), parties)
    bad = _mutate(rng, r.read(), parties)
    for pair in ([bad, r.read()], [r.read(), bad]):
        two = sd.settle(pair, words, parties, defaults)
        assert show(two, parties) in (truth, "ASK"), (seed, words, show(two, parties))
        assert two.settled or two.disagreed, (seed, words)
        assert show(sd.settle([*pair, r.read()], words, parties, defaults), parties) == truth, (seed, words)
        worse = _mutate(random.Random(seed), r.read(), parties)
        assert show(sd.settle([*pair, worse], words, parties, defaults), parties) in (truth, "ASK"), (seed, words)


def _p3_cases(seed: int) -> list[tuple[str, str, list[dict[str, Any]], tuple[str, ...], dict[str, Any]]]:
    """One case per check: (the check that must fail, words, parties, defaults, the wrong read both reads carry)."""
    rng = random.Random(seed)
    (i1, n1, w1, _), (i2, n2, w2, _) = rng.sample(POOL, 2)
    two = [party(i1, n1, None), party(i2, n2, None)]
    a, b, st = rng.choice(w1), rng.choice(w2), rng.choice([S, A, R])
    say, defaults = rng.choice(SAY[st]), propounded.WORD_SETS
    out = []
    # (a) a made cell quoting words the firm never wrote; a refusal quoting words the firm never wrote.
    r = Read(two)
    words = f"Send discovery to {a}."
    i = r.ref(f"Send discovery to {a}", [i1])
    for x in defaults:
        r.put(i1, x, "made", "usual", f"Send discovery to {a}", i)
    good = r.read()
    r.put(i2, st, "made", "named", f"Send {say} to {b}", r.ref(f"Send {say} to {b}", [i2]))
    out.append(("a", words, two, defaults, r.read()))
    r2 = Read(two)
    i = r2.ref(f"Send discovery to {a}", [i1])
    for x in defaults:
        r2.put(i1, x, "made", "usual", f"Send discovery to {a}", i)
    r2.put(i1, st, "not_made", "refused", f"no {say} this time", None)
    out.append(("a", words, two, defaults, r2.read()))
    # (b) a cell made by name with a quote that does not name its set.
    r = Read(two)
    i = r.ref(f"Send discovery to {a}", [i1])
    for x in defaults:
        r.put(i1, x, "made", "usual", f"Send discovery to {a}", i)
    r.put(i1, F, "made", "named", f"Send discovery to {a}", i)
    out.append(("b", words, two, defaults, r.read()))
    # (c) a name word two parties share, both reads picking one of them.
    smiths = [party("js", "JOHN SMITH", None), party("st", "SMITH TRUCKING, INC.", None)]
    r = Read(smiths)
    q, one = f"Send {say} to Smith", rng.choice(["js", "st"])
    r.put(one, st, "made", "named", q, r.ref(q, [one]))
    out.append(("c", q + ".", smiths, defaults, r.read()))
    # (d) a party the words name, in no cell and no passing entry.
    r = Read(two)
    q = f"Send {say} to {a}"
    r.put(i1, st, "made", "named", q, r.ref(q, [i1]))
    out.append(("d", f"{q}. {b} was there that day.", two, defaults, r.read()))
    # (f) a set the firm names outside every quote of that set; a set-like word the grammar cannot read.
    r = Read(two)
    q = f"Send discovery to {a}"
    i = r.ref(q, [i1])
    for x in defaults:
        r.put(i1, x, "made", "usual", f"{q}, but no form rogs", i)
    out.append(("f", f"{q}, but no form rogs.", two, defaults, r.read()))
    out.append(("f", f"Send discovery to {a} and P-ROGs too.", two, defaults, good))
    return out


def p3(seed: int) -> None:
    for check, words, parties, defaults, wrong in _p3_cases(seed):
        got = sd.table(wrong, words, parties, defaults)
        assert isinstance(got, sd.Fault) and got.check == check, (seed, check, words, got)
        assert not sd.settle([wrong, copy.deepcopy(wrong)], words, parties, defaults).settled, (seed, check, words)


def _round_one(seed: int) -> tuple[str, list[dict[str, Any]], tuple[str, ...], Read, set[tuple[str, str]]]:
    """A request whose reads are both unsure on some cells of one party: the question, those cells open."""
    words, parties, defaults, r = generate(seed)
    rng = random.Random(seed + 99)
    pid = str(rng.choice(parties)["id"])
    opened = set(rng.sample([(pid, st) for st in SETS], rng.randint(1, 3)))
    return words, parties, defaults, r, opened


def p4(seed: int) -> None:
    words, parties, defaults, r, opened = _round_one(seed)
    unsure = copy.deepcopy(r.read())
    for c in unsure["cells"]:
        if (next(p for p, n in r.name.items() if n == c["party"]), c["set"]) in opened:
            c["state"], c["basis"] = "unsure", None
    first = sd.settle([unsure, copy.deepcopy(unsure)], words, parties, defaults)
    assert not first.settled and first.open == frozenset(opened), (seed, words, first.gaps)
    # The answer: each open cell made or refused, by name, in the firm's answer.
    rng, truth, said = random.Random(seed + 7), truth_of(r), []
    ans = Read(parties)
    ans.refs, ans.cells, ans.passing = copy.deepcopy(r.refs), copy.deepcopy(r.cells), copy.deepcopy(r.passing)
    pid = next(iter(opened))[0]
    spell = next(ways[0] for i, _, ways, _ in POOL if i == pid)
    make = sorted(st for _, st in opened if rng.random() < 0.6)
    gone = sorted(st for _, st in opened if st not in make)
    if make:
        q = f"{_say(rng, make)} to {spell}"
        j = ans.ref(q, [pid])
        for st in make:
            was = r.cells[(pid, st)]
            ans.cells[(pid, st)] = {"state": "made", "basis": "named", "quotes": [*was["quotes"], q],
                                    "ref": j if was["ref"] is None else was["ref"]}  # fmt: skip
            truth[(pid, st)] = sd.OUT_NAMED
        said.append(q)
    if gone:
        q = f"No {_say(rng, gone)} for {spell}"
        for st in gone:
            was = r.cells[(pid, st)]
            ans.cells[(pid, st)] = {
                "state": "not_made",
                "basis": "refused",
                "quotes": [*was["quotes"], q],
                "ref": was["ref"],
            }
            truth[(pid, st)] = sd.OUT_NOT
        said.append(q)
    answer = ". ".join(said) + "."
    frozen, again = sd.restored(sd.stored(first))
    got = sd.settle([ans.read(), ans.read()], (words, answer), parties, defaults, frozen, again)
    want = lines_from_truth(truth, parties, answered={(pid, st) for st in make})
    if not any(o in (sd.OUT_NAMED, sd.OUT_USUAL) for o in truth.values()):
        want = "ASK"
    assert show(got, parties) == want, (seed, words, answer, got.gaps)


def p5(seed: int) -> None:
    words, parties, defaults, r = generate(seed)
    got = sd.settle([r.read(), r.read()], words, parties, defaults)
    made = {"ending": "planned", "parties": parties, "excluded": []}
    out = sd.with_lines(made, got, "discovery_set", "m-1")
    want = {pid for pid, _, _ in lines_from_truth(truth_of(r), parties)}
    assert {p["id"] for p in out["parties"]} == want, (seed, words)
    assert {e["name"] for e in out["excluded"]} == {p["name_as_printed"] for p in parties if p["id"] not in want}


PROPERTIES: dict[str, Callable[[int], None]] = {"P1": p1, "P2": p2, "P3": p3, "P4": p4, "P5": p5}
SEEDS = range(300)


@pytest.mark.parametrize("name", list(PROPERTIES))
def test_the_property_holds(name: str) -> None:
    for seed in SEEDS:
        PROPERTIES[name](seed)


# -- the planted bugs ---------------------------------------------------------------------------------------


def _planted() -> dict[str, tuple[str, dict[str, Any]]]:
    """Each bug of the reviewer's plant.py, restated for the two reads: (the property that must catch it, patch)."""
    orig = {k: getattr(sd, k) for k in ("_compare", "_resolve", "_outcome", "_made_of", "_check_a", "_merge")}

    def a_alone(a: Any, b: Any, keys: Any) -> Any:
        return (a.outcomes(), set()) if isinstance(a, sd.Table) else orig["_compare"](a, b, keys)

    def limited_made(c: sd.Cell) -> str:
        return sd.OUT_NAMED if c.basis == "limited" else orig["_outcome"](c)

    def named_closes(outcomes: Any, answered: Any = frozenset()) -> Any:
        named = {p for (p, _), o in outcomes.items() if o == sd.OUT_NAMED}
        return {k: v for k, v in orig["_made_of"](outcomes, answered).items() if k[0] not in named or v != sd.GENERAL}

    def usual_to_all(outcomes: Any, answered: Any = frozenset()) -> Any:
        usual = {st for (_, st), o in outcomes.items() if o == sd.OUT_USUAL}
        more = {(p, st): sd.OUT_USUAL for (p, _) in outcomes for st in usual}
        return orig["_made_of"]({**outcomes, **more}, answered)

    def unchecked_refusals(cells: Any, refs: Any, passing: Any, text: Any) -> Any:
        return orig["_check_a"]({k: c for k, c in cells.items() if c.state != sd.NOT_MADE}, refs, passing, text)

    def answer_to_all(frozen: Any, open_keys: Any, answered: Any) -> Any:
        out = orig["_merge"](frozen, open_keys, answered)
        parties = {p for p, _ in out}
        for _, st in [k for k in open_keys if answered[k] != sd.OUT_NOT]:
            out.update({(p, st): answered[next(k for k in open_keys if k[1] == st)] for p in parties})
        return out

    def frozen_dropped(frozen: Any, open_keys: Any, answered: Any) -> Any:
        out = orig["_merge"](frozen, open_keys, answered)
        return {k: (v if k in open_keys else sd.OUT_NOT) for k, v in out.items()}

    return {
        "1 check d off": ("P3", {"_check_d": lambda *a: None}),
        "2 read A alone decides": ("P2", {"_compare": a_alone}),
        "3 the resolver returns every party": ("P1", {"_resolve": lambda v, parties: {str(p["id"]) for p in parties}}),
        "4 limited cells become made": ("P1", {"_outcome": limited_made}),
        "5 a named cell closes the party's other cells": ("P1", {"_made_of": named_closes}),
        "6 refusal quotes unchecked": ("P3", {"_check_a": unchecked_refusals}),
        "7 the answer's cells applied to every party": ("P4", {"_merge": answer_to_all}),
        "8 frozen cells dropped": ("P4", {"_merge": frozen_dropped}),
        "9 every table a fault": ("P1", {"table": lambda *a, **k: sd.Fault("b", "planted")}),
        "10 the usual cells copied to every party": ("P1", {"_made_of": usual_to_all}),
    }


def _fails(prop: Callable[[int], None]) -> int:
    failed = 0
    for seed in SEEDS:
        try:
            prop(seed)
        except AssertionError:
            failed += 1
    return failed


@pytest.mark.parametrize("bug", list(_planted()))
def test_the_property_tests_fail_on_planted_bugs(bug: str, monkeypatch: pytest.MonkeyPatch) -> None:
    prop, patch = _planted()[bug]
    for name, fn in patch.items():
        monkeypatch.setattr(sd, name, fn)
    assert _fails(PROPERTIES[prop]) > 0, f"{bug}: {prop} never failed"
