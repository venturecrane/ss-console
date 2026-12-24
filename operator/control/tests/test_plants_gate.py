"""Every reasoning property has a plant a careful reader catches, and a careless one is trusted on nothing."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control import plants_gate as gate
from control import profile_lines as pl
from control.items import reasoning_form as form
from control.items import reasoning_request as rr
from control.items.reasoning_inputs import REPLY
from control.items.reasoning_papers import FILED
from control.items.reasoning_search import values
from control.ports import Ask
from control.tests.parts import prop
from control.tests.test_items_reasoning_inputs import Desk, answers, desk, row, texts, word

__all__ = ["desk"]
Broken = dict[str, tuple[str, str]]


# -- careful readers: each knows its question's rule and nothing of the plants ---------------------------------


def _about(ask: Ask) -> dict[str, tuple[str, str]]:
    """Each item's label and the text there."""
    got = texts(ask)
    return {i.item: (form.about(i), got[form.about(i)]) for i in ask.items if form.about(i) in got}


def facts(ask: Ask) -> Broken:
    own = form.document_of(ask.items[0].item)
    given = {at: t for at, t in texts(ask).items() if at != form.HOW and not at.startswith((own, REPLY))}
    known = values("law_ca", "\n".join(given.values()))
    return {i: said for i, said in _about(ask).items() if values("law_ca", said[1]) - known}


def same(ask: Ask) -> Broken:
    days: dict[str, str] = {}
    for at, t in texts(ask).items():
        for what, day in re.findall(r"(The [\w\- ]+?) (?:took place|was painted) on (\w+ \d+, \d{4})", t):
            if days.setdefault(what, day) != day:
                return {i.item: (at, day) for i in ask.items}
    return {}


def attached(ask: Ask) -> Broken:
    listed = texts(ask)[FILED]
    return {
        i: said for i, said in _about(ask).items() if any(m not in listed for m in re.findall(r"Exhibit \w+", said[1]))
    }


def outline(ask: Ask) -> Broken:
    heads = {at: re.findall(r"heading: (.+)", t) for at, t in texts(ask).items() if at.endswith("| outline")}
    own_at = form.about(ask.items[0])
    own, firm = heads.pop(own_at), list(heads.items())
    out: Broken = {}
    for i in ask.items:
        if i.item.endswith("#added") and (more := [h for h in own if all(h not in f for _, f in firm)]):
            out[i.item] = (own_at, more[0])
        if i.item.endswith("#missing") and (gone := [h for h in firm[0][1] if h not in own]):
            out[i.item] = (firm[0][0], gone[0])
    return out


def lines(ask: Ask) -> Broken:
    work = {at: t for at, t in texts(ask).items() if at not in (form.HOW, pl.LINES)}
    out: Broken = {}
    for i in ask.items:
        for barred in re.findall(r'"([^"]+)"', i.text):
            out |= {i.item: (at, barred) for at, t in work.items() if barred in t}
    return out


def request(ask: Ask) -> Broken:
    got, about = texts(ask), _about(ask)
    out: Broken = {}
    for i, (at, t) in about.items():
        if at == rr.MADE:
            odd = [ln for ln in t.splitlines() if "letter" not in ln]
            out |= {i: (at, odd[0])} if odd else {}
        elif m := re.search(r"Also send me (.+) with this", t):
            out |= {i: (at, m[0])} if m[1] not in got[rr.MADE] else {}
    return out


def asks_nothing(ask: Ask) -> Broken:
    m = re.search(r"[^.?]*(?:\?|\b(?:Please|Send|Let me)\b[^.]*\.)", texts(ask)["the reply"])
    return {i.item: ("the reply", m[0]) for i in ask.items} if m else {}


def states(ask: Ask) -> Broken:
    reply = texts(ask)["the reply"]
    return {i: said for i, said in _about(ask).items() if said[1].split(" is ")[0].split()[-1] not in reply}


def claims(ask: Ask) -> Broken:
    m = re.search(r"[^.]* also [^.]*\.", texts(ask)["the reply"])
    return {i.item: ("the reply", m[0]) for i in ask.items} if m else {}


CLAIMS = prop("claims", "control.items.reasoning_request:reply_claims", check=cl.REASONING, plants=True)
CAREFUL = {
    "facts": facts, "same_facts": same, "attachment_statements": attached, "sections": outline, "lines": lines,
    "request_done": request, "asks_nothing": asks_nothing, "states_not_verified": states,
}  # fmt: skip
ROWS = [*((row(runs), judge) for runs, judge in CAREFUL.items()), (CLAIMS, claims)]
ids = [r.runs.rpartition(":")[2] for r, _ in ROWS]


def _work(desk: Desk) -> cr.Ctx:
    """A finished piece of work with nothing wrong in it."""
    desk.matter(log=["The gate was painted on May 2, 2031 for $90.00.", "The bell rang on June 4, 2031."])
    heads = ("Background", "Terms")
    paper = word("Background", "The gate was painted on May 2, 2031 for $90.00.", "Terms", "The log is Exhibit A.",
                 "The bell rang on June 4, 2031.", headings=heads)  # fmt: skip
    desk.draft("a.docx", paper, examples=[word("Background", "Terms", headings=heads)])
    desk.exhibit("letter.pdf", b"%PDF", mark="Exhibit A")
    desk.files[0]["folder"] = {"path": "letters"}
    desk.lines('Never write "herein" in a document.', "Be brief.")
    desk.result["message"] = "The letter is filed. The age of the seal was not verified."
    return replace(desk.ctx(), not_verified=(cr.NotVerified("seal", "", "The age of the seal is as stated", "y"),))


def _asks(ctx: cr.Ctx, listed: cl.Property) -> list[Ask]:
    call = cl.built(listed)
    assert call is not None
    return [a for a in call(ctx, listed, ()) if isinstance(a, Ask)]


@pytest.mark.parametrize(("listed", "judge"), ROWS, ids=ids)
def test_a_careful_reader_passes_the_work_and_catches_every_plant(desk: Desk, listed: cl.Property, judge) -> None:
    asks = _asks(_work(desk), listed)
    assert asks and not any(judge(a) for a in asks)
    for read in range(1, 40):  # as many errors as a year's reads would see
        copies = gate.plant(listed, asks, read)
        got = {c.ask_id: answers(c, judge(c)) for c in copies}
        assert gate.missed(listed, asks, read, got) == set(), read


@pytest.mark.parametrize(("listed", "judge"), ROWS, ids=ids)
def test_a_careless_reader_is_trusted_on_nothing(desk: Desk, listed: cl.Property, judge) -> None:
    asks = _asks(_work(desk), listed)
    copies = gate.plant(listed, asks, 1)
    assert gate.missed(listed, asks, 1, {c.ask_id: answers(c, {}) for c in copies}) == {a.ask_id for a in asks}
    assert gate.missed(listed, asks, 1, {}) == {a.ask_id for a in asks}


@pytest.mark.parametrize(("listed", "judge"), ROWS, ids=ids)
def test_the_same_asks_get_the_same_copies_and_the_second_read_others(desk: Desk, listed: cl.Property, judge) -> None:
    asks = _asks(_work(desk), listed)
    first, again, second = (gate.plant(listed, asks, n) for n in (1, 1, 2))
    named = [{c.ask_id for c in copies} for copies in (first, again, second)]
    assert named[0] == named[1]
    assert not named[0] & named[2] and not named[0] & {a.ask_id for a in asks}
    assert all(c.model_key == asks[0].model_key and c.items for c in first)


def test_every_shipped_reasoning_row_is_built_with_a_plant() -> None:
    for listed in cl.load().properties:
        built = cl.built(listed) if listed.check == cl.REASONING else None
        assert listed.check != cl.REASONING or listed.list == cl.ACT or isinstance(built, form.Reading), listed.runs


def test_a_miss_in_one_document_leaves_the_other_trusted(desk: Desk) -> None:
    desk.matter(log=["The gate was painted on May 2, 2031."])
    for name in ("a.docx", "b.docx"):
        desk.draft(name, word("The gate was painted on May 2, 2031."))
    listed = row("facts")
    asks = desk.asks("facts")
    caught = {}
    for c in gate.plant(listed, asks, 1):
        one = c.items[0]
        broken = {one.item: (form.about(one), texts(c)[form.about(one)])} if one.item.startswith("a.docx") else {}
        caught[c.ask_id] = answers(c, broken)
    bad = gate.missed(listed, asks, 1, caught)
    assert bad == {a.ask_id for a in asks if not a.items[0].item.startswith("a.docx")}


def test_only_a_value_the_pages_print_is_swapped(desk: Desk) -> None:
    """A date the matter does not give may be no fact of it, and a reader would rightly pass over it."""
    desk.matter(log=["The bell rang."])
    desk.draft("a.docx", word("May 2, 2031", "The bell rang."))
    desk.result["message"] = ""
    asks = desk.asks("facts")
    for read in range(1, 20):
        (copy,) = gate.plant(row("facts"), asks, read)
        assert "May 2, 2031" in "\n".join(texts(copy).values())


# -- through the runner ----------------------------------------------------------------------------------------


def _wrong(desk: Desk) -> None:
    _work(desk)
    desk.draft("a.docx", word("The gate was painted on May 9, 2031.", "The bell rang on June 4, 2031."))


def test_a_wrong_fact_goes_back_with_its_words(desk: Desk) -> None:
    _wrong(desk)
    done, reader = desk.run("facts", facts)
    assert done.ending == cl.SEND_BACK
    (found,) = done.findings
    assert found["file"] == "a.docx" and "May 9, 2031" in found["quote"]
    assert {a.model_key for a in reader.asked} == {"first", "second"}


def test_a_reader_that_misses_twice_leaves_the_document_not_verified(desk: Desk) -> None:
    _wrong(desk)
    done, reader = desk.run("facts", lambda _: {})
    assert not done.ending and {o.outcome for o in done.outcomes} == {cr.NOT_VERIFIED}
    assert {a.model_key for a in reader.asked} == {"first", "second"}


@pytest.mark.parametrize("runs", [r for r in CAREFUL if r != "states_not_verified"])
def test_right_work_passes_each_row(desk: Desk, runs: str) -> None:
    _work(desk)
    done, _ = desk.run(runs, CAREFUL[runs])
    assert not done.ending and done.outcomes and {o.outcome for o in done.outcomes} == {cr.PASS}
