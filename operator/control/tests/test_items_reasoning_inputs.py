"""What the reasoning rows read, and the invented desk their tests share."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control.asking import Asking, NotYet, in_form
from control.items import reasoning_inputs as given
from control.items import reasoning_search as search
from control.items.reasoning_search import Index
from control.pack import load
from control.ports import Answered, Ask, Ports
from control.pricing import Price, typical
from control.reasoners.scripted import Saved, Scripted
from control.state import State
from workrunner.standins.clock import ManualClock

CHECKER = {"model_key": "first", "read_usd": 1.0, "wall_s": 300}
Judge = Callable[[Ask], dict[str, tuple[str, str]]]  # the broken items, each with its label and quote


_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_PACKAGE = {
    "[Content_Types].xml": """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\
<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" \
ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override \
PartName="/word/styles.xml" \
ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>""",
    "_rels/.rels": """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\
<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" \
Target="word/document.xml"/></Relationships>""",
    "word/_rels/document.xml.rels": """<Relationships \
xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" \
Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>\
</Relationships>""",
    "word/styles.xml": f"""<w:styles {_W}><w:style w:type="paragraph" w:default="1" w:styleId="Normal">\
<w:name w:val="Normal"/></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>\
<w:basedOn w:val="Normal"/></w:style></w:styles>""",
}


def _p(said: str, heading: bool = False) -> str:
    style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' if heading else ""
    return f'<w:p>{style}<w:r><w:t xml:space="preserve">{escape(said)}</w:t></w:r></w:p>'


def word(*paras: str, headings: Sequence[str] = (), table: Sequence[Sequence[str]] = ()) -> bytes:
    """A Word file made of the standard library alone: the job that runs these tests has no other."""
    body = "".join(_p(p, p in headings) for p in paras)
    if table:
        grid = "<w:gridCol/>" * len(table[0])
        rows = "".join(f"<w:tr>{''.join(f'<w:tc>{_p(c)}</w:tc>' for c in r)}</w:tr>" for r in table)
        body += f"<w:tbl><w:tblPr/><w:tblGrid>{grid}</w:tblGrid>{rows}</w:tbl>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in {
            **_PACKAGE,
            "word/document.xml": f"<w:document {_W}><w:body>{body}<w:sectPr/></w:body></w:document>",
        }.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + xml)
    return out.getvalue()


def row(runs: str) -> cl.Property:
    """The shipped row a callable answers for."""
    return next(p for p in cl.load().properties if p.runs.rpartition(":")[2] in (runs, f"reply_{runs}"))


class Reader:
    """The scripted reasoner, its saved answer to each ask written by a judge when it is first asked."""

    def __init__(self, clock: ManualClock, judge: Judge) -> None:
        self.judge, self.clock = judge, clock
        self.asked: list[Ask] = []
        self._scripted = Scripted([], clock)

    def start(self, ask: Ask) -> str:
        if ask.ask_id not in {a.ask_id for a in self.asked}:
            answered = Answered(ask.ask_id, "answered", answers(ask, self.judge(ask)), 0.01)
            assert in_form(ask, answered)
            self._scripted._by_id[ask.ask_id] = [Saved(answered)]
        self.asked.append(ask)
        return self._scripted.start(ask)

    def result(self, handle: str) -> Answered | None:
        return self._scripted.result(handle)


def answers(ask: Ask, broken: dict[str, tuple[str, str]]) -> list[dict[str, Any]]:
    out = []
    for i in ask.items:
        at, quote = broken.get(i.item, ("", ""))
        file, _, place = at.rpartition(" | ")
        out.append({"property": i.property, "item": i.item, "answer": "broken" if quote else "met", "file": file,
                    "place": place, "quote": quote, "why": ""})  # fmt: skip
    return out


class Desk:
    """One request's row home."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.files: list[dict[str, Any]] = []
        self.built: list[dict[str, Any]] = []
        self.result: dict[str, Any] = {"form": "new_document", "message": "The letter is filed."}
        self.checker: dict[str, Any] = {"checker": CHECKER, "pack": "law_ca"}
        self.put("inputs/request/request.txt", "Please draft the letter to the caretaker.")

    def put(self, at: str, said: str | bytes) -> Path:
        path = self.home / at
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(said.encode() if isinstance(said, str) else said)
        return path

    def matter(self, **files: list[str]) -> None:
        index = []
        for n, (name, pages) in enumerate(files.items(), 1):
            text = "\n".join(f"=== {name} | page {i} ===\n{p}" for i, p in enumerate(pages, 1))
            self.put(f"prepared/text/{name}.txt", text)
            index.append({"name": name, "file_id": f"id-{n}", "text": f"text/{name}.txt", "pages": len(pages)})
        self.put("prepared/index.json", json.dumps({"files": index}))

    def draft(self, name: str, data: bytes, base: bytes | None = None, examples: Sequence[bytes] = ()) -> None:
        path = self.put(f"work/{name}", data)
        built: dict[str, Any] = {"name": name, "exhibit": False, "examples": []}
        if base is not None:
            self.put("inputs/base/base.docx", base)
            built["base"] = "inputs/base/base.docx"
        for n, example in enumerate(examples):
            self.put(f"inputs/examples/{n}.docx", example)
            built["examples"].append(f"inputs/examples/{n}.docx")
        self.files = [f for f in self.files if f["name"] != name] + [{"name": name, "path": str(path)}]
        self.built = [b for b in self.built if b["name"] != name] + [built]

    def exhibit(self, name: str, data: bytes, mark: str = "", pages: int = 1) -> None:
        path = self.put(f"work/{name}", data)
        self.files.append({"name": name, "path": str(path)})
        sha = hashlib.sha256(data).hexdigest()
        self.built.append({"name": name, "exhibit": True, "sha256": sha, "mark": mark, "pages": pages})

    def lines(self, *texts: str) -> None:
        said = [{"number": n, "entry_id": f"{n:020x}", "text": t, "person": None, "stated_on": "2031-02-03"}
                for n, t in enumerate(texts, 1)]  # fmt: skip
        self.put("inputs/profile.json", json.dumps(said))

    def ctx(self, reader: Any = None, clock: Any = None) -> cr.Ctx:
        self.put("build.json", json.dumps({"files": self.built}))
        self.put("result.json", json.dumps({**self.result, "files": self.files}))
        none: Any = None
        return cr.load_work(self.home, Ports(none, none, reader, clock), self.checker)

    def says(self, runs: str, ctx: cr.Ctx | None = None) -> list[Ask | cr.Found]:
        listed = row(runs)
        call = cl.built(listed)
        assert call is not None
        return call(ctx or self.ctx(), listed, ())

    def asks(self, runs: str, ctx: cr.Ctx | None = None) -> list[Ask]:
        return [a for a in self.says(runs, ctx) if isinstance(a, Ask)]

    def run(self, runs: str, judge: Judge) -> tuple[cr.Checked, Reader]:
        """The row alone, through the runner, with its real plants and rebuttals."""
        from control import plants_gate, rebuttals

        clock = ManualClock(self.home.parent / "clock.db")
        reader, state = Reader(clock, judge), State(self.home)
        prices = {k: Price(1e-6, 1e-6) for k in ("first", "second")}
        asking = Asking(reader, clock, state, "checklist", lambda a: typical(a, prices))
        listed = cl.Checklist(1, (row(runs), *cl.load().rows(cl.READING, cl.CODE)), "a sha")
        run = cr.Run(listed, asking, state, "1", 50.0, "second", plants_gate, rebuttals)
        for _ in range(40):
            try:
                return run(self.ctx(reader, clock)), reader
            except NotYet:
                continue
        raise AssertionError("never ended")


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path / "row")


def texts(ask: Ask) -> dict[str, str]:
    assert isinstance(ask.material, list)
    return {m.label: m.text for m in ask.material}


# -- the seam --------------------------------------------------------------------------------------------------


def test_a_paper_is_read_whole_with_a_table_row_said_once_with_its_headings() -> None:
    got = given.read_paras(
        load("law_ca"),
        "a.docx",
        word("One line.", "", table=[["Day", "Sum"], ["Monday", "$4.00"], ["Friday", "$9.00"]]),
    )
    assert got[0].text == "One line."
    assert sum("$9.00" in p.text for p in got) == 1
    assert len({p.label for p in got}) == len(got)
    assert given.read_paras(load("law_ca"), "a.docx", b"no Word file") == ()


def test_a_walled_file_is_never_read_nor_a_page_of_it_fetched_later(desk: Desk) -> None:
    desk.matter(open=["The gate is green."], shut=["The gate is red."])
    index = json.loads((desk.home / "prepared/index.json").read_text())
    index["files"][1]["walled"] = True
    desk.put("prepared/index.json", json.dumps(index))
    desk.put("pages/id-2/1.txt", "=== shut | page 1 ===\nThe gate is red.")
    desk.put("case-files/files/id-2 shut", b"%PDF")
    got = given.matter(desk.ctx())
    assert set(got.pages) == {("open", 1)}
    assert not got.fetched


def test_a_page_read_later_counts_and_the_leads_own_reading_of_one_does_not(desk: Desk) -> None:
    desk.matter(ledger=["The first page."])
    desk.put("pages/id-1/2.txt", "=== ledger | page 2 ===\nThe second page.")
    desk.put("pages/id-1/3.txt", "=== ledger | page 3 | read by the lead ===\nThe third page.")
    assert set(given.matter(desk.ctx()).pages) == {("ledger", 1), ("ledger", 2)}


def test_a_page_with_no_text_is_its_picture_the_same_wherever_the_file_lies(desk: Desk) -> None:
    one, two = desk.put("a/scan.pdf", b"%PDF one"), desk.put("b/scan.pdf", b"%PDF one")
    first, second = given.picture("scan.pdf", one, 2), given.picture("scan.pdf", two, 2)
    assert first and second and first.sha == second.sha and first.kind == "picture"
    assert given.picture("scan.pdf", one, 3).sha != first.sha  # type: ignore[union-attr]
    assert given.picture("notes.docx", desk.put("a/notes.docx", word("One.")), 1) is None


def test_a_file_is_an_exhibit_by_the_build_record_and_only_while_its_bytes_are_those_recorded(desk: Desk) -> None:
    desk.exhibit("Exhibit A.docx", word("An old letter."))
    assert not given.drafted(desk.ctx())
    desk.put("work/Exhibit A.docx", word("An old letter, retyped."))
    assert [p.name for p in given.drafted(desk.ctx())] == ["Exhibit A.docx"]
    desk.built = []
    assert [p.name for p in given.drafted(desk.ctx())] == ["Exhibit A.docx"]


@pytest.mark.parametrize("gone", ["build.json", "inputs/profile.json", "inputs/request/request.txt"])
def test_what_should_be_there_and_is_not_is_a_fault_never_an_empty_list(desk: Desk, gone: str) -> None:
    desk.draft("a.docx", word("One line."))
    desk.lines("Be brief.")
    ctx = desk.ctx()
    read = {"build.json": given.papers, "inputs/profile.json": given.served}.get(gone, given.thread)
    assert read(ctx)
    (desk.home / gone).unlink()
    with pytest.raises(cr.Fault):
        read(ctx)


@pytest.mark.parametrize("checker", [None, {}, {**CHECKER, "read_usd": 0}, {**CHECKER, "model_key": ""}])
def test_no_reader_named_for_the_request_is_a_fault(desk: Desk, checker: Any) -> None:
    desk.checker |= {"checker": checker}
    with pytest.raises(cr.Fault):
        given.reader(desk.ctx())


# -- the search ------------------------------------------------------------------------------------------------


def test_the_search_finds_the_page_that_gives_another_value() -> None:
    pages = {n: f"Notes of meeting {n} on the weather." for n in range(12)}
    pages[5] = "The ferry ticket cost $41.00."
    pages[8] = "Lunch cost $14.00."
    found = Index("law_ca", pages).find("The ferry ticket cost $14.00.", 2)
    assert {5, 8} <= set(found)


def test_no_page_is_read_twice_by_another_process_or_past_what_is_held(tmp_path: Path, monkeypatch: Any) -> None:
    keep, pages = tmp_path / "control" / "search.db", {n: f"Meeting {n} cost ${n}.00." for n in range(40)}
    read: list[str] = []
    pack = load("law_ca")
    real = pack.values
    monkeypatch.setattr(pack, "values", lambda text: read.append(text) or real(text))
    monkeypatch.setattr(search, "HELD_BYTES", 4_000)
    monkeypatch.setattr(search, "_held", search._Held())  # as in a process that has just begun
    want = Index("law_ca", pages, keep).find("It cost $7.00.", 3)
    assert 7 in want and 0 < search._held.size <= 4_000 and set(pages.values()) < set(read)
    monkeypatch.setattr(search, "_held", search._Held())
    read.clear()
    assert Index("law_ca", pages, keep).find("It cost $7.00.", 3) == want
    assert read == ["It cost $7.00."]
    Index("law_ca", {**pages, 3: "Meeting 3 cost $9.00."}, keep)
    assert read[1:] == ["Meeting 3 cost $9.00."]
    for damaged in (b"no such file at all" * 500, b""):
        keep.write_bytes(damaged)
        monkeypatch.setattr(search, "_held", search._Held())
        assert Index("law_ca", pages, keep).find("It cost $7.00.", 3) == want
    read.clear()
    monkeypatch.setattr(search, "_held", search._Held())
    Index("law_ca", pages, keep)
    assert read == []


def test_a_word_on_every_text_leads_nowhere() -> None:
    assert Index("law_ca", {n: "the harbor office" for n in range(12)}).find("the harbor office", 3) == []
