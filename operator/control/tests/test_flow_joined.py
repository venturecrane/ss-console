"""The whole of it joined: the shipped list, its real rows, plants, rebuttals, prices and Supervisor, on an invented
matter made here. Only the readers are stood in for, each by a judge that knows its question and nothing of the plants.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control import flow, pricing
from control.items import reasoning_inputs as given
from control.ports import Answered, Ask, Limit, Ports
from control.reasoners.scripted import Saved
from control.state import State, may_file
from control.supervisor_memory import Memory
from control.tests.parts import LIMITS
from control.tests.test_items_code_result import Desk, sha
from control.tests.test_items_reasoning_inputs import CHECKER, Reader, row, word
from control.tests.test_plants_gate import CAREFUL
from control.tests.test_supervisor import answer, eyes, finding, resolved
from workrunner.standins.clock import ManualClock

PACK = "driftwood"
HEADS = ("Background", "Terms")
#: The two pages of the matter, and the letter that says what they say.
PAGES = ("The gate was painted on May 2, 2031 for $90.00.", "The bell rang on June 4, 2031.")
LETTER = ("Background", PAGES[0], "Terms", PAGES[1])
MESSAGE = "The letter a is filed."
Read = Callable[[Ask], list[dict[str, Any]]]


@cache
def letter(*paras: str) -> bytes:
    """The same words are the same bytes: a file made again would carry the time it was made."""
    return word(*paras, headings=HEADS)


def judge(ask: Ask) -> dict[str, tuple[str, str]]:
    runs = next(p.runs for p in cl.load().properties if p.id == ask.items[0].property).rpartition(":")[2]
    said = CAREFUL[runs.removeprefix("reply_")](ask)
    return {i: at for i, at in said.items() if at[1] != "(none)"}  # no file made is no file too many


class Readers(Reader):
    """The careful readers of the Checklist's asks, and the Supervisor's reads in turn."""

    def __init__(self, clock: ManualClock, reads: tuple[Read, ...]) -> None:
        super().__init__(clock, judge)
        self.reads = list(reads)

    def start(self, ask: Ask) -> str:
        if isinstance(ask.material, Path) and ask.ask_id not in self._scripted._by_id:
            said = Answered(ask.ask_id, "answered", self.reads.pop(0)(ask), 0.5)
            self._scripted._by_id[ask.ask_id] = [Saved(said)]
        return self._scripted.start(ask) if isinstance(ask.material, Path) else super().start(ask)


def nothing(ask: Ask) -> list[dict[str, Any]]:
    """Accepts, every earlier finding answered."""
    return answer(resolved=tuple(resolved(i.item, "yes") for i in ask.items))


def wrong(
    quote: str, file: str = "finished/a.docx.txt", place: str = "P2", mark: str = flow.WRONG, **over: Any
) -> Read:
    against = {"where": "matter/log.pdf.txt", "place": "page 1", "quote": "$90.00"}

    def read(ask: Ask) -> list[dict[str, Any]]:
        found = finding(mark=mark, file=file, place=place, quote=quote, against=against, **over)
        return answer(found, resolved=tuple(resolved(i.item, "yes") for i in ask.items))

    return read


class Office(Desk):
    """One request, from the lead's word that it is done to the flow's ending."""

    def __init__(self, home: Path, *reads: Read) -> None:
        super().__init__(home)
        self.clock = ManualClock(home.parent / "clock.db")
        self.readers = Readers(self.clock, reads)
        self.row |= {"checker": CHECKER, "pack": PACK}
        self.limits, self.attempt = LIMITS, 0
        self.lay("inputs/request/request.txt", "Please draft the letter to the caretaker.")
        entry = {"name": "log.pdf", "file_id": "f1", "kind": "pdf", "text": "text/log.txt", "pages": 2, "no_text": []}
        self.lay("prepared/index.json", {"files": [entry]})
        pages = "\n".join(f"=== log.pdf | page {n} ===\n{p}" for n, p in enumerate(PAGES, 1))
        self.lay("prepared/text/log.txt", pages)
        self.lines('Never write "herein" in a document.', "Be brief.")
        self._library()

    def _library(self) -> None:
        from workrunner_adapters import attorney_marks as am

        roster = {"name": "Ada Finch", "names": ["Ada Finch"], "marks": [[am.BAR, "111222"]], "letters": ["af"]}
        self.lay(f"library/{am.PEOPLE}", [{**roster, "firm": []}])
        self.lay(f"library/letters/examples/{am.CHOICE}", {"attorney": {"name": "Ada Finch"}})
        self.example = self.lay("library/letters/examples/one.docx", word("Background", "Terms", "So.", headings=HEADS))

    def lines(self, *said: str) -> None:
        entry = {"person": None, "stated_on": "2031-02-03"}
        self.lay(
            "inputs/profile.json",
            [{"number": n, "entry_id": f"{n:020x}", "text": t, **entry} for n, t in enumerate(said, 1)],
        )

    def parts(self) -> flow.Parts:
        model = sorted(pricing.table())[0]
        return flow.Parts.own(
            models=dict.fromkeys(("first", LIMITS.second_model, "third"), model),
            limit=Limit(1.0, 60, 1), model_key="third", memory=Memory(self.home.parent / "memory"), eyes=eyes(),
            starting=lambda _ctx: self.example, lines=lambda ctx: {ln.entry_id: ln.text for ln in given.served(ctx)},
        )  # fmt: skip

    def done(self, *paras: str, message: str = MESSAGE, exhibit: bytes = b"") -> None:
        """The lead says it is done, with this letter; with none, that a reply is all there is."""
        self.attempt += 1
        self.built["files"], self.result["files"] = [], []
        self.result |= {"form": "new_document" if paras else "answer", "message": message}
        if paras:
            at = str(self.example.relative_to(self.home))
            path = self.file("a.docx", letter(*paras), {"starting": at, "examples": [at]})
            assert path.is_file()
            if exhibit:
                self.exhibit("log A.pdf", exhibit, "Exhibit A")
            for entry in self.result["files"]:
                entry["folder"] = {"path": "letters"}
        self.lay("build.json", self.built)
        self.lay("result.json", self.result)

    def run(self, **over: Any) -> flow.Ending:
        """Ticks until it ends."""
        office: Any = self.office
        ports, parts = Ports(office, office, self.readers, self.clock), self.parts()
        for _ in range(60):
            got = flow.run(self.home, ports, self.limits, attempt=str(self.attempt), row=self.row, parts=parts, **over)
            if got.ending != flow.WAITING:
                return got
            assert got.why == "reading"
        raise AssertionError("never ended")

    def try_(self, *paras: str, **over: Any) -> flow.Ending:
        self.done(*paras, **over)
        return self.run()

    def outcome(self) -> dict[str, Any]:
        return State(self.home)._read("outcome.json", {})

    def outcomes(self, runs: str) -> set[str]:
        return {p["outcome"] for p in self.outcome()["properties"] if p["property"] == row(runs).id}

    def may_file(self) -> bool:
        shas = [sha(Path(f["path"]).read_bytes()) for f in self.result["files"]]
        return may_file(self.home, shas, sha(self.result["message"].encode()))


@pytest.fixture(autouse=True)
def pack(monkeypatch: pytest.MonkeyPatch) -> None:
    """A pack with no rule of its own."""
    package, rules = ModuleType(f"packs.{PACK}"), ModuleType(f"packs.{PACK}.control_rules")
    package.__path__ = []
    vars(rules)["rules"] = lambda _ctx: []
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, rules.__name__, rules)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "rows" / "row-1"


def about(got: flow.Ending) -> set[str]:
    return {f["property"] for f in got.findings}


def test_a_clean_new_document_is_ready_with_every_row_read(home: Path) -> None:
    o = Office(home, nothing)
    got = o.try_(*LETTER)
    assert got == flow.Ending("ready") and o.may_file()
    asked = {p["property"] for p in o.outcome()["properties"]}
    lists = [p.id for p in cl.load().properties if p.list == cl.DOCUMENT and p.when not in (cl.READING, cl.LAST)]
    assert asked >= set(lists)
    assert {p["outcome"] for p in o.outcome()["properties"]} == {"pass"}


WRONG_FACT = (LETTER[0], PAGES[0].replace("May 2", "May 9"), *LETTER[2:])


def test_a_wrong_fact_goes_back_and_the_mended_letter_is_ready(home: Path) -> None:
    o = Office(home, nothing)
    got = o.try_(*WRONG_FACT)
    assert (got.ending, about(got)) == ("send_back", {row("facts").id})
    assert "May 9" in got.findings[0]["quote"] and not o.may_file()
    assert o.try_(*LETTER).ending == "ready" and o.may_file()


def test_a_broken_profile_line_goes_back_as_that_line(home: Path) -> None:
    o = Office(home, nothing)
    got = o.try_(*LETTER, "The keys are herein.")
    assert (got.ending, about(got)) == ("send_back", {row("lines").id})
    assert got.findings[0]["item"] == f"{1:020x}"
    assert o.try_(*LETTER).ending == "ready"


def test_a_line_said_to_be_attached_that_is_not_goes_back(home: Path) -> None:
    o = Office(home, nothing)
    got = o.try_(*LETTER, "The log is attached as Exhibit A.")
    assert (got.ending, about(got)) == ("send_back", {row("attachment_statements").id})
    assert o.try_(*LETTER).ending == "ready"


def test_an_exhibit_that_is_not_what_the_letter_says_goes_back(home: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), PAGES[0])
        exhibit = doc.tobytes()
    # the shelf holds no cover of the firm's, which the reply must say
    said = f"{MESSAGE} It has one exhibit. Its cover was not verified against an example."
    o = Office(home, nothing)
    got = o.try_(*LETTER, "The log is Exhibit B.", message=said, exhibit=exhibit)
    assert (got.ending, about(got)) == ("send_back", {row("attachment_statements").id})
    got = o.try_(*LETTER, "The log is Exhibit A.", message=said, exhibit=exhibit)
    assert got.ending == "ready" and o.may_file()
    assert o.outcomes("exhibit_covers") == {cr.NOT_VERIFIED}


REPLY = "The gate was painted on May 2, 2031."
FALSE_REPLY = REPLY.replace("May 2", "May 9")


def test_a_reply_alone_with_a_false_fact_is_stopped_by_the_supervisor(home: Path) -> None:
    o = Office(home, wrong("May 9", file="finished/reply.txt", place="P1"), nothing)
    got = o.try_(message=FALSE_REPLY)
    assert (got.ending, got.findings[0]["quote"]) == ("send_back", "May 9")
    assert o.try_(message=REPLY).ending == "ready" and o.may_file()


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the facts row (items/reasoning_facts.py) reads drafted files only, never a reply",
)
def test_a_reply_alone_with_a_false_fact_is_stopped_by_the_checklist(home: Path) -> None:
    o = Office(home, nothing)
    assert about(o.try_(message=FALSE_REPLY)) == {row("facts").id}


def test_what_the_supervisor_finds_wrong_goes_back_and_is_resolved(home: Path) -> None:
    o = Office(home, wrong("for $90.00", kind="inconsistent"), nothing)
    got = o.try_(*LETTER)
    assert (got.ending, got.findings[0]["cause"]) == ("send_back", "missing_property")
    assert [p["cause"] for p in o.outcome()["properties"] if p["by"] == "supervisor"] == ["missing_property"]
    assert o.try_(LETTER[0], PAGES[0].replace(" for $90.00", ""), *LETTER[2:]).ending == "ready"


def test_a_judgment_of_the_supervisors_stops_nothing(home: Path) -> None:
    o = Office(home, wrong("for $90.00", mark=flow.JUDGMENT))
    assert o.try_(*LETTER).ending == "ready" and o.may_file()
    assert [f["mark"] for f in o.outcome()["judgment"]] == [flow.JUDGMENT]


def test_what_comes_back_unchanged_ends_at_once(home: Path) -> None:
    o = Office(home)
    assert o.try_(*WRONG_FACT).ending == "send_back"
    asked = len(o.readers.asked)
    got = o.try_(*WRONG_FACT)
    assert (got.ending, got.why, len(o.readers.asked)) == ("hold", "unchanged", asked)


def test_four_send_backs_then_it_holds(home: Path) -> None:
    o = Office(home)
    ended = [o.try_(LETTER[0], PAGES[0].replace("May 2", f"May {day}"), *LETTER[2:]) for day in range(11, 16)]
    assert [e.ending for e in ended] == ["send_back"] * 4 + ["hold"]
    assert ended[-1].code == flow.SEND_BACKS_SPENT


def test_with_no_money_left_for_the_readers_it_is_not_verified_and_ready(home: Path) -> None:
    o = Office(home, nothing)
    o.limits = replace(LIMITS, checklist_usd=0.0)
    assert o.try_(*LETTER).ending == "ready" and o.may_file()
    assert o.outcomes("facts") == o.outcomes("states_not_verified") == {cr.NOT_VERIFIED}
    assert o.readers.asked == []


def test_two_lines_that_cannot_both_be_met_are_named_in_the_outcome(home: Path, monkeypatch: Any) -> None:
    from control import profile_lines as pl

    def torn(ask: Ask, broken: Mapping[str, tuple[str, str]]) -> list[dict[str, Any]]:
        out = plain(ask, dict(broken))
        for a in out:
            if a["property"] == row("lines").id and a["item"] == f"{1:020x}":
                a |= {"answer": "does_not_apply", "why": f"{pl.CLASH} 2"}
        return out

    from control.tests import test_items_reasoning_inputs as helpers

    plain = helpers.answers
    monkeypatch.setattr(helpers, "answers", torn)
    o = Office(home, nothing)
    assert o.try_(*LETTER).ending == "ready"
    assert o.outcome()["unable_both"] == [[f"{1:020x}", f"{2:020x}"]]


def test_the_bench_scores_both_readers_on_one_known_bad_case(home: Path) -> None:
    o = Office(home, wrong("May 9, 2031"))
    o.done(*WRONG_FACT)
    got = o.run(read_anyway=True)
    assert got.ending == "send_back" and about(got) == {row("facts").id, flow.OPEN}
    assert {p["by"] for p in o.outcome()["properties"] if p["outcome"] == "send_back"} == {"checker", "supervisor"}
    assert o.home.joinpath("control", "ready.json").is_file() and not o.may_file()
