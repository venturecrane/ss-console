"""The independent reader inside the check (result_verify.py), with a fake reader: no network, no model.

Every name, amount, date, file and token here is invented. The switch is set by each test (never the repo's own
workspaces.json), and the model names and the price of a call are fixed here, not read from the pack's table.
"""

from __future__ import annotations

import datetime as dt

import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import (
    check_exits,
    prepare_reads,
    rehearse_seat,
    result_verify as rv,
    verify_dry,
    verify_reader,
)
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.result_check import File, prepared
from document_deliverables.support.result_cites import Saved
from document_deliverables.support import result_sweep as rs
from document_deliverables.support.verify_reader import Verdict

BILLS = "bills.pdf"
BILL_PAGE = "Valley Imaging statement. Charges $6,900.00. Paid $4,210.00. Balance $2,690.00."
VISIT = "Clinic note, March 4, 2025. Dr. Okafor discussed surgery as one option. Next visit April 1, 2025."
FILLER = [
    f"Paragraph {w} of the letter, with no fact."
    for w in "one two three four five six seven eight nine ten eleven twelve thirteen".split()
]


#: The real switch, kept before the autouse stand-in replaces it.
ENABLED = rv.enabled


class Reader:
    """A fake reader: ``rule(model, statement, page)`` -> (verdict, part); every call recorded; ``down`` raises."""

    def __init__(self, rule: Any = None, *, down: Any = False, boom: bool = False, careless: bool = False) -> None:
        self.rule = rule or (lambda m, s, p: ("states", "other"))
        self.down, self.boom, self.careless, self.calls = down, boom, careless, []

    def _one(self, model: str, s: str, page: str) -> tuple[str, str]:
        """A careful reader never says a page states an amount or a date it does not print (the control)."""
        if not self.careless and ((rs.cents(s) - rs.cents(page)) or (rs.dates(s) - rs.dates(page))):
            return ("differs", "other")
        return self.rule(model, s, page)

    def __call__(self, page: str, statements: list[str], before: list[str], *, model: str, home: Path,
                 client: Any = None) -> list[Verdict]:  # fmt: skip
        self.calls.append((model, page, list(statements)))
        if self.boom:
            raise AssertionError("no call may be made here")
        if self.down:
            raise verify_reader.Unavailable("unreachable", permanent=self.down == "for good")
        return [Verdict(*self._one(model, s, page)) for s in statements]


@pytest.fixture(autouse=True)
def _world(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(rehearse_seat.ENV, raising=False)
    monkeypatch.setattr(rv, "enabled", lambda *a, **k: True)
    monkeypatch.setattr(verify_reader, "models", lambda: ("reader-a", "reader-b"))
    monkeypatch.setattr(verify_reader, "project", lambda page, statements, model, **kw: 0.01 * len(statements))


def _home(tmp_path: Path, pages: dict[str, list[str]], walled: tuple[str, ...] = ()) -> Path:
    home = tmp_path / "workrunner" / "owed-7"
    (home / "prepared" / "text").mkdir(parents=True)
    files = []
    for i, (name, texts) in enumerate(pages.items()):
        body = "".join(f"=== {name} | page {n} ===\n{t}\n" for n, t in enumerate(texts, 1))
        (home / "prepared" / "text" / f"f{i}.txt").write_text(body, encoding="utf-8")
        files.append({"name": name, "file_id": f"id-{i}", "sha256": "0" * 64, "pages": len(texts), "kind": "pdf",
                      "read": list(range(1, len(texts) + 1)), "no_text": [], "text": f"text/f{i}.txt",
                      "walled": name in walled})  # fmt: skip
    (home / "prepared" / "index.json").write_text(json.dumps({"matter": "m-1", "files": files, "pages_read": {}}))
    (home / "prepared" / "READY").touch()
    (home / "cap_usd").write_text("50")
    return home


def _doc(*lines: str) -> bytes:
    return docs.docx("".join(docs.para(docs.run(x)) for x in lines))


def _file(data: bytes, name: str = "Letter.docx", base: bytes | None = None) -> File:
    return File("/staged/" + name, data, name, file_id="fid-9" if base else "", base=base)


def _run(home: Path, files: list[File], reader: Reader, good: dict[str, list[Any]] | None = None,
         bases: dict[str, bytes] | None = None, **kw: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    saved = Saved(home, prepared(home))
    row = {"id": "owed-7", **({"envelope": {"work_kind": work_kind}} if (work_kind := kw.pop("work_kind", "")) else {})}
    return rv.check(home, row, {}, files, saved, good or {}, bases or {}, replay=kw.pop("replay", False),
                    read=reader, **kw)  # fmt: skip


def _run_chron(*a: Any, **kw: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """The reading alone, as a chronology gets it: verify_carried holds no chronology to a declared source."""
    return _run(*a, work_kind="medchron", **kw)


def _differs_on(word: str, part: str) -> Any:
    return lambda m, s, p: ("differs", part) if word in s else ("states", "other")


BILL = {"amount": "$4,210.00", "file": BILLS, "page": 3, "quote": "Paid $4,210.00"}


def test_example_1_an_amount_paid_stated_as_billed_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    data = _doc(*FILLER, "Valley Imaging billed $4,210.00 for the scan.")
    found, notes, skipped = _run(home, [_file(data)], Reader(_differs_on("billed", "amount")), {"bills": [BILL]})
    assert notes == [] and skipped == []
    assert [{k: f[k] for k in ("code", "paragraph", "reference", "page", "what")} for f in found] == [
        {"code": "fact_differs_from_page", "paragraph": 14, "reference": BILLS, "page": 3, "what": "amount"}
    ]
    assert set(found[0]) == {"code", "file", "part", "paragraph", "reference", "page", "what", "say"}


def test_example_2_an_action_only_discussed_stated_as_recommended_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path, {"visit.pdf": [VISIT]})
    reader = Reader(_differs_on("recommended", "action"))
    claim = {"text": "surgery", "file": "visit.pdf", "page": 1, "quote": "discussed surgery as one option"}
    found, _n, _s = _run(
        home, [_file(_doc("Dr. Okafor recommended surgery on March 4, 2025."))], reader, {"claims": [claim]}
    )
    assert [(f["code"], f["reference"], f["what"]) for f in found] == [
        ("fact_differs_from_page", "visit.pdf", "action")
    ]


def test_example_3_a_value_in_another_format_is_no_finding(tmp_path: Path) -> None:
    home = _home(tmp_path, {"r.pdf": ["Paid 1200.00 on 3/4/25. Seen again 4/9/25."]})
    data, good = (
        _doc("She paid $1,200 on March 4, 2025."),
        {"claims": [{"text": "3/4/25", "file": "r.pdf", "page": 1, "quote": "3/4/25"}]},
    )
    reader = Reader(lambda m, s, p: ("states", "amount"))
    assert _run_chron(home, [_file(data)], reader, good) == ([], [], [])
    assert {m for m, _p, _s in reader.calls} == {"reader-a"}  # nothing went to reader B
    home2 = _home(tmp_path / "b", {"r.pdf": ["Paid 1200.00 on 3/4/25. Seen again 4/9/25."]})
    split = Reader(lambda m, s, p: ("differs" if m == "reader-a" else "states", "amount"))
    assert _run_chron(home2, [_file(data)], split, good) == ([], [], [])  # one reader alone refuses nothing
    assert "reader-b" in {m for m, _p, _s in split.calls}


def test_example_4_a_total_on_no_page_is_never_sent(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Charges $1,200.00", "Charges $310.00"]})
    reader = Reader(boom=True)
    assert _run_chron(home, [_file(_doc("Medical expenses total $18,655.40."))], reader) == ([], [], [])
    assert not (home / rv.VERIFIED).exists()


@pytest.mark.parametrize("how", ["replay", "disabled", "rehearsal", "held"])
def test_example_5_no_call_and_nothing_written_when_not_to_read(tmp_path: Path, monkeypatch, how: str) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    if how == "disabled":
        monkeypatch.setattr(rv, "enabled", lambda *a, **k: False)
    if how == "rehearsal":
        (home / rehearse_seat.MARKER).touch()
    if how == "held":
        (tmp_path / "inbox").mkdir()
        (tmp_path / "inbox" / "task-hand-1.md").write_text("take owed-7 by hand")
    data = _doc("Valley Imaging billed $4,210.00.")
    got = _run(home, [_file(data)], Reader(boom=True), {"bills": [BILL]}, replay=how == "replay")
    if how in ("replay", "disabled"):
        assert got == ([], [], [])
    else:  # a held row or a rehearsal reads nothing and says so, as the checking agent does (check_exits.py)
        what = {"rehearsal": check_exits.REHEARSAL, "held": check_exits.HELD}[how]
        assert got == ([], [{"code": "checker_partial", "at": [0, 1], "what": what, "say": check_exits.SAYS[what]}],
                       ["verify"])  # fmt: skip
    assert not (home / rv.VERIFIED).exists() and not (home / prepare_reads.RUNS).exists()


def test_example_5_a_revision_reads_only_its_changed_paragraphs(tmp_path: Path) -> None:
    home = _home(tmp_path, {"r.pdf": ["Seen May 2, 2025. Paid $310.00. Seen June 9, 2025. Paid $95.00. Ref 7781."]})
    base = _doc("Seen on May 2, 2025.", "Paid $310.00.", "Seen on June 9, 2025.", "Reference 7781.")
    now = _doc("Seen on May 2, 2025.", "Paid $95.00.", "Seen on June 9, 2025, again.", "Reference 7781.")
    reader = Reader()
    claims = [{"text": t, "file": "r.pdf", "page": 1, "quote": t} for t in ("May 2, 2025", "June 9, 2025", "7781")]
    bills = [{"amount": a, "file": "r.pdf", "page": 1, "quote": "Paid " + a} for a in ("$310.00", "$95.00")]
    _run(home, [_file(now, base=base)], reader, {"claims": claims, "bills": bills})
    sent = {s for _m, _p, ss in reader.calls for s in ss}
    assert {"Paid $95.00.", "Seen on June 9, 2025, again."} <= sent
    assert not sent & {"Seen on May 2, 2025.", "Reference 7781."}


def test_a_chronology_matched_to_a_run_reads_only_what_changed_from_it(tmp_path: Path) -> None:
    home = _home(tmp_path, {"r.pdf": ["Seen May 2, 2025. Seen June 9, 2025. Seen July 1, 2025."]})
    run_file = _doc("Seen on May 2, 2025.", "Seen on June 9, 2025.")
    now = _doc("Seen on May 2, 2025.", "Seen on June 9, 2025.", "Seen on July 1, 2025.")
    f = _file(now, "Chronology.docx")
    reader = Reader()
    claims = [
        {"text": t, "file": "r.pdf", "page": 1, "quote": t} for t in ("May 2, 2025", "June 9, 2025", "July 1, 2025")
    ]
    _run(home, [f], reader, {"claims": claims}, bases={f.src: run_file})
    lines = {"Seen on May 2, 2025.", "Seen on June 9, 2025.", "Seen on July 1, 2025."}
    sent = {s for _m, _p, ss in reader.calls for s in ss} & lines  # the planted control aside
    assert sent == {"Seen on July 1, 2025."}  # only the row the lead added to the run's file


def test_example_6_a_reader_down_is_not_verified_and_not_the_leads_to_fix(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    found, _n, _s = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(down=True), {"bills": [BILL]})
    assert [(f["code"], f["fixable"]) for f in found] == [("facts_not_verified", False)]


def test_a_reader_down_holds_the_filing_only_for_a_while_then_it_files_unread(tmp_path: Path) -> None:
    """FALSIFIER: wait without a bound and a correct document is never filed while the reader stays down."""
    import os

    from document_deliverables.support import verify_wait

    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    files, good = [_file(_doc("Valley Imaging billed $4,210.00."))], {"bills": [BILL]}
    for _ in range(2):  # inside the wait: still held, every check
        found, _n, _s = _run(home, files, Reader(down=True), good)
        assert [f["code"] for f in found] == ["facts_not_verified"]
    mark = home / verify_wait.MARK
    old = mark.stat().st_mtime - verify_wait.WAIT_S - 5
    os.utime(mark, (old, old))
    assert _run(home, files, Reader(down=True), good) == ([], [{"code": "verify_unreached"}], ["verify"])
    assert not mark.exists()  # the next check starts its own wait
    found, _n, _s = _run(home, files, Reader(down=True), good)
    assert [f["code"] for f in found] == ["facts_not_verified"]


def test_a_reader_that_waiting_will_not_bring_back_never_holds_the_filing(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    got = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(down="for good"), {"bills": [BILL]})
    assert got == ([], [{"code": "verify_unreached"}], ["verify"])


def test_a_read_that_completes_ends_the_wait_and_a_real_difference_is_still_refused(tmp_path: Path) -> None:
    from document_deliverables.support import verify_wait

    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    files, good = [_file(_doc("Valley Imaging billed $4,210.00."))], {"bills": [BILL]}
    _run(home, files, Reader(down=True), good)
    assert (home / verify_wait.MARK).exists()
    found, _n, _s = _run(home, files, Reader(_differs_on("billed", "amount")), good)
    assert [f["code"] for f in found] == ["fact_differs_from_page"] and not (home / verify_wait.MARK).exists()


def test_a_check_told_to_stop_settles_its_spend_and_ends_as_not_read(tmp_path: Path) -> None:
    """FALSIFIER: let the stop kill the process and its reservation stays counted whole, with no check written."""
    import os
    import signal

    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})

    class Stopped(Reader):
        def __call__(self, *a: Any, **k: Any) -> list[Verdict]:
            os.kill(os.getpid(), signal.SIGTERM)
            return super().__call__(*a, **k)

    before = signal.getsignal(signal.SIGTERM)
    found, _n, _s = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Stopped(), {"bills": [BILL]})
    assert [f["code"] for f in found] == ["facts_not_verified"] and signal.getsignal(signal.SIGTERM) is before
    assert prepare_reads.unsettled(home, "verify-") == 0  # settled, not left at its whole limit


def test_example_7_a_fault_in_the_verify_code_is_a_note_and_the_filing_goes_on(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, {BILLS: [BILL_PAGE]})
    monkeypatch.setattr(vs, "statements", lambda *a: 1 / 0)
    got = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(boom=True))
    assert got == ([], [{"code": "verify_crashed"}], ["verify"])


def test_a_control_answered_as_stated_twice_sets_the_reading_aside_and_holds_nothing(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    reader = Reader(careless=True)  # it answers every statement "states", the planted one too
    found, notes, skipped = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], reader, {"bills": [BILL]})
    assert found == [] and notes == [{"code": "verify_control_missed"}] and skipped == ["verify"]
    assert len(reader.calls) == 2 and all(m == "reader-a" for m, _p, _s in reader.calls)  # tried once more, never B
    assert not (home / rv.VERIFIED).exists() or "states" not in (home / rv.VERIFIED).read_text()


def test_the_second_check_of_the_same_result_makes_no_call(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    files, good = [_file(_doc("Valley Imaging billed $4,210.00."))], {"bills": [BILL]}
    first = _run(home, files, Reader(_differs_on("billed", "amount")), good)
    again = Reader(boom=True)
    assert _run(home, files, again, good) == first and again.calls == []
    assert len(list((home / prepare_reads.RUNS).glob("verify-*.given"))) == 1  # the second reserved nothing


def test_a_walled_file_is_never_a_page_to_read(tmp_path: Path) -> None:
    home = _home(tmp_path, {"email.pdf": [BILL_PAGE]}, walled=("email.pdf",))
    assert _run_chron(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(boom=True)) == ([], [], [])


def test_over_the_ceiling_nothing_is_read_and_nothing_is_held(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    monkeypatch.setattr(verify_reader, "project", lambda page, statements, model: 1000.0)
    got = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(boom=True), {"bills": [BILL]})
    assert got == ([], [{"code": "verify_over_cap"}], ["verify"])  # not read, and never a reason not to file


def test_past_the_wall_bound_the_rest_is_not_verified_and_what_was_read_is_kept(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    ticks = iter([0.0, 0.0, 1000.0, 1000.0, 1000.0])
    reader = Reader(_differs_on("billed", "amount"))
    found, _n, _s = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], reader, {"bills": [BILL]},
                         wall_s=60.0, clock=lambda: next(ticks))  # fmt: skip
    assert [f["code"] for f in found] == ["facts_not_verified"] and len(reader.calls) == 1
    assert json.loads((home / rv.VERIFIED).read_text())["verdicts"]  # reader A's verdicts kept for the next run


def test_falsifier_no_statement_or_page_words_are_stored_or_reported(tmp_path: Path) -> None:
    token = "ZQXV7731"
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", f"{BILL_PAGE} Account {token}."]})
    data = _doc(f"Valley Imaging billed $4,210.00 on account {token}.")
    found, _n, _s = _run(home, [_file(data)], Reader(_differs_on("billed", "amount")), {"bills": [BILL]})
    assert found and token not in json.dumps(found)
    stored = (home / rv.VERIFIED).read_text()
    assert token not in stored and "Valley" not in stored and "billed" not in stored


def test_variation_a_report_date_stated_as_the_date_of_service_is_refused(tmp_path: Path) -> None:
    page = "Imaging report dated May 9, 2025. Date of service: May 2, 2025. Copy sent May 20, 2025."
    home = _home(tmp_path, {"mri.pdf": [page]})
    claim = {"text": "May 9, 2025", "file": "id-0", "page": 1, "quote": "Imaging report dated May 9, 2025."}
    reader = Reader(lambda m, s, p: ("states", "date") if "May 2," in s else ("differs", "date"))
    found, _n, _s = _run(home, [_file(_doc("Ms. Lark was scanned on May 9, 2025."))], reader, {"claims": [claim]})
    # the claim named its file by id; the page is the name's, and it was read as claimed. A control that swapped
    # in the date of service is true of the page: the retry planted another date, and the reading stood.
    assert [(f["code"], f["reference"], f["what"]) for f in found] == [("fact_differs_from_page", "mri.pdf", "date")]


def test_a_page_silent_to_both_readers_refuses_nothing(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    reader = Reader(lambda m, s, p: ("silent", "amount"))
    assert _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], reader, {"bills": [BILL]})[0] == []


def test_an_image_page_saved_by_file_id_is_read(tmp_path: Path) -> None:
    home = _home(tmp_path, {"scan.pdf": ["", ""]})
    (home / "pages" / "id-0").mkdir(parents=True)
    (home / "pages" / "id-0" / "2.txt").write_text(f"=== scan.pdf | page 2 ===\n{VISIT}\n")
    reader = Reader()
    claim = {"text": "March 4, 2025", "file": "scan.pdf", "page": 2, "quote": "March 4, 2025"}
    _run(home, [_file(_doc("Dr. Okafor recommended surgery on March 4, 2025."))], reader, {"claims": [claim]})
    assert reader.calls and all(p == VISIT + "\n" or VISIT in p for _m, p, _s in reader.calls)


# -- the switch ------------------------------------------------------------------------------------------------


def _switch(tmp_path: Path, slug: str | None, body: str) -> tuple[Path, Path]:
    slug_file, spaces = tmp_path / "slug", tmp_path / "workspaces.json"
    if slug is not None:
        slug_file.write_text(slug + "\n")
    spaces.write_text(body)
    return slug_file, spaces


@pytest.mark.parametrize(("slug", "body", "on"), [
    (None, '{"workspaces": {"acme": {"monitor": {"verify": true}}}}', False),
    ("other", '{"workspaces": {"acme": {"monitor": {"verify": true}}}}', False),
    ("acme", "{not json", False),
    ("acme", '{"workspaces": {"acme": {"monitor": {"verify": "yes"}}}}', False),
    ("acme", '{"workspaces": {"acme": {"monitor": {}}}}', False),
    ("acme", '{"workspaces": {"acme": {"monitor": {"verify": true}}}}', True),
])  # fmt: skip
def test_the_switch_is_on_only_for_monitor_verify_true(tmp_path: Path, monkeypatch, slug, body, on) -> None:
    assert ENABLED(*_switch(tmp_path, slug, body)) is on


# -- the dry count ---------------------------------------------------------------------------------------------


def test_dry_prints_counts_and_sources_gone(tmp_path: Path, capsys) -> None:
    pytest.importorskip("docx")  # the task runner's Word reader locates a key line
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    letter = tmp_path / "staged" / "Letter.docx"
    letter.parent.mkdir()
    data = docs.docx(
        docs.para(docs.run("Valley Imaging billed $4,210.00."))
        + docs.table(
            [docs.cell(docs.para(docs.run("Ms. Lark paid $6,900.00."))), docs.cell(docs.para(docs.run("Unrelated.")))]
        )
    )
    letter.write_bytes(data)
    result = {"form": "new_document", "files": [{"path": str(letter), "name": "Letter.docx"}],
              "bills": [BILL, {**BILL, "amount": "$6,900.00", "quote": "Charges $6,900.00"}]}  # fmt: skip
    (tmp_path / "result.json").write_text(json.dumps(result))
    key = tmp_path / "key.jsonl"
    key.write_text("\n".join([
        json.dumps({"file": "Letter.docx", "paragraph": 1, "counted_as": "doc.paragraphs[0]", "kind": "wrong_fact",
                    "source_file": f"id-0 {BILLS}", "page": 3}),
        json.dumps({"file": "Letter.docx", "paragraph": None, "counted_as": "doc.tables[0].rows[0].cells[0]",
                    "kind": "wrong_fact", "source_file": f"id-0 {BILLS}", "page": 3}),
        json.dumps({"file": "Letter.docx", "counted_as": "doc.paragraphs[0]", "kind": "missing_fact"}),
        "not json",
    ]))  # fmt: skip
    assert verify_dry.main(["dry", str(home), "--result", str(tmp_path / "result.json"), "--key", str(key)]) == 0
    out = capsys.readouterr().out
    assert "documents 1" in out and "placed claimed 2 unplaced 0" in out
    assert "key lines 2 other_kinds 1 unreadable 1" in out
    assert "key 1 located yes extracted yes placed yes page yes" in out
    assert "key 2 located yes extracted yes placed yes page yes" in out
    assert "Valley" not in out and "Lark" not in out and not (home / rv.VERIFIED).exists()
    gone = tmp_path / "gone"
    gone.mkdir()
    assert verify_dry.main(["dry", str(gone), "--result", str(tmp_path / "result.json")]) == 1
    assert capsys.readouterr().out.strip() == "sources gone"


def _silent(m: str, s: str, p: str) -> tuple[str, str]:
    return ("differs", "amount")


def test_a_claim_naming_its_file_by_id_keeps_its_claimed_page(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    by_id = {**BILL, "file": "id-0"}  # prepare's text is kept by the file's name
    found, _n, _s = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(_silent), {"bills": [by_id]})
    assert [(f["code"], f["reference"], f["page"]) for f in found] == [("fact_differs_from_page", BILLS, 3)]


def test_a_claim_naming_its_file_by_name_finds_text_saved_by_id(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", ""]})  # page 3 is an image prepare did not read
    (home / "pages" / "id-0").mkdir(parents=True)
    (home / "pages" / "id-0" / "3.txt").write_text(f"=== {BILLS} | page 3 ===\n{BILL_PAGE}\n")
    found, _n, _s = _run(home, [_file(_doc("Valley Imaging billed $4,210.00."))], Reader(_silent), {"bills": [BILL]})
    assert [(f["code"], f["reference"], f["page"]) for f in found] == [("fact_differs_from_page", BILLS, 3)]


def test_a_page_cited_for_a_date_never_refuses_an_amount_it_prints_in_another_role(tmp_path: Path) -> None:
    """FALSIFIER: count any ``differs`` and a true sentence is refused on a page its author cited only for the
    date, with no page the lead can cite to clear it."""
    page = "Visit March 3, 2025. Charge for this visit $1,284.50."
    home = _home(tmp_path, {"visit.pdf": [page]})
    claim = {"text": "March 3, 2025", "file": "visit.pdf", "page": 1, "quote": "Visit March 3, 2025."}
    text = "Plaintiff was seen on March 3, 2025, and she has paid $1,284.50 toward her care."
    got = _run_chron(home, [_file(_doc(text))], Reader(_differs_on("paid", "amount")), {"claims": [claim]})
    assert got[0] == []
    home2 = _home(tmp_path / "b", {"visit.pdf": [page]})  # its own row: no verdict kept from the read above
    dated = _run_chron(home2, [_file(_doc(text))], Reader(_differs_on("paid", "date")), {"claims": [claim]})
    assert [f["code"] for f in dated[0]] == ["fact_differs_from_page"]  # the part it was cited for still refuses


def _table_doc(*rows: tuple[str, ...]) -> bytes:
    return docs.docx(
        docs.para(docs.run("The charges are set out below."))
        + docs.table(*[[docs.cell(docs.para(docs.run(c))) for c in row] for row in rows])
    )


def test_a_paid_amount_under_a_billed_heading_in_a_table_is_refused(tmp_path: Path) -> None:
    """FALSIFIER: read the cell's bare figure and every page that prints the number states it; the heading it was
    put under is never read (the 2026-12-21 shape: the label was in the column heading)."""
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    data = _table_doc(("Provider", "Billed"), ("Valley Imaging", "$4,210.00"))
    reader = Reader(_differs_on("Billed", "amount"))
    found, _n, _s = _run(home, [_file(data)], reader, {"bills": [BILL]})
    assert [(f["code"], f["reference"], f["page"], f["what"]) for f in found] == [
        ("fact_differs_from_page", BILLS, 3, "amount")
    ]
    assert any("Valley Imaging | Billed: $4,210.00" in ss for _m, _p, ss in reader.calls)


def test_the_same_table_under_a_paid_heading_passes(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    data = _table_doc(("Provider", "Paid"), ("Valley Imaging", "$4,210.00"))
    assert _run(home, [_file(data)], Reader(_differs_on("Billed", "amount")), {"bills": [BILL]}) == ([], [], [])


def test_a_table_figure_is_never_read_on_another_rows_page(tmp_path: Path) -> None:
    """FALSIFIER: place a figure by its amount alone and one provider's $4,210.00 is read on another's bill."""
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    data = _table_doc(("Provider", "Billed"), ("Desert Ortho", "$4,210.00"))
    reader = Reader(lambda m, s, p: ("differs", "amount"))
    assert _run(home, [_file(data)], reader, {"bills": [BILL]})[0] == [] and reader.calls == []


PAID_AS_BILLED = "Valley Imaging billed $4,210.00 for the scan."


def test_a_figure_no_claim_covers_is_refused_when_every_page_that_prints_it_differs(tmp_path: Path) -> None:
    """FALSIFIER: read only what a claim cites and a wrong figure the lead cited nowhere is never read (the
    2026-12-21 replay: 190 of 1,682 statements read)."""
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    found, _n, _s = _run_chron(home, [_file(_doc(*FILLER, PAID_AS_BILLED))], Reader(_differs_on("billed", "amount")))
    assert [(f["code"], f["reference"], f["page"], f["what"]) for f in found] == [
        ("fact_differs_from_page", BILLS, 3, "amount")
    ]


def test_a_figure_no_claim_covers_passes_when_one_page_states_it_or_is_silent(tmp_path: Path) -> None:
    ledger = "Valley Imaging ledger. Billed $4,210.00 for the scan."
    data = _doc(*FILLER, PAID_AS_BILLED)

    def one_states(m: str, s: str, p: str) -> tuple[str, str]:
        return ("differs", "amount") if "Paid $4,210.00" in p and "billed" in s else ("states", "other")

    def one_silent(m: str, s: str, p: str) -> tuple[str, str]:
        if "billed" not in s:
            return ("states", "other")
        return ("differs", "amount") if "Paid" in p else ("silent", "other")

    def another_part(m: str, s: str, p: str) -> tuple[str, str]:
        return ("differs", "name") if "billed" in s else ("states", "other")

    two = {BILLS: ["Cover.", ledger, BILL_PAGE]}
    assert _run_chron(_home(tmp_path / "a", two), [_file(data)], Reader(one_states))[0] == []
    assert _run_chron(_home(tmp_path / "b", two), [_file(data)], Reader(one_silent))[0] == []
    one = {BILLS: ["Cover.", "Index.", BILL_PAGE]}
    assert _run_chron(_home(tmp_path / "c", one), [_file(data)], Reader(another_part))[0] == []


def test_a_figure_no_claim_covers_is_not_read_when_it_cannot_be_settled(tmp_path: Path) -> None:
    data = _doc(*FILLER, PAID_AS_BILLED)
    wide = _home(tmp_path / "wide", {BILLS: [BILL_PAGE] * 5})  # printed on more pages than are read
    dark = _home(tmp_path / "dark", {BILLS: ["Cover.", "", BILL_PAGE]})  # a page with no text may be the one
    absent = _home(tmp_path / "absent", {BILLS: ["Cover.", "Index."]})  # no page prints it: the sweep's to refuse
    for home in (wide, dark, absent):
        reader = Reader(lambda m, s, p: ("differs", "amount"))
        assert _run_chron(home, [_file(data)], reader)[0] == [] and reader.calls == []
    wordy = Reader(lambda m, s, p: ("differs", "amount"))  # no amount and no date: read nowhere
    assert (
        _run_chron(
            _home(tmp_path / "w", {BILLS: [BILL_PAGE]}), [_file(_doc(*FILLER, "Valley Imaging did the scan."))], wordy
        )[0]
        == []
    )
    assert wordy.calls == []


def _amount_differs(m: str, s: str, p: str) -> tuple[str, str]:
    """An honest reader of these tests: a page that says the figure was billed or charged states a billed
    sentence; one that prints it any other way differs on the amount."""
    if "billed" not in s.lower():
        return ("states", "other")
    return ("states", "other") if re.search(r"billed|charges", p, re.I) else ("differs", "amount")


@pytest.mark.parametrize(
    "pages",
    [
        {BILLS: ["Total charges 4,210", "Paid $4,210.00"]},  # the support writes the number another way
        {BILLS: ["Charges $4, 210.00 for the scan", "Paid $4,210.00"]},  # a space inside the number
        {BILLS: ["Total charges 4210 00", "Paid $4,210.00"]},  # cents in their own box
        {BILLS: ["Total charges $4,21O.OO", "Paid $4,210.00"]},  # a scan's letter O for a zero
        {BILLS: ["Charges of four thousand two hundred ten dollars", "Paid $4,210.00"]},  # in words
        {"police.pdf": ["Collision on March 4, 2025."], BILLS: ["Billed $4,210.00"],
         "ledger.pdf": ["03/04/2025 deposit received $4,210.00"]},  # a third page prints both by chance
    ],
)  # fmt: skip
def test_a_true_sentence_is_never_refused_because_its_page_writes_the_figure_another_way(
    tmp_path: Path, pages: dict[str, list[str]]
) -> None:
    """FALSIFIER: look for the figure only as code parses it, or only on a page printing every value, and the page
    that states it is not among those read: every page read differs, and a true sentence is refused."""
    data = _doc(*FILLER, "After the March 4, 2025 collision, Valley Imaging billed $4,210.00 for the scan.")
    reader = Reader(_amount_differs, careless=True)
    assert _run_chron(_home(tmp_path, pages), [_file(data)], reader)[0] == [] and reader.calls


def test_a_figure_is_not_looked_for_when_the_record_is_not_whole_or_it_may_come_from_elsewhere(tmp_path: Path) -> None:
    data = _doc(*FILLER, PAID_AS_BILLED)

    def unread(home: Path, good: dict[str, list[Any]] | None = None) -> bool:
        reader = Reader(lambda m, s, p: ("differs", "amount"))
        return _run_chron(home, [_file(data)], reader, good) == ([], [], []) and reader.calls == []

    assert unread(_home(tmp_path / "walled", {BILLS: [BILL_PAGE], "police.pdf": ["Report."]}, walled=("police.pdf",)))
    short = _home(tmp_path / "short", {BILLS: [BILL_PAGE]})  # the index knows more pages than were saved
    index = json.loads((short / "prepared" / "index.json").read_text())
    index["files"][0]["pages"] = 40
    (short / "prepared" / "index.json").write_text(json.dumps(index))
    assert unread(short)
    asked = _home(tmp_path / "asked", {BILLS: [BILL_PAGE]})  # the request itself gives the figure
    (asked / "inputs" / "request").mkdir(parents=True)
    (asked / "inputs" / "request" / "thread.txt").write_text("Please use $4,210.00 for the scan.")
    assert unread(asked)
    lead = _home(tmp_path / "lead", {BILLS: [BILL_PAGE]})  # a file only the lead read, of unknown length
    (lead / "pages" / "id-x").mkdir(parents=True)
    (lead / "pages" / "id-x" / "1.txt").write_text("=== lead.pdf | page 1 ===\nCover sheet.\n")
    assert unread(lead)
    copy = _home(tmp_path / "copy", {BILLS: ["Cover.", "Index.", BILL_PAGE], "bills (1).pdf": ["x"]})
    index = json.loads((copy / "prepared" / "index.json").read_text())  # a second copy of a listed file is no gap
    index["files"][1] |= {"duplicate_of": BILLS, "text": index["files"][0]["text"], "pages": 3}
    (copy / "prepared" / "index.json").write_text(json.dumps(index))
    assert not unread(copy)
    typed = _home(tmp_path / "typed", {BILLS: [BILL_PAGE]})  # a matter field gives the figure
    (typed / "prepared" / "record.json").write_text(json.dumps({"offer": "$4,210.00"}))
    assert unread(typed)
    summed = _home(tmp_path / "summed", {BILLS: [BILL_PAGE, "Charges $4,000.00.", "Charges $210.00."]})
    bills = [{"amount": "$4,000.00", "file": BILLS, "page": 2, "quote": "Charges $4,000.00"},
             {"amount": "$210.00", "file": BILLS, "page": 3, "quote": "Charges $210.00"}]  # fmt: skip
    assert unread(summed, {"bills": bills})  # a sum of cited amounts that one page happens to print


def test_a_date_no_claim_covers_is_read_only_when_it_is_far_from_the_day_of_writing(tmp_path: Path) -> None:
    home = _home(tmp_path, {"visit.pdf": [VISIT]})
    index = json.loads((home / "prepared" / "index.json").read_text())
    (home / "prepared" / "index.json").write_text(json.dumps({**index, "timezone": "America/Phoenix"}))
    old = Reader(lambda m, s, p: ("differs", "date") if "Surgery" in s else ("states", "other"))
    found, _n, _s = _run(home, [_file(_doc(*FILLER, "Surgery was performed on March 4, 2025."))], old)
    assert [(f["code"], f["what"]) for f in found] == [("fact_differs_from_page", "date")]
    today = rs.firm_today("America/Phoenix")
    assert today is not None
    page = f"Printed on {today:%B} {today.day}, {today.year}. Clinic note."
    home = _home(tmp_path / "now", {"visit.pdf": [page]})
    index = json.loads((home / "prepared" / "index.json").read_text())
    (home / "prepared" / "index.json").write_text(json.dumps({**index, "timezone": "America/Phoenix"}))
    reader = Reader(lambda m, s, p: ("differs", "date"))
    letter = _doc(*FILLER, f"This letter is dated {today:%B} {today.day}, {today.year}.")
    assert _run(home, [_file(letter)], reader)[0] == [] and reader.calls == []


def test_a_found_table_figure_keeps_every_page_whatever_its_row_label(tmp_path: Path) -> None:
    """FALSIFIER: drop a found page that lacks the row label's words and the page that states the figure (the
    provider's name written out in full) is not read: the one page left differs, and a true row is refused."""
    pages = {BILLS: ["Desert Orthopedics statement. Billed $4,210.00.", "Referral to Desert Ortho. Paid $4,210.00."]}
    data = _table_doc(("Provider", "Billed"), ("Desert Ortho", "$4,210.00"))
    assert _run_chron(_home(tmp_path, pages), [_file(data)], Reader(_amount_differs))[0] == []


def test_the_loose_reader_is_never_narrower_than_the_systems_own() -> None:
    from document_deliverables.support import verify_found as vf

    for form in ("DOS: 04-MAR-2025", "04-Mar-25", "4-Mar-2025", "4th of March, 2025", "03/04/2025", "3.4.25",
                 "Mar 4,2025", "March 4th", "20250304", "the 4th day of March, 2025"):  # fmt: skip
        assert vf.prints_date(form, "2025-03-04"), form
    assert not vf.prints_date("04/03/2026 and May 4, 2025", "2025-03-04")
    for form in ("$4,210.00", "4,210", "4210 00", "$4, 210.00", "USD 4210", "4,210.-", "4,2l0.00", "($4,210.00)"):
        assert vf.prints_amount(form, 421000), form
    assert not any(vf.prints_amount(x, 421000) for x in ("14,210.00", "4,210,000", "42.10", "page 4, 210 lines 3"[:6]))


def test_an_amount_no_bill_claim_or_sum_carries_goes_back_before_anything_is_read(tmp_path: Path) -> None:
    """FALSIFIER: let any amount the pages print stand and a paid amount called billed is filed with no source,
    read (if at all) on the page of a claim that only shares a name (the 2026-12-21 cause, measured)."""
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE], "police.pdf": ["Report."]}, walled=("police.pdf",))
    data = _table_doc(("Provider", "Billed"), ("Valley Imaging", "$4,210.00"))
    name_only = {"text": "Valley Imaging", "file": BILLS, "page": 1, "quote": "Cover."}
    reader = Reader()
    found, notes, skipped = _run(home, [_file(data)], reader, {"claims": [name_only]})
    assert [(f["code"], f["paragraph"]) for f in found] == [("amount_has_no_source", 5)]
    assert notes == [] and skipped == [] and reader.calls == []
    reader = Reader(_differs_on("Billed", "amount"))  # once the lead names its page, it is read there and refused
    found, _n, _s = _run(home, [_file(data)], reader, {"claims": [name_only], "bills": [BILL]})
    assert [(f["code"], f["page"], f["what"]) for f in found] == [("fact_differs_from_page", 3, "amount")]


def test_an_amount_with_a_source_or_from_the_request_or_in_a_chronology_is_not_sent_back(tmp_path: Path) -> None:
    letter = _doc(*FILLER, "The scan cost $4,210.00, the visit $310.00, and together $4,520.00; we demand $50,000.00.")
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    (home / "inputs" / "request").mkdir(parents=True)
    (home / "inputs" / "request" / "thread.txt").write_text("Demand the $50,000.00 policy limit.")
    good = {"bills": [BILL], "claims": [{"text": "$310.00 visit", "file": BILLS, "page": 1, "quote": "Cover."}]}
    saved = Saved(home, prepared(home))

    def codes(result: dict[str, Any], row: dict[str, Any]) -> list[str]:
        found = rv.check(home, row, result, [_file(letter)], saved, good, {}, replay=False, read=Reader())[0]
        return [f["code"] for f in found]

    assert codes({"sums": [{"amount": "$4,520.00", "add": [0, 1]}]}, {"id": "owed-7"}) == []
    assert codes({}, {"id": "owed-7"}) == []  # a sum of two cited amounts needs no declaration
    bare = {"bills": [BILL]}
    again = rv.check(home, {"id": "owed-7"}, {}, [_file(letter)], saved, bare, {}, replay=False, read=Reader())[0]
    assert [f["code"] for f in again] == ["amount_has_no_source"]
    chron = {"id": "owed-7", "envelope": {"work_kind": "medchron"}}
    assert rv.check(home, chron, {}, [_file(letter)], saved, bare, {}, replay=False, read=Reader())[0] == []


def test_a_revision_keeps_the_amount_its_live_file_states_and_a_letter_its_bill_totals(tmp_path: Path) -> None:
    """FALSIFIER: hold a revision to a source for the figure the firm's own live file states, or a letter to a
    declared sum for the total its bills add to, and a correct document can never be cleared."""
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE], "other.pdf": ["Ledger."]})
    live = _doc(*FILLER, "Plaintiff demands $250,000.00 by January 5, 2027.")
    new = _doc(*FILLER, "Plaintiff demands $250,000.00 by January 19, 2027.")
    assert _run(home, [_file(new, base=live)], Reader())[0] == []
    assert [f["code"] for f in _run(home, [_file(new)], Reader())[0]] == ["amount_has_no_source"]
    bills = [
        {"amount": a, "file": BILLS, "page": 3, "quote": "q"} for a in ("$100.00", "$200.00", "$300.00", "$400.00")
    ]
    bills += [{"amount": "$50.00", "file": "other.pdf", "page": 1, "quote": "q"}]
    good = {"bills": bills, "claims": [{"text": "$15,000.00 limit", "file": BILLS, "page": 1, "quote": "Cover."}]}
    letter = _doc(*FILLER, "Valley charges total $1,000.00 and all medical charges total $1,050.00.")
    assert _run(home, [_file(letter)], Reader(), good)[0] == []
    paid = {**good, "paid": [bills[3]], "sums": [60000]}  # a payment taken off is no charge; a passed sum is carried
    assert [f["code"] for f in _run(home, [_file(letter)], Reader(), paid)[0]] == ["amount_has_no_source"]
    assert _run(home, [_file(_doc(*FILLER, "The charges less the payment are $600.00."))], Reader(), paid)[0] == []


def test_a_measurement_is_no_dollar_amount_and_a_bare_cell_figure_is(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    prose = _doc(*FILLER, "The scan showed a 2.50 cm tear and a level of 0.08 at 12.50% of range.")
    assert _run(home, [_file(prose)], Reader())[0] == []
    scaled = _doc(*FILLER, "Verdicts in like cases reached $1.2 million, $5 million and $750k; one was $1,234.5.")
    assert _run(home, [_file(scaled)], Reader())[0] == []
    cell = _table_doc(("Provider", "Billed"), ("Valley Imaging", "4,210.00"))
    assert [f["code"] for f in _run(home, [_file(cell)], Reader())[0]] == ["amount_has_no_source"]
    quoted = {"claims": [{"text": "Valley Imaging", "file": BILLS, "page": 3, "quote": "Paid $4,210.00"}]}
    assert [f["code"] for f in _run(home, [_file(cell)], Reader(), quoted)[0]] == ["amount_has_no_source"]


def test_a_file_the_chronology_bar_matched_is_not_held_whatever_its_rows_work_kind(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    f = _file(_doc(*FILLER, "Valley Imaging charged $9,999.00 for the scan."))
    assert [x["code"] for x in _run(home, [f], Reader())[0]] == ["amount_has_no_source"]
    assert _run(home, [f], Reader(), bases={f.src: b"bar"})[0] == []


def test_a_fact_only_a_claim_that_names_someone_covers_goes_back_and_one_a_stated_claim_covers_is_read(
    tmp_path: Path,
) -> None:
    """FALSIFIER: let a claim that names a provider and states nothing place a sentence, and the date beside the
    name is read on that claim's page, which may not print it at all (the 2026-12-21 cause, counted)."""
    home = _home(tmp_path, {"notes.pdf": ["Roster of providers: Dr. Okafor.", VISIT]})
    index = json.loads((home / "prepared" / "index.json").read_text())
    (home / "prepared" / "index.json").write_text(json.dumps({**index, "timezone": "America/Phoenix"}))
    data = _doc(*FILLER, "Dr. Okafor recommended surgery on March 4, 2025.")
    named = {"text": "Records of Dr. Okafor", "file": "notes.pdf", "page": 1, "quote": "Dr. Okafor"}
    reader = Reader()
    found, notes, _s = _run(home, [_file(data)], reader, {"claims": [named]})
    assert [(f["code"], f["paragraph"]) for f in found] == [("fact_cited_by_name_only", 14)]
    assert notes == [] and reader.calls == []
    stated = {
        "text": "Dr. Okafor, March 4, 2025",
        "file": "notes.pdf",
        "page": 2,
        "quote": "Clinic note, March 4, 2025",
    }
    reader = Reader(_differs_on("March", "date"))
    found, _n, _s = _run(home, [_file(data)], reader, {"claims": [named, stated]})
    assert [(f["code"], f["page"]) for f in found] == [("fact_differs_from_page", 2)]


def test_a_name_only_claim_is_enough_for_a_sentence_with_no_fact_or_its_own_words_or_a_chronology(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path, {"notes.pdf": ["Roster of providers: Dr. Okafor.", VISIT]})
    named = {"text": "Records of Dr. Okafor", "file": "notes.pdf", "page": 1, "quote": "Dr. Okafor"}
    plain = _doc(*FILLER, "Dr. Okafor treated the plaintiff.")
    assert _run(home, [_file(plain)], Reader(), {"claims": [named]})[0] == []
    dated = _doc(*FILLER, "Dr. Okafor recommended surgery on March 4, 2025.")
    words = {"text": "Dr. Okafor recommended surgery", "file": "notes.pdf", "page": 2, "quote": "Dr. Okafor"}
    assert _run(home, [_file(dated)], Reader(), {"claims": [words]})[0] == []
    assert _run_chron(home, [_file(dated)], Reader(), {"claims": [named]})[0] == []
    f = _file(dated)
    assert _run(home, [f], Reader(), {"claims": [named]}, bases={f.src: b"bar"})[0] == []
    uncovered = _doc(*FILLER, "The collision was on March 4, 2025.")  # no claim covers it: left unread, never sent back
    assert _run(home, [_file(uncovered)], Reader(), {"claims": [named]})[0] == []


def test_a_fact_no_record_page_prints_is_not_held_to_a_stated_claim(tmp_path: Path) -> None:
    """FALSIFIER: hold a figure from the request, a worked-out total, a law's figure, a date near writing or a
    revision's own date to a claim that states it, and no page prints it: the lead can never clear it."""
    home = _home(tmp_path, {"notes.pdf": ["Roster of providers: Dr. Okafor.", VISIT]})
    (home / "inputs" / "request").mkdir(parents=True)
    (home / "inputs" / "request" / "thread.txt").write_text(
        "Demand the $50,000.00 policy limit for the June 2, 2024 collision, claim 7731-A."
    )
    named = {"text": "Records of Dr. Okafor", "file": "notes.pdf", "page": 1, "quote": "Dr. Okafor"}
    bills = [{"amount": a, "file": "notes.pdf", "page": 2, "quote": "q"} for a in ("$100.00", "$200.00")]
    good = {"claims": [named], "bills": bills}
    index = json.loads((home / "prepared" / "index.json").read_text())
    (home / "prepared" / "index.json").write_text(json.dumps({**index, "timezone": "America/Phoenix"}))
    today = rs.firm_today("America/Phoenix")
    assert today is not None
    soon = (today + dt.timedelta(days=30)).strftime("%B %-d, %Y")
    for line in (
        "Dr. Okafor's patient seeks the $50,000.00 policy limit.",
        "Dr. Okafor saw her after the June 2, 2024 collision under claim 7731-A.",
        "Dr. Okafor's charges total $300.00.",
        f"Please have Dr. Okafor's records to us by {soon}.",
    ):
        assert _run(home, [_file(_doc(*FILLER, line))], Reader(), good)[0] == [], line
    live = _doc(*FILLER, "Dr. Okafor will testify on September 9, 2031 for one hour.")
    new = _doc(*FILLER, "Dr. Okafor will testify on September 9, 2031 for two hours.")
    assert _run(home, [_file(new, base=live)], Reader(), good)[0] == []
    assert [f["code"] for f in _run(home, [_file(new)], Reader(), good)[0]] == ["fact_cited_by_name_only"]
    coded = _doc(*FILLER, "Dr. Okafor billed the visit under code 99213.")  # a code and a number are facts too
    assert [f["code"] for f in _run(home, [_file(coded)], Reader(), good)[0]] == ["fact_cited_by_name_only"]


# -- picture pages (verify_pictures.py) ------------------------------------------------------------------------

SCAN = "Invented scanned statement. Paid $4,210.00."


class PictureReader(Reader):
    """The fake reader, given the page as its picture where the check sends one: every picture recorded."""

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.pictures: list[str | None] = []
        self.layers: list[str] = []

    def __call__(self, page: str, statements: list[str], before: list[str], *, model: str, home: Path,
                 client: Any = None, picture: str | None = None, layer: str = "") -> list[Verdict]:  # fmt: skip
        self.pictures.append(picture)
        self.layers.append(layer)
        return super().__call__(page, statements, before, model=model, home=home)


def _typed_scan(pymupdf: Any) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), SCAN)
    return doc.tobytes()


def _scan_home(tmp_path: Path, name: str = "Scan.pdf", data: bytes | None = None) -> Path:
    """A row whose only reading of a fetched scan's page 1 is the lead's own (row_tools ``save``)."""
    pymupdf = pytest.importorskip("pymupdf")  # the task runner's venv has it; runs in `runner half 1`

    from document_deliverables.support import verify_pictures as vp

    home = _home(tmp_path, {BILLS: ["Cover."]})
    body: bytes = data if data is not None else _typed_scan(pymupdf)
    (home / "case-files" / "files").mkdir(parents=True)
    (home / "case-files" / "files" / f"fid-s {name}").write_bytes(body)
    (home / "pages" / "fid-s").mkdir(parents=True)
    (home / "pages" / "fid-s" / "1.txt").write_text(f"=== {name} | page 1 | {vp.LEAD_MARK} ===\n{SCAN}\n")
    return home


SCAN_BILL = {"amount": "$4,210.00", "file": "fid-s", "page": 1, "quote": "Paid $4,210.00"}


def test_both_readers_differing_on_a_picture_page_refuse_and_say_it_was_read_from_the_picture(tmp_path: Path) -> None:
    from document_deliverables.support import verify_pictures as vp

    home = _scan_home(tmp_path)
    reader = PictureReader(_differs_on("billed", "amount"), careless=True)
    found, notes, skipped = _run(home, [_file(_doc(*FILLER, "Invented Clinic billed $4,210.00."))], reader,
                                 {"bills": [SCAN_BILL]})  # fmt: skip
    assert notes == [] and skipped == []
    (f,) = found
    assert (f["code"], f["reference"], f["page"], f["read_from"]) == ("fact_differs_from_page", "fid-s", 1, "picture")
    assert f["say"].endswith(vp.SAY)
    assert reader.pictures and all(reader.pictures)  # every call carried the picture
    assert all(vp.is_token(page) for _m, page, _s in reader.calls)
    assert SCAN not in json.dumps(reader.calls)  # the lead's reading never reaches a reader

    again = PictureReader(boom=True)  # the second check: every verdict from the cache, no call at all
    assert _run(home, [_file(_doc(*FILLER, "Invented Clinic billed $4,210.00."))], again,
                {"bills": [SCAN_BILL]})[0] == found  # fmt: skip
    assert again.calls == []


def test_the_same_letter_built_in_a_later_clock_second_is_the_same_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second checks above build their letter again and read every verdict from the cache, which the control
    is keyed into by the file's hash: a letter stamped with the clock was another file once the build crossed
    zipfile's 2 s grain (CI runs 51401860605, 51383563418, 51473728475: line 854 found nothing)."""
    import time

    first = _doc(*FILLER, "Invented Clinic billed $4,210.00.")
    monkeypatch.setattr(time, "localtime", lambda *_a: time.gmtime(time.time() + 3600))
    assert _doc(*FILLER, "Invented Clinic billed $4,210.00.") == first


def test_a_one_page_jpeg_exhibit_with_a_lead_reading_is_read_from_its_picture(tmp_path: Path) -> None:
    """The variation the fix was not built from: a photograph, not a scanned PDF."""
    pymupdf = pytest.importorskip("pymupdf")  # the task runner's venv has it; runs in `runner half 1`

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 120), False)
    pix.clear_with(200)
    home = _scan_home(tmp_path, "Receipt photo.jpg", pix.tobytes("jpeg"))
    reader = PictureReader(lambda m, s, p: ("states" if "$4,210.00" in s else "differs", "amount"), careless=True)
    found, notes, _s = _run(home, [_file(_doc(*FILLER, "Invented Clinic was paid $4,210.00."))], reader,
                            {"bills": [SCAN_BILL]})  # fmt: skip
    assert found == [] and notes == [] and reader.pictures and all(reader.pictures)


def test_a_picture_that_will_not_render_at_call_time_is_silent_and_never_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.support import verify_pictures as vp

    home = _scan_home(tmp_path)
    monkeypatch.setattr(vp, "render", lambda picture, docs: None)
    reader = PictureReader(_differs_on("billed", "amount"), careless=True)
    found, notes, skipped = _run(home, [_file(_doc(*FILLER, "Invented Clinic billed $4,210.00."))], reader,
                                 {"bills": [SCAN_BILL]})  # fmt: skip
    assert (found, skipped, reader.calls) == ([], [], [])
    assert notes == [{"code": "picture_not_shown", "count": 1}]  # shown at plan time, not drawable at call time
    assert not rv.Cache(home).verdicts


def test_a_picture_page_no_picture_can_be_made_of_is_read_as_before_with_one_note(tmp_path: Path) -> None:
    home = _scan_home(tmp_path)
    for p in (home / "case-files" / "files").iterdir():
        p.unlink()  # the source file is gone: the lead's reading is read, as before this check showed pictures
    reader = Reader(_differs_on("billed", "amount"), careless=True)
    found, notes, _s = _run(home, [_file(_doc(*FILLER, "Invented Clinic billed $4,210.00."))], reader,
                            {"bills": [SCAN_BILL]})  # fmt: skip
    assert [f.get("read_from") for f in found] == [None]
    assert notes == [{"code": "picture_not_shown", "count": 1}]


def test_a_document_with_no_picture_page_reads_exactly_as_before(tmp_path: Path) -> None:
    home = _home(tmp_path, {BILLS: ["Cover.", "Index.", BILL_PAGE]})
    files = [_file(_doc(*FILLER, "Valley Imaging billed $4,210.00 for the scan."))]
    saved = Saved(home, prepared(home))
    pl = rv.plan(home, {"id": "owed-7"}, files, saved, {"bills": [BILL]}, {})
    assert pl.shown == pl.pages and pl.pictures == {} and not pl.counts


def test_a_picture_page_with_more_than_twelve_statements_is_read_twelve_at_a_time() -> None:
    token = "<<picture>> verify-picture-v1 render-v1 abc 1 blank"
    place = vs.Place("fid-s", 1, "claimed")
    items = [rv.Item(vs.Statement("L.docx", "body", n, 1, f"Paid ${n},000.00.", "", True), [place])
             for n in range(1, 26)]  # fmt: skip
    got = rv.chunks(rv.Doc("L.docx", items), {"fid-s": [token]})
    assert [len(idx) for _p, idx in got] == [12, 12, 1]


def test_dry_counts_the_picture_pages_and_makes_no_call(tmp_path: Path, capsys) -> None:
    home = _scan_home(tmp_path)
    letter = tmp_path / "staged" / "Letter.docx"
    letter.parent.mkdir()
    letter.write_bytes(_doc("Invented Clinic billed $4,210.00."))
    result = {"form": "new_document", "files": [{"path": str(letter), "name": "Letter.docx"}], "bills": [SCAN_BILL]}
    (tmp_path / "result.json").write_text(json.dumps(result))
    assert verify_dry.main(["dry", str(home), "--result", str(tmp_path / "result.json")]) == 0
    out = capsys.readouterr().out
    assert "picture_pages 1 of 1 placed (lead_only 1 blank 0 thin_layer 0)" in out
    assert "no_source_file 0 unrendered 0 non_pdf 0" in out and "picture_calls a 1" in out
    assert "Invented" not in out and not (home / rv.VERIFIED).exists()


def test_a_picture_that_fails_to_render_mid_read_is_noted_and_refuses_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Four calls side by side (verify_pool.AT_ONCE): the second render fails, every other renders."""
    pymupdf = pytest.importorskip("pymupdf")  # the task runner's venv has it; runs in `runner half 1`

    from document_deliverables.support import verify_pictures as vp
    from document_deliverables.support import verify_pool

    assert verify_pool.AT_ONCE == 4
    home = _scan_home(tmp_path)
    doc = pymupdf.open()
    for _n in range(2):
        doc.new_page().insert_text((72, 72), SCAN)
    (home / "case-files" / "files" / "fid-s Scan.pdf").write_bytes(doc.tobytes())
    (home / "pages" / "fid-s" / "2.txt").write_text(f"=== Scan.pdf | page 2 | {vp.LEAD_MARK} ===\nPaid $5,320.00.\n")
    real, tries = vp.render, []

    def second_fails(picture: Any, docs: Any) -> str | None:
        tries.append(picture.page)
        return None if len(tries) == 2 else real(picture, docs)

    monkeypatch.setattr(vp, "render", second_fails)
    reader = PictureReader(_differs_on("billed", "amount"), careless=True)
    bills = [SCAN_BILL, {**SCAN_BILL, "amount": "$5,320.00", "page": 2, "quote": "Paid $5,320.00"}]
    letter = _doc(*FILLER, "Invented Clinic billed $4,210.00.", "Invented Imaging billed $5,320.00.")
    found, notes, skipped = _run(home, [_file(letter)], reader, {"bills": bills})
    assert notes == [{"code": "picture_not_shown", "count": 1}] and skipped == []
    unshown = tries[1]
    assert all(f["page"] != unshown for f in found)  # the page not shown refuses nothing
    assert [f["page"] for f in found] == [3 - unshown] and all(reader.pictures)


def test_a_header_only_layer_over_a_scan_is_read_from_its_picture_and_its_layer_and_refuses(tmp_path: Path) -> None:
    """The main case on real rows: prepare's text is the file's own header line, the body is a scan."""
    import hashlib

    pymupdf = pytest.importorskip("pymupdf")  # the task runner's venv has it; runs in `runner half 1`

    header = "Invented Records Desk fax 2025-03-04 page 1 of 1"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 40), header, fontsize=9)
    page.draw_rect(pymupdf.Rect(60, 120, 540, 700), color=(0, 0, 0), fill=(0.1, 0.1, 0.1))
    data = doc.tobytes()
    home = _home(tmp_path, {"scan.pdf": [header]})
    index = json.loads((home / "prepared" / "index.json").read_text())
    index["files"][0]["sha256"] = hashlib.sha256(data).hexdigest()
    (home / "prepared" / "index.json").write_text(json.dumps(index))
    (home / "case-files" / "files").mkdir(parents=True)
    (home / "case-files" / "files" / "id-0 scan.pdf").write_bytes(data)
    reader = PictureReader(_differs_on("billed", "amount"), careless=True)
    bill = {"amount": "$4,210.00", "file": "scan.pdf", "page": 1, "quote": "Paid $4,210.00"}
    found, notes, _s = _run(home, [_file(_doc(*FILLER, "Invented Clinic billed $4,210.00."))], reader,
                            {"bills": [bill]})  # fmt: skip
    assert [(f["code"], f["reference"], f.get("read_from")) for f in found] == [
        ("fact_differs_from_page", "scan.pdf", "picture")
    ]
    assert notes == [] and reader.pictures and all(reader.pictures)
    assert all(header in layer for layer in reader.layers)  # the file's own layer beside every picture
