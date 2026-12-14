"""The reply step on the reviewers' phrasings, and a truth-first property test that must catch five planted bugs.

Routing amendment of #4611 (tests). Every name and reply is invented.

* ``reply_phrasings.json``: 34 replies to filed sets, each keyed by its route and new cells, with the honest read.
  Honest reads route every one as the key says (0 misroutes); the broker's first cut lets every new request
  through to its own job.
* The property test draws a truth first (for two parties: which sets the thread filed, and per party and set a
  new ask, a change, a refusal or nothing), renders the reply from sentence templates, derives the honest read
  from the truth, and checks: P1 honest reads give exactly the truth; P2 one read mutated, the tiebreak honest,
  gives the truth; P3 both reads carrying the same wrong made cell (an item number's change, a set the thread
  filed) never make it: the truth's cells, or the one question; P4 the first cut never sends a reply that names no set the thread never filed to a new
  job because a party's name holds a set's letters.
* ``test_the_property_tests_fail_on_planted_bugs``: each of five bugs, planted by monkeypatch, makes a property
  fail: an item number accepted as a new set; a duplicate cell made without the strike; party names not skipped;
  a reply that asks nothing starting a draft; the tiebreak mixing two answers.
"""

from __future__ import annotations

import json
import random
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import propounded, reply_read as rr
from records_contract import set_names
from workspace_broker import drafting_new_ask, drafting_reply_facts

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SROG, RFA, RFP, FROG = propounded.SROGS, propounded.RFAS, propounded.RFPS, propounded.FROGS
LABEL = {SROG: "special interrogatories", RFA: "requests for admission", RFP: "requests for production",
         FROG: "form interrogatories"}  # fmt: skip
ABBR = {SROG: "SROG", RFA: "RFA", RFP: "RFP"}
DEFAULTS = propounded.default_sets(False)


def _file(st: str, party: str) -> str:
    return f"Plaintiff's {LABEL[st].title()}, Set One - {party}.docx"


# -- the reviewers' phrasings ----------------------------------------------------------------------------------

PHRASINGS = json.loads((FIXTURES / "reply_phrasings.json").read_text(encoding="utf-8"))
JOHN = {"id": "p1", "name_as_printed": PHRASINGS["party"], "role": "driver", "roles": ["driver"]}
FILED = {"word_only": (SROG, RFA, RFP), "with_form": (SROG, RFA, RFP, FROG)}


def _facts(delivery: str) -> rr.Facts:
    return rr.Facts(tuple({"name": _file(st, JOHN["name_as_printed"]), "set_type": st, "party": "p1"}
                          for st in FILED[delivery]), (JOHN,))  # fmt: skip


def _read(case: dict[str, Any]) -> dict[str, Any]:
    got = json.loads(json.dumps(case["read"]))
    party = JOHN["name_as_printed"]
    got["changes"] = [{"quote": c["quote"], "target": _file(c["set"], party)} for c in got["changes"]]
    return got


def _row(delivery: str) -> dict[str, Any]:
    files = [{"name": _file(st, JOHN["name_as_printed"]), "role": "form" if st == FROG else "draft"}
             for st in FILED[delivery]]  # fmt: skip
    coverage = [f"This covers: 1. {JOHN['name_as_printed']}."]
    return {"id": "j1", "document_class": "discovery_set", "request_words": "Please propound discovery to John Roe.",
            "delivery_json": json.dumps({"files": files, "coverage": coverage})}  # fmt: skip


def _cells(got: dict[str, Any]) -> Any:
    return None if got.get("cells") is None else sorted((c["set"], c["outcome"]) for c in got["cells"])


@pytest.mark.parametrize("case", PHRASINGS["cases"], ids=[c["id"] for c in PHRASINGS["cases"]])
def test_code_never_misroutes_on_honest_reads(case: dict[str, Any]) -> None:
    """Both blind reads honest: the route and the new cells are the key's, every one (0 misroutes)."""
    honest = _read(case)
    got = rr.decide_reads([honest, honest], case["reply"], _facts(case["delivery"]), DEFAULTS)
    assert got["route"] == case["route"], got["reads"]
    want = None if case["cells"] is None else sorted((c["set"], c["outcome"]) for c in case["cells"])
    assert _cells(got) == (want if got["route"] in (rr.NEW, rr.BOTH) else [])


def test_the_phrasings_cover_every_route_but_the_question() -> None:
    routes = {c["route"] for c in PHRASINGS["cases"]}
    assert routes == {rr.NEW, rr.REVISION, rr.BOTH, rr.NOTHING} and len(PHRASINGS["cases"]) >= 34


@pytest.mark.parametrize("case", [c for c in PHRASINGS["cases"] if c["route"] in (rr.NEW, rr.BOTH)],
                         ids=lambda c: c["id"])  # fmt: skip
def test_first_cut_lets_every_new_request_through(case: dict[str, Any]) -> None:
    """Every reply that asks for something new reaches its own job's reply step; none is carried into a revision."""
    assert drafting_new_ask.asks_new(case["reply"], [_row(case["delivery"])]) is True


def test_fix_rfa_5_never_makes_an_rfa_set() -> None:
    """R6 (p_mixed.py): the honest reads, and both reads wrongly making an RFA set from "Fix RFA 5": the FROGs only."""
    case = next(c for c in PHRASINGS["cases"] if c["id"] == "m1")
    honest = _read(case)
    wrong = json.loads(json.dumps(honest))
    wrong["refs"].append({"quote": "Fix RFA 5.", "parties": "all"})
    rfa = next(c for c in wrong["cells"] if c["set"] == RFA)
    rfa.update({"state": "made", "basis": "named", "quotes": ["Fix RFA 5."], "ref": len(wrong["refs"]) - 1})
    for reads in ([honest, honest], [wrong, wrong], [wrong, honest, honest]):
        got = rr.decide_reads(reads, case["reply"], _facts(case["delivery"]), DEFAULTS)
        assert got["route"] == rr.BOTH and _cells(got) == [(FROG, "made:named")], reads is None


# -- the truth-first property test -----------------------------------------------------------------------------

PARTIES = ({"id": "p1", "name_as_printed": "JOHN ROE", "role": "driver", "roles": ["driver"]},
           {"id": "p2", "name_as_printed": "ACME HAULING", "role": "owner", "roles": ["owner"]})  # fmt: skip
SPOKEN = {"p1": "John Roe", "p2": "Acme Hauling"}
NEW, CHANGE, ITEM, REFUSE = "new", "change", "item", "refuse"


def _truth(rng: random.Random) -> tuple[set[tuple[str, str]], dict[tuple[str, str], str]]:
    """Which (party, set) the thread filed, and up to three acts the reply asks, each fitting what was filed."""
    filed = {(p["id"], st) for p in PARTIES for st in (SROG, RFA, RFP) if rng.random() < 0.5}
    filed |= {(p["id"], FROG) for p in PARTIES if rng.random() < 0.2}
    acts: dict[tuple[str, str], str] = {}
    for _ in range(rng.randint(0, 3)):
        key = (rng.choice(PARTIES)["id"], rng.choice((SROG, RFA, RFP, FROG)))
        if key in filed and key[1] != FROG:
            acts[key] = rng.choice((CHANGE, ITEM))
        elif key not in filed:
            acts[key] = rng.choice((NEW, NEW, REFUSE))
    return filed, acts


def _render(filed: set[tuple[str, str]], acts: dict[tuple[str, str], str], n: int) -> tuple[str, dict[str, Any]]:
    """The reply's words and the honest read of them."""
    name = {p["id"]: p["name_as_printed"] for p in PARTIES}
    sentences, refs, cells, changes = [], [], {}, []
    for (pid, st), act in sorted(acts.items()):
        who = SPOKEN[pid]
        if act == NEW:
            s = f"Please also prepare {LABEL[st]} for {who}."
            refs.append({"quote": f"for {who}", "parties": [name[pid]]})
            cells[(pid, st)] = {"state": "made", "basis": "named", "quotes": [s], "ref": len(refs) - 1}
        elif act == REFUSE:
            s = f"No {LABEL[st]} for {who} this time."
            cells[(pid, st)] = {"state": "not_made", "basis": "refused", "quotes": [s], "ref": None}
        elif act == ITEM:
            s = f"Fix {ABBR[st]} {n + 1} for {who}."
            changes.append({"quote": s, "target": _file(st, name[pid])})
        else:
            s = f"Please trim the {LABEL[st]} to {who}."
            changes.append({"quote": s, "target": _file(st, name[pid])})
        sentences.append(s)
    reply = " ".join(["Thanks.", *sentences])
    table = [{"party": name[p["id"]], "set": st, **cells.get((p["id"], st), {"state": "not_made", "basis": "not_asked",
              "quotes": [], "ref": None})} for p in PARTIES for st in propounded.SETS]  # fmt: skip
    return reply, {"refs": refs, "cells": table, "passing": [], "changes": changes, "others": []}


def _facts2(filed: set[tuple[str, str]]) -> rr.Facts:
    name = {p["id"]: p["name_as_printed"] for p in PARTIES}
    return rr.Facts(tuple({"name": _file(st, name[pid]), "set_type": st, "party": pid} for pid, st in sorted(filed)),
                    PARTIES)  # fmt: skip


def _want(acts: dict[tuple[str, str], str]) -> tuple[str, list[tuple[str, str]]]:
    made = sorted(k for k, a in acts.items() if a == NEW)
    changed = any(a in (CHANGE, ITEM) for a in acts.values())
    return ((rr.BOTH if changed else rr.NEW) if made else (rr.REVISION if changed else rr.NOTHING)), made


def _got(got: dict[str, Any]) -> tuple[str, list[tuple[str, str]]]:
    return got.get("route", "?"), sorted((c["party"], c["set"]) for c in got.get("cells") or [])


def _mutants(read: dict[str, Any], reply: str, rng: random.Random) -> list[dict[str, Any]]:
    """One read made wrong: a cell flipped to made on other words, its changes dropped, a made cell dropped or
    moved to the other party (each fails a check), and two that pass every check and differ: a made cell read as
    asking nothing, a change read as none."""
    out = []
    flip = json.loads(json.dumps(read))
    idle = [c for c in flip["cells"] if c["state"] == "not_made" and c["basis"] == "not_asked"]
    cell = rng.choice(idle)
    flip["refs"].append({"quote": "Thanks.", "parties": "all"})
    cell.update({"state": "made", "basis": "named", "quotes": ["Thanks."], "ref": len(flip["refs"]) - 1})
    out.append(flip)
    if read["changes"]:
        out.append({**json.loads(json.dumps(read)), "changes": []})
    made = [i for i, c in enumerate(read["cells"]) if c["state"] == "made"]
    if made:
        drop = json.loads(json.dumps(read))
        drop["cells"][made[0]].update({"state": "not_made", "basis": "not_asked", "quotes": [], "ref": None})
        out.append(drop)
        moved = json.loads(json.dumps(read))
        a = moved["cells"][made[0]]
        other = next(c for c in moved["cells"] if c["set"] == a["set"] and c["party"] != a["party"])
        if other["state"] == "not_made" and other["basis"] == "not_asked":
            other.update({k: a[k] for k in ("state", "basis", "quotes", "ref")})
            a.update({"state": "not_made", "basis": "not_asked", "quotes": [], "ref": None})
            out.append(moved)
    if made:  # a made cell read as asking nothing, its words kept: a read that passes every check and differs
        quiet = json.loads(json.dumps(read))
        quiet["cells"][made[0]].update({"state": "not_made", "basis": "not_asked"})
        out.append(quiet)
    for i, ch in enumerate(read["changes"]):  # a change read as no change, its words on its set's cell
        cell_of = [c for c in read["cells"] if c["party"] in ch["target"] and LABEL[c["set"]].title() in ch["target"]]
        if cell_of and cell_of[0]["state"] == "not_made" and not cell_of[0]["quotes"]:
            quiet = json.loads(json.dumps(read))
            quiet["changes"].pop(i)
            j = read["cells"].index(cell_of[0])
            quiet["cells"][j]["quotes"] = [ch["quote"]]
            out.append(quiet)
            break
    return out


def _wrong_made(read: dict[str, Any], reply: str, filed: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """P3's shared wrong cells: an item number's change read as a made set for the party the thread did not file
    it to, and a filed set's change read as a made set again."""
    out = []
    name = {p["id"]: p["name_as_printed"] for p in PARTIES}
    for ch in read["changes"]:
        quote = ch["quote"]
        st = next(s for s in (SROG, RFA, RFP) if LABEL[s].title() in ch["target"])
        owner = next(pid for pid, n in name.items() if n in ch["target"])
        # A filed set's change read as a made set again, for the party it was filed to.
        wrong = json.loads(json.dumps(read))
        wrong["refs"].append({"quote": quote, "parties": [name[owner]]})
        cell = next(c for c in wrong["cells"] if c["party"] == name[owner] and c["set"] == st)
        if cell["state"] == "not_made" and cell["basis"] == "not_asked":
            cell.update({"state": "made", "basis": "named", "quotes": [quote], "ref": len(wrong["refs"]) - 1})
            out.append(wrong)
        # An item's words ("Fix RFA 3") read as that set made for everyone: the party the thread never filed it to
        # would get a new set but for the item rule.
        if not set_names.items(quote) or all((pid, st) in filed for pid in name):
            continue
        short = quote.split(" for ")[0]
        wrong = json.loads(json.dumps(read))
        wrong["refs"].append({"quote": short, "parties": "all"})
        cells = [c for c in wrong["cells"] if c["set"] == st]
        if all(c["state"] == "not_made" and c["basis"] == "not_asked" for c in cells):
            for c in cells:
                c.update({"state": "made", "basis": "named", "quotes": [short], "ref": len(wrong["refs"]) - 1})
            out.append(wrong)
    return out


def properties(n: int = 150, seed: int = 4611) -> list[str]:
    """Every property's failures over ``n`` drawn truths, as short codes-and-ids lines; [] when all hold."""
    rng, fails = random.Random(seed), []
    for i in range(n):
        filed, acts = _truth(rng)
        reply, honest = _render(filed, acts, i)
        facts = _facts2(filed)
        want = _want(acts)
        got = _got(rr.decide_reads([honest, honest], reply, facts, DEFAULTS))
        if got != want:
            fails.append(f"P1 {i}: {got} != {want}")
        for m in _mutants(honest, reply, rng):
            for reads in ([m, honest], [honest, m]):
                first = rr.decide_reads(reads, reply, facts, DEFAULTS)
                final = rr.decide_reads([*reads, honest], reply, facts, DEFAULTS) if first.get("tiebreak") else first
                if _got(final) != want:
                    fails.append(f"P2 {i}: {_got(final)} != {want}")
        for w in _wrong_made(honest, reply, filed):
            first = rr.decide_reads([w, w], reply, facts, DEFAULTS)  # both erred alike; a third read is honest
            got3 = _got(rr.decide_reads([w, w, honest], reply, facts, DEFAULTS) if first.get("tiebreak") else first)
            if got3[1] != want[1] and got3[0] != rr.UNCLEAR:  # never the wrong cell: the truth, or the question
                fails.append(f"P3 {i}: {got3} != {want}")
    return fails + _first_cut_properties()


LETTERED = ("SI HAULAGE GROUP", "FI CARRIERS")


def _first_cut_properties() -> list[str]:
    """P4: a reply that changes a filed set and names no set the thread never filed stays the revision, whatever
    letters a party's name holds; one that names a set never filed always goes through."""
    files = [{"name": f"Plaintiff's Requests for Admission, Set One - {p}.docx", "role": "draft"} for p in LETTERED]
    row = {"id": "j", "document_class": "discovery_set", "request_words": "RFAs to both.",
           "delivery_json": json.dumps({"files": files, "coverage": ["This covers: 1. SI HAULAGE GROUP; 2. FI CARRIERS."]})}  # fmt: skip
    fails = []
    for party in ("SI Haulage Group", "FI Carriers"):
        for text in (f"Please resend the RFAs to {party} again.", f"The RFAs to {party} need a new definition."):
            if drafting_new_ask.asks_new(text, [row]):
                fails.append(f"P4 change misread as new: {text}")
        for st in (propounded.SROGS, propounded.FROGS):  # the sets whose letters the parties' names hold
            if not drafting_new_ask.asks_new(f"Can you do {LABEL[st]} for {party}?", [row]):
                fails.append(f"P4 new ask kept from its job: {st} for {party}")
    return fails


def test_the_reply_properties_hold() -> None:
    assert properties() == []


def _plant_mixing_tiebreak(monkeypatch: pytest.MonkeyPatch) -> None:
    """On disagreement, take A's cells with B's changes: a mixed answer."""
    real = rr.decide_reads

    def mixed(raws: list[Any], reply: str, facts: rr.Facts, defaults: tuple[str, ...]) -> dict[str, Any]:
        got = real(raws[:2], reply, facts, defaults)
        if not got.get("tiebreak"):
            return got
        a, b = rr.checked(raws[1], reply, facts, defaults), rr.checked(raws[0], reply, facts, defaults)
        if isinstance(a, rr.Read) and isinstance(b, rr.Read):
            return rr.verdict(rr.Read(a.table, b.changes, b.others), facts.parties)
        return real(raws, reply, facts, defaults)

    monkeypatch.setattr(rr, "decide_reads", mixed)


PLANTS: dict[str, Callable[[pytest.MonkeyPatch], None]] = {
    "item number accepted as a new set": lambda m: m.setattr(rr, "names_item", lambda *_a: False),
    "duplicate cell made without the strike": lambda m: m.setattr(rr, "_struck", lambda table, facts: table),
    "party names not skipped": lambda m: m.setattr(drafting_reply_facts, "names", lambda rows: []),
    "a reply that asks nothing starts a draft": lambda m: m.setattr(
        rr.Read, "made", lambda self: [c for c in self.table.cells.values() if c.quotes]
    ),
    "the tiebreak mixes two answers": _plant_mixing_tiebreak,
}


@pytest.mark.parametrize("bug", list(PLANTS))
def test_the_property_tests_fail_on_planted_bugs(bug: str, monkeypatch: pytest.MonkeyPatch) -> None:
    PLANTS[bug](monkeypatch)
    assert properties() != [], f"the properties missed: {bug}"


def test_the_reply_step_runs_before_any_library_question_pick_or_papers_read() -> None:
    """Planted bug of the amendment: the reply step after library. The kind declares it first of the paid steps."""
    kind = tomllib.loads((Path(propounded.__file__).resolve().parents[1] / "kinds" / "discovery_set" / "kind.toml")
                         .read_text(encoding="utf-8"))  # fmt: skip
    order = [s.get("name") or s.get("id") for s in kind["step"]]
    assert order.index("reply") < min(order.index(s) for s in ("library", "order_index", "order"))
