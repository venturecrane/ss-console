"""The Supervisor's rules on invented work: what stands, what is dropped, what comes back, and the flow around it."""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pytest

from control import checklist_run as cr
from control import flow, supervisor
from control import supervisor_inputs as si
from control.ports import Answered, Ask, Limit
from control.supervisor_memory import MISS, Entry, Memory
from control.tests.parts import World, prop

INK = prop("ink_not_grey", "grey_ink")
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
DOC, REPLY, PAGE, MAIL = "finished/a.docx.txt", "finished/reply.txt", "matter/Boat log.pdf.txt", "emails/Paint.eml.txt"
TEXT = ("The boat is green.", "Two oars came with it.", "We ask for three oars.")


def docx(*paragraphs: str, raw: str = "", **parts: str) -> bytes:
    """A Word file of these paragraphs; ``raw`` is put in the body as it is, and each part is ``word/<name>.xml``."""
    out = BytesIO()
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paragraphs)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}{raw}</w:body></w:document>")
        for name, xml in parts.items():
            z.writestr(f"word/{name}.xml", xml)
    return out.getvalue()


def eyes(**over: Any) -> si.Eyes:
    return si.Eyes(
        **{"draw": lambda path, pages: {n: b"png" for n in pages or (1,)}, "pages": lambda path: ["one"], **over}
    )


def matter(home: Path) -> None:
    """A matter with one read page and one saved email."""
    text = home / "prepared" / "text"
    text.mkdir(parents=True)
    (text / "log.txt").write_text(
        "=== Boat log.pdf | page 3 ===\nPainted red in May.\nOne oar aboard.\n", encoding="utf-8"
    )
    (text / "mail.txt").write_text(
        "=== Paint.eml | page 1 ===\nEmail: Paint\nFrom: pat@example.com\nDate: 2 May\n\nAlways say vessel, never boat.\n",
        encoding="utf-8",
    )
    files = [
        {"name": "Boat log.pdf", "file_id": "f1", "kind": "pdf", "text": "text/log.txt", "no_text": []},
        {"name": "Paint.eml", "file_id": "f2", "kind": "email", "text": "text/mail.txt", "no_text": []},
    ]
    (home / "prepared" / "index.json").write_text(json.dumps({"files": files}), encoding="utf-8")


def finding(**over: Any) -> dict[str, Any]:
    against = {"where": PAGE, "place": "page 3", "quote": "Painted red", **over.pop("against", {})}
    base = {"mark": "W", "property": "open", "kind": "wrong", "file": DOC, "place": "P1", "quote": "boat is green"}
    return {**base, "why": "The log says red.", "against": against, **over}


def resolved(i: str, said: str, **over: str) -> dict[str, str]:
    return {"id": i, "resolved": said, "file": "", "place": "", "quote": "", "why": "", **over}


def answer(*findings: dict[str, Any], resolved: tuple = (), remember: tuple = ()) -> list[dict[str, Any]]:
    return [{"findings": list(findings), "resolved": list(resolved), "remember": list(remember)}]


class Desk:
    """One request's work, read by a Supervisor of its own."""

    def __init__(self, tmp: Path, **over: Any) -> None:
        self.home = tmp / "rows" / "row-1"
        self.home.parent.mkdir(parents=True)
        self.world = World(self.home, INK)
        matter(self.home)
        self.memory = Memory(tmp / "memory")
        given = {"limit": Limit(1.0, 60, 1), "model_key": "third", "memory": self.memory, "eyes": eyes(), **over}
        self.who = supervisor.Supervisor(**given)
        self.done = cr.Checked("ready", "", [cr.Outcome("ink_not_grey", "", cr.PASS, "code")], [], [], [])
        self.write(docx(*TEXT))

    def write(self, data: bytes, *kept: dict[str, Any], message: str = "Three oars are asked for.") -> None:
        self.world.work("", *kept, message=message)
        (self.home / "a.docx").write_bytes(data)

    @property
    def ctx(self) -> cr.Ctx:
        return cr.load_work(self.home, self.world.ports, {"matter_id": "m1"})

    def ask(self, *earlier: list[dict[str, Any]]) -> Ask:
        return self.who.ask(self.ctx, self.done, list(earlier))

    def read(self, said: list[dict[str, Any]], *earlier: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        return self.who.findings(self.ctx, Answered(self.ask(*earlier).ask_id, "answered", said, 0.0), list(earlier))

    def given(self, name: str) -> str:
        return (self.home / "control" / "supervisor" / "in" / name).read_text(encoding="utf-8")


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


# -- what a W must show --


@pytest.mark.parametrize(
    "found",
    [
        finding(),
        finding(place="[P1]", quote="The boat\n is   green."),
        finding(against={"where": "Boat log.pdf"}),
        finding(against={"where": MAIL, "place": "message", "quote": "say vessel"}, kind="not_the_firms_way"),
        finding(kind="inconsistent", place="P3", quote="three oars", against={"where": DOC, "place": "P2", "quote": "Two oars"}),
        finding(file=REPLY, quote="Three oars", against={"place": "page 3", "quote": "One oar aboard"}),
        finding(kind="missing", place="", quote="", against={"quote": "One oar aboard"}),
    ],
)  # fmt: skip
def test_a_wrong_thing_stands_when_its_words_are_at_both_places(desk: Desk, found: dict[str, Any]) -> None:
    got = desk.read(answer(found))
    assert got is not None and [f["mark"] for f in got] == [flow.WRONG]


@pytest.mark.parametrize(
    "found",
    [
        finding(quote="boat is blue"),
        finding(place="P2"),
        finding(quote=""),
        finding(quote="."),
        finding(file="finished/none.txt"),
        finding(file="../../../result.json"),
        finding(file=PAGE, place="page 3", quote="Painted red", against={"quote": "One oar"}),
        finding(against={"quote": "Painted blue"}),
        finding(against={"place": "page 4"}),
        finding(against={"quote": ""}),
        finding(against={"where": "index.txt", "place": "P1", "quote": "a"}),
        finding(against={"where": "properties.txt", "place": "ink_not_grey", "quote": "passed"}),
        finding(against={"where": DOC, "place": "P1", "quote": "The boat"}),
        finding(kind="not_the_firms_way"),
        finding(kind="missing", quote="", against={"quote": "Two oars aboard"}),
        finding(kind="missing", quote="", file="finished/none.txt"),
    ],
)
def test_one_that_cannot_be_shown_is_dropped_and_the_read_stands(desk: Desk, found: dict[str, Any]) -> None:
    assert desk.read(answer(found, finding(mark="B", why="A better word."))) is not None
    got = desk.read(answer(found, finding()))
    assert got is not None and [f["quote"] for f in got] == ["boat is green"]


def test_a_judgment_is_kept_unproved_and_is_no_wrong(desk: Desk) -> None:
    got = desk.read(answer(finding(mark="B", quote="", against={"where": "", "place": "", "quote": ""})))
    assert got is not None and [(f["mark"], f["cause"]) for f in got] == [(flow.JUDGMENT, "")]


@pytest.mark.parametrize(
    "said",
    [
        [],
        [{}],
        answer() + answer(),
        [{**answer()[0], "accept": True}],
        answer(finding(mark="X")),
        answer(finding(kind="ugly")),
        answer(finding(place=1)),
        answer({k: v for k, v in finding().items() if k != "why"}),
        answer(finding(against={"page": "1"})),
        answer(resolved=(resolved("never-said", "yes"),)),
        answer(remember=({"type": "miss", "file": DOC, "place": "P1", "says": "x"},)),
    ],
)
def test_an_answer_out_of_form_is_no_answer(desk: Desk, said: list[dict[str, Any]]) -> None:
    assert desk.read(said) is None


def test_what_was_wrong_says_what_the_list_did_not_see(desk: Desk) -> None:
    desk.done.outcomes.append(cr.Outcome("oars_counted", "", cr.NOT_VERIFIED, "code"))
    names = ("ink_not_grey", "open", "a_name_of_its_own")
    quotes = ("boat is green", "The boat", "boat")
    got = desk.read(answer(*(finding(property=n, quote=q) for n, q in zip(names, quotes, strict=True))))
    assert got is not None
    assert [(f["property"], f["cause"]) for f in got] == [
        ("ink_not_grey", supervisor.PROPERTY_DEFECT),
        ("open", supervisor.MISSING_PROPERTY),
        ("open", supervisor.MISSING_PROPERTY),
    ]


# -- the second read --


def first(desk: Desk, *found: dict[str, Any]) -> list[dict[str, Any]]:
    got = desk.read(answer(*(found or (finding(),))))
    assert got
    return got


def test_every_earlier_finding_must_be_answered_once(desk: Desk) -> None:
    was = first(desk)
    i = was[0]["id"]
    assert desk.read(answer(), was) is None
    assert desk.read(answer(resolved=(resolved(i, "yes"), resolved(i, "yes"))), was) is None
    assert desk.read(answer(resolved=(resolved(i, "perhaps"),)), was) is None
    assert desk.read(answer(resolved=(resolved(i, "yes"),)), was) == []


@pytest.mark.parametrize("text", ["The boat is green.", "To be sure, the boat is green."])
def test_one_that_still_stands_keeps_its_name_wherever_it_moved(desk: Desk, text: str) -> None:
    was = first(desk)
    desk.write(docx("A new first line.", text, *TEXT[1:]))
    got = desk.read(answer(resolved=(resolved(was[0]["id"], "no"),)), was)
    assert got is not None and [(f["id"], f["place"]) for f in got] == [(was[0]["id"], "P2")]


def test_one_half_mended_stands_on_its_new_words_and_one_mended_does_not(desk: Desk) -> None:
    was = first(desk)
    desk.write(docx("The boat is greenish.", *TEXT[1:]))
    again = resolved(was[0]["id"], "no", file=DOC, place="P1", quote="greenish")
    got = desk.read(answer(resolved=(again,)), was)
    assert got is not None and [(f["id"], f["quote"]) for f in got] == [(was[0]["id"], "greenish")]
    desk.write(docx("The boat is red.", *TEXT[1:]))
    assert desk.read(answer(resolved=(again,)), was) == []


def test_the_same_thing_told_as_new_keeps_its_first_name(desk: Desk) -> None:
    was = first(desk)
    got = desk.read(answer(finding(quote="is green"), resolved=(resolved(was[0]["id"], "yes"),)), was)
    assert got is not None and [f["id"] for f in got] == [was[0]["id"]]


def test_a_new_one_on_words_that_did_not_change_says_so(desk: Desk) -> None:
    was = first(desk)
    desk.write(docx("The boat is red.", *TEXT[1:]))
    old = finding(place="P2", quote="Two oars", against={"quote": "One oar"})
    new = finding(quote="boat is red", against={"where": MAIL, "place": "message", "quote": "never boat"})
    got = desk.read(answer(old, new, resolved=(resolved(was[0]["id"], "yes"),)), was)
    assert got is not None and [(f["quote"], f["late"]) for f in got] == [("Two oars", True), ("boat is red", False)]


def test_the_second_read_is_given_the_first_and_the_leads_answer_and_the_change(desk: Desk) -> None:
    was = first(desk)
    kept = {"finding": f"supervisor:{was[0]['id']}", "because": {"file": "Boat log.pdf", "quote": "Repainted green"}}
    desk.write(docx(TEXT[0], "One oar came with it.", TEXT[2]), kept)
    desk.ask(was)
    earlier, changed = desk.given("earlier.txt"), desk.given("changed.txt")
    assert was[0]["id"] in earlier and "Repainted green" in earlier
    assert "WAS: Two oars came with it." in changed and "NOW: One oar came with it." in changed
    assert "three oars" not in changed


# -- the same ask for the same work --


def test_the_same_work_is_laid_once_and_new_work_or_mail_again(tmp_path: Path) -> None:
    drawn: list[Path] = []
    desk = Desk(tmp_path, eyes=eyes(draw=lambda path, pages: drawn.append(path) or {1: b"png"}))
    one = desk.ask()
    assert desk.ask() == one and len(drawn) == 1
    request = desk.home / "inputs" / "request"
    request.mkdir(parents=True)
    (request / "thread.txt").write_text("From: pat@example.com\n\nMake it four oars.", encoding="utf-8")
    two = desk.ask()
    desk.write(docx("Another."))
    assert len({one.ask_id, two.ask_id, desk.ask().ask_id}) == 3


def test_a_picture_or_a_memory_does_not_make_it_another_ask(tmp_path: Path) -> None:
    one = Desk(tmp_path / "a")
    two = Desk(tmp_path / "b", eyes=eyes(draw=lambda path, pages: {1: b"another png"}))
    two.memory.add(Entry(MISS, "m9", "row-9", "sha", "P4", "A count was let through.", 1.0))
    assert one.ask().ask_id == two.ask().ask_id
    assert "let through" in two.given("memory.txt")


def test_a_folder_half_laid_is_laid_again(tmp_path: Path) -> None:
    def broken(path: Path, pages: Any) -> dict[int, bytes]:
        raise OSError("no converter")

    desk = Desk(tmp_path, eyes=eyes(draw=broken))
    with pytest.raises(OSError):
        desk.ask()
    desk.who = replace(desk.who, eyes=eyes())
    desk.ask()
    assert desk.given("index.txt")


def test_an_answer_to_another_ask_is_not_checked_against_this_folder(desk: Desk) -> None:
    desk.ask()
    with pytest.raises(cr.Fault):
        desk.who.findings(desk.ctx, Answered("another", "answered", answer(), 0.0), [])


# -- what it remembers --


def test_a_sibling_is_written_once_and_a_habit_is_only_proposed(desk: Desk) -> None:
    told = (
        {"type": "sibling", "file": DOC, "place": "P2", "says": "The oar list goes with this."},
        {"type": "habit", "file": DOC, "place": "P1", "says": "Colours are named first."},
        {"type": "sibling", "file": PAGE, "place": "page 3", "says": "Not a finished file."},
        {"type": "habit", "file": DOC, "place": "P1", "says": "Two\nlines."},
    )
    got = Answered(desk.ask().ask_id, "answered", answer(remember=told), 0.0)
    for _ in range(2):
        habits = desk.who.remember(desk.ctx, got, [])
        assert [(h.file, h.says) for h in habits] == [("a.docx", "Colours are named first.")]
    sha = hashlib.sha256((desk.home / "a.docx").read_bytes()).hexdigest()
    assert [(e.type, e.matter, e.row, e.sha, e.place) for e in desk.memory.entries()] == [
        ("sibling", "m1", "row-1", sha, "P2")
    ]


# -- in the flow --


class Reader:
    """Answers each ask from the folder it was handed, as told, in order."""

    def __init__(self, *said: Any) -> None:
        self.said, self.asks, self.held = list(said), [], {}

    def start(self, ask: Ask) -> str:
        self.asks.append(ask)
        said = self.said[len(self.asks) - 1]
        got = said([i.item for i in ask.items]) if callable(said) else said
        self.held[str(len(self.asks))] = Answered(ask.ask_id, "answered", got, 0.01)
        return str(len(self.asks))

    def result(self, handle: str) -> Answered | None:
        return self.held[handle]


def in_flow(desk: Desk, *said: Any) -> Reader:
    world, reader = desk.world, Reader(*said)
    world.ports = replace(world.ports, reasoner=reader)
    world.parts = replace(world.parts, supervisor=desk.who)
    return reader


def still(ids: list[str]) -> list[dict[str, Any]]:
    return answer(resolved=tuple(resolved(i, "no") for i in ids))


def mended(ids: list[str]) -> list[dict[str, Any]]:
    return answer(resolved=tuple(resolved(i, "yes") for i in ids))


def test_a_wrong_thing_goes_back_and_the_mended_work_is_ready(desk: Desk) -> None:
    reader = in_flow(desk, answer(finding()), mended)
    assert desk.world.tick().ending == desk.world.tick().ending == "send_back"
    row = desk.world.outcome()["properties"][-1]
    assert (row["property"], row["by"], row["outcome"]) == ("open", "supervisor", "send_back")
    desk.write(docx("The boat is red.", *TEXT[1:]))
    assert desk.world.tick().ending == "ready"
    assert len(reader.asks) == 2


def test_the_same_wrong_thing_through_two_fixes_holds(desk: Desk) -> None:
    in_flow(desk, answer(finding()), still, still)
    endings = []
    for n in range(3):
        desk.write(docx(TEXT[0], f"Try {n}."))
        endings.append(desk.world.tick().ending)
    assert endings == ["send_back", "send_back", "hold"]


def test_an_answer_out_of_form_is_asked_once_more(desk: Desk) -> None:
    reader = in_flow(desk, [{"accept": True}], answer())
    ending = desk.world.tick().ending
    ending = desk.world.tick().ending if ending == "waiting" else ending
    assert ending == "ready" and len(reader.asks) == 2


def test_only_what_cannot_be_shown_leaves_the_work_ready(desk: Desk) -> None:
    in_flow(desk, answer(finding(quote="boat is blue"), finding(mark="B")))
    assert desk.world.tick().ending == "ready"


def test_the_module_alone_never_calls_work_ready(desk: Desk) -> None:
    desk.world.parts = replace(desk.world.parts, supervisor=supervisor)
    assert desk.world.tick().ending != "ready"


# -- the brief --


def test_the_brief_says_the_form_code_checks() -> None:
    brief = supervisor.BRIEF.read_text(encoding="utf-8")
    words = [*supervisor.KINDS, *(k for keys in (supervisor._FINDING, supervisor._AGAINST, supervisor._RESOLVED, supervisor._REMEMBER) for k in keys)]  # fmt: skip
    assert [w for w in words if f'"{w}"' not in brief and f"`{w}`" not in brief] == []
