"""The calendar's court dates merged into the list and the printable PDF
(``litigation/courtdates.py``, ``litigation/printout.py``). Synthetic data only."""

from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path

import pytest

from tasks.litigation import courtdates as cd, printout
from litigation_testkit import read_as

TODAY = dt.date(2026, 10, 29)


def ev(
    start: str, subject: str, reads: dict | None, *, all_day: bool = False, ltb: bool = False, deleted: bool = False
) -> dict:
    return {"startTime": start, "allDay": all_day, "subject": subject, "isDeleted": deleted, "ltb": ltb,
            "reading": reads}  # fmt: skip


NOT_ITSELF = {"itself": False}
#: Shaped on a real calendar: LawToolBox enters the set events timed and its
#: rule deadlines all-day; staff enter mediations and reminders by hand.
CAL = [
    ev("2027-02-09T08:30:00", "2/9 - Example. Trial Day 1 dept 47", read_as("trial"), ltb=True),
    ev("2027-01-04T09:30:00", "1/4 - Example. MSC dept 59", read_as("msc"), ltb=True),
    ev("2026-11-17T13:00:00", "MEDIATION EXAMPLE", read_as("mediation")),
    ev("2026-10-29T13:30:00", "MEDIATION EXAMPLE", read_as("mediation"), deleted=True),
    ev("2027-01-11T00:00:00", "MOTION/DISCOVERY CUT-OFF", read_as("discovery_cutoff"), all_day=True, ltb=True),
    ev("2026-12-11T00:00:00", "30 DAY RMDR - DISCOVERY CUT-OFF", read_as("discovery_cutoff", **NOT_ITSELF),
       all_day=True, ltb=True),
    ev("2026-12-21T00:00:00", "*Exchange expert info after demand", read_as("expert_exchange"), all_day=True, ltb=True),
    ev("2027-01-08T07:30:00", "1/8 - 1 MONTH REMINDER. TRIAL STARTS 2/9", read_as("trial", **NOT_ITSELF)),
    ev("2026-11-05T10:00:00", "OFF - 11/5 Example - hearing", read_as("hearing", off=True)),
    ev("2026-12-01T00:00:00", "File MSC statement", read_as("msc", **NOT_ITSELF), all_day=True, ltb=True),
    ev("2026-11-06T10:00:00", "Depo of Gamma Example", read_as("deposition", who="Gamma Example")),
    ev("2026-11-07T10:00:00", "Lunch", read_as(None)),
    ev("2025-04-11T08:30:00", "4/11 - Example. CMC", read_as("cmc")),
]  # fmt: skip


def test_each_kind_is_the_set_event_never_a_rule_deadline_reminder_or_deleted_entry():
    got = cd.upcoming(CAL, TODAY)
    assert {k: (v["date"], v["time"]) for k, v in got.items()} == {
        "trial": ("2027-02-09", "8:30 AM"),
        "msc": ("2027-01-04", "9:30 AM"),
        "mediation": ("2026-11-17", "1:00 PM"),
        "discovery_cutoff": ("2027-01-11", ""),
        "expert_exchange": ("2026-12-21", ""),
    }
    assert got["trial"]["source"] == cd.LTB and got["mediation"]["source"] == cd.STAFF


def test_a_timed_entry_outranks_an_all_day_one_of_its_kind():
    cal = [
        ev("2026-11-03T00:00:00", "CMC", read_as("cmc"), all_day=True),
        ev("2026-11-17T10:00:00", "CMC", read_as("cmc")),
        ev("2027-09-21T00:00:00", "TRIAL- Trial Date", read_as("trial"), all_day=True, ltb=True),
    ]
    got = cd.upcoming(cal, TODAY)
    assert (got["cmc"]["date"], got["cmc"]["time"]) == ("2026-11-17", "10:00 AM")
    assert cd.merge({}, cal, TODAY)["next"]["date"] == "2026-11-17"
    assert got["trial"]["date"] == "2027-09-21"  # an all-day entry stands when its kind has no timed one


def test_an_all_day_trial_shows_beside_a_timed_jury_selection_and_yields_to_a_timed_trial():
    trial = ev("2027-03-01T00:00:00", "Jury Trial", read_as("trial"), all_day=True)
    got = cd.upcoming([trial, ev("2027-03-03T09:00:00", "Voir dire, Dept 9", read_as("hearing"))], TODAY)
    assert (got["trial"]["date"], got["hearing"]["date"]) == ("2027-03-01", "2027-03-03")
    for day, later in (("2027-03-02", "Trial day 2"), ("2027-06-01", "Jury Trial 10 days")):
        got = cd.upcoming([trial, ev(f"{day}T09:00:00", later, read_as("trial"))], TODAY)
        assert got["trial"]["date"] == day
    # 2026-10-30, the entry the timed-first rule was made for: an all-day task about a later timed event.
    task = ev("2026-11-03T00:00:00", "Trial binders", read_as("trial", **NOT_ITSELF), all_day=True)
    assert (
        cd.upcoming([task, ev("2026-11-17T09:00:00", "Trial", read_as("trial"))], TODAY)["trial"]["date"]
        == "2026-11-17"
    )


def test_an_entry_that_moved_and_gives_no_day_yields_to_a_later_one_of_its_kind():
    was = ev("2027-03-01T09:00:00", "Trial continued", read_as("trial", moved=True))
    now = ev("2027-06-01T09:00:00", "Jury Trial", read_as("trial"))
    msc = ev("2027-07-01T09:00:00", "MSC", read_as("msc"))
    assert cd.upcoming([was, now], TODAY)["trial"]["date"] == "2027-06-01"
    assert cd.upcoming([was, msc], TODAY)["trial"]["date"] == "2027-03-01"  # no later trial: it still prints
    papers = {"date": "2027-03-01", "event": "Trial", "source": {"name": "x.pdf"}}
    assert cd.merge({"next_court_date": papers}, [was, now], TODAY)["flag"] == cd.DISAGREE


def test_a_motion_that_moved_and_gives_no_day_still_prints_beside_a_later_hearing():
    motion = ev("2027-03-01T09:00:00", "Motion to Compel - CONTINUED", read_as("hearing", moved=True))
    papers = {"date": "2027-03-01", "event": "Motion to Compel", "source": {"name": "x.pdf"}}
    cal = [motion, ev("2027-06-01T09:00:00", "Demurrer", read_as("hearing"))]
    got = cd.merge({"next_court_date": papers}, cal, TODAY)
    assert (got["next"]["date"], dict(got["rows"])["Hearing"]["date"], got["flag"]) == ("2027-03-01", "2027-03-01", "")


def test_an_entry_that_moved_prints_on_the_day_it_states_in_its_own_words_without_its_old_time():
    trial = ev("2027-03-01T09:00:00", "Trial continued to 4/5", read_as("trial", day="2027-04-05"))
    papers = {"date": "2027-04-05", "event": "Trial", "source": {"name": "x.pdf"}}
    got = cd.merge({"next_court_date": papers}, [trial], TODAY)
    row = dict(got["rows"])["Trial"]
    assert (row["date"], row["time"], row["what"], got["flag"]) == ("2027-04-05", "", "Trial continued to 4/5", "")
    # An entry on that day is the one printed, timed or not; one that moved into the past is gone.
    for all_day in (True, False):
        there = ev("2027-04-05T08:30:00", "Jury Trial", read_as("trial"), all_day=all_day)
        for cal in ([trial, there], [there, trial]):
            assert cd.upcoming(cal, TODAY)["trial"]["what"] == "Jury Trial"
    gone = ev("2027-03-01T09:00:00", "Trial moved up to 2/2", read_as("trial", day="2026-02-02"))
    assert cd.upcoming([gone], TODAY) == {}
    # A timed trial still outranks it, as it does any entry with no time.
    timed = ev("2027-06-01T09:00:00", "Jury Trial", read_as("trial"))
    assert cd.upcoming([trial, timed], TODAY)["trial"]["date"] == "2027-06-01"


def test_a_calendar_read_in_part_keeps_its_dates_and_says_so():
    unread = {k: v for k, v in ev("2026-12-01T09:00:00", "x", None).items() if k != "reading"}
    papers = {"date": "2026-12-01", "event": "Hearing", "source": {"name": "x.pdf"}}
    m = _matter("m1", "1001", "A v. B", "Lee", next_court_date=papers)
    [out] = cd.shown([m], {"m1": [*CAL, unread]}, TODAY)
    got = out["court_dates"]
    assert (got["read"], got["partly_read"], got["flag"]) == (False, True, "") and len(got["rows"]) == 5
    assert out["matter_flags"] == [cd.CAL_PARTLY]
    assert cd.shown([m], {"m1": [unread]}, TODAY)[0]["matter_flags"] == [cd.CAL_UNREAD]
    # An unread entry on another day hides no disagreement; one on the papers' own day may be that date.
    elsewhere = {**unread, "startTime": "2027-09-09T09:00:00"}
    [out] = cd.shown([m], {"m1": [*CAL, elsewhere]}, TODAY)
    assert out["court_dates"]["flag"] == cd.DISAGREE and len(out["matter_flags"]) == 2


@pytest.mark.parametrize("kind", cd.SAME_DAY)
def test_a_kind_a_case_holds_many_of_yields_only_to_a_timed_one_on_its_own_day(kind: str):
    early = ev("2027-02-01T00:00:00", "x", read_as(kind), all_day=True)
    later, same = (ev(f"2027-{d}T09:00:00", "x", read_as(kind)) for d in ("03-01", "02-01"))
    assert cd.upcoming([early, later], TODAY)[kind]["date"] == "2027-02-01"
    assert cd.upcoming([early, same], TODAY)[kind]["time"] == "9:00 AM"


def test_every_court_kind_is_a_next_court_date_and_the_rows_print_in_the_firms_order():
    days = {"hearing": "03-20", "mediation": "03-01", "cmc": "03-04", "msc": "03-03", "trial": "04-01",
            "pretrial": "03-02"}  # fmt: skip
    got = cd.merge({}, [ev(f"2027-{d}T09:00:00", k, read_as(k)) for k, d in days.items()], TODAY)
    assert got["next"]["date"] == "2027-03-02"  # the pretrial conference; a mediation is not the court's date
    assert [label for label, _r in got["rows"]] == [
        "Trial", "Pre-trial", "Settlement conference", "Case management conference", "Mediation", "Hearing",
    ]  # fmt: skip


def test_the_next_court_date_comes_from_the_calendar_when_the_papers_have_none():
    m = {"matter_id": "m1", "next_court_date": {"date": None, "event": None, "source": None}}
    got = cd.merge(m, CAL, TODAY)
    assert got["next"]["date"] == "2027-01-04" and got["next"]["source"]["name"] == cd.LTB
    assert got["flag"] == "" and got["read"] is True
    assert [label for label, _r in got["rows"]] == [
        "Trial", "Settlement conference", "Mediation", "Discovery cutoff", "Expert exchange",
    ]  # fmt: skip


def test_papers_and_calendar_on_the_same_day_agree_and_cite_both():
    src = {"file_id": "f1", "name": "Notice of MSC.pdf", "doc_date": "2026-08-01"}
    m = {"matter_id": "m1", "next_court_date": {"date": "2027-01-04", "event": "MSC", "source": src}}
    got = cd.merge(m, CAL, TODAY)
    assert got["flag"] == "" and got["next"]["date"] == "2027-01-04"
    assert cd.LTB in got["next"]["source"]["name"] and "Notice of MSC.pdf" in got["next"]["source"]["name"]


def test_a_papers_date_the_calendar_lacks_is_shown_and_flagged():
    src = {"file_id": "f1", "name": "Notice of hearing.pdf", "doc_date": "2026-09-01"}
    m = {"matter_id": "m1", "next_court_date": {"date": "2026-12-01", "event": "Hearing", "source": src}}
    got = cd.merge(m, CAL, TODAY)  # 2026-12-01 holds no court entry (a rule deadline on that day is not one)
    assert got["flag"] == cd.DISAGREE and got["next"]["date"] == "2026-12-01"
    assert got["papers"]["date"] == "2026-12-01" and got["calendar"]["date"] == "2027-01-04"


def test_a_past_papers_date_gives_way_to_the_calendar_without_a_flag():
    m = {"matter_id": "m1", "next_court_date": {"date": "2025-04-11", "event": "CMC", "source": {"name": "x.pdf"}}}
    got = cd.merge(m, CAL, TODAY)
    assert got["next"]["date"] == "2027-01-04" and got["flag"] == "" and got["papers"] is None


def test_shown_never_changes_the_final_values_and_an_unread_calendar_is_said():
    finals = [_matter("m1", "1001", "A v. B", "Lee"), _matter("m2", "1002", "C v. D", "Lee")]
    before = copy.deepcopy(finals)
    out = cd.shown(finals, {"m1": CAL}, TODAY)
    assert finals == before
    assert out[0]["next_court_date"]["date"] == "2027-01-04"
    assert out[1]["court_dates"]["read"] is False and out[1]["next_court_date"]["date"] is None
    assert cd.shown(finals, None, TODAY) is finals


def _matter(mid: str, num: str, case: str, who: str, **kw) -> dict:
    return {
        "matter_id": mid,
        "number": num,
        "case_name": case,
        "responsible": who,
        "court": "Superior Court",
        "case_number": "26CV0001",
        "case_status": {"value": "Active", "detail": "", "source": None},
        "complaint_filed": {"date": "2026-01-02", "source": {"name": "Complaint.pdf"}},
        "next_court_date": {"date": None, "event": None, "source": None},
        "defendants": [{"name": "Def One", "status": "Served", "served": {"date": "2026-02-01"}, "answered": {}}],
        "matter_flags": [],
        "notes": "",
        **kw,
    }


def test_the_pdf_is_ordered_by_attorney_then_case_and_prints_every_court_date(tmp_path: Path):
    finals = [
        _matter("m1", "1001", "Zed v. Co", "Avery"),
        _matter("m2", "1002", "Able v. Co", "Avery"),
        _matter("m3", "1003", "Mid v. Co", "Blake"),
    ]
    shown = cd.shown(finals, {"m1": CAL, "m2": [], "m3": CAL}, TODAY)
    out = tmp_path / "list court dates.pdf"
    stats = printout.build(shown, out, TODAY)
    assert stats["cases"] == 3 and stats["with_court_date"] == 2 and stats["pages"] >= 4
    assert [m["number"] for m in printout.order(shown)] == ["1002", "1001", "1003"]
    assert printout.check(out, shown) == [] and printout.scan(out) == []
    text = "\n".join(printout.text_of(out))
    for d in ("2027-02-09", "2027-01-04", "2026-11-17", "2027-01-11", "2026-12-21"):
        assert d in text
    assert text.index("1002 Able v. Co") < text.index("1001 Zed v. Co") < text.index("1003 Mid v. Co")


def test_the_pdf_check_can_fail(tmp_path: Path):
    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee")], {"m1": CAL}, TODAY)
    out = tmp_path / "x.pdf"
    printout.build(shown, out, TODAY)
    planted = copy.deepcopy(shown)
    planted[0]["court_dates"]["rows"].append(("Hearing", {"date": "2027-03-03", "time": "", "what": "x",
                                                          "source": cd.STAFF}))  # fmt: skip
    assert any("not printed" in p for p in printout.check(out, planted))
    missing = shown + cd.shown([_matter("m9", "1009", "Q v. R", "Lee")], {}, TODAY)
    assert any("no page" in p for p in printout.check(out, missing))


def test_the_pdf_scan_catches_internal_text(tmp_path: Path):
    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee", notes="checked on pass 2")], {"m1": CAL}, TODAY)
    out = tmp_path / "x.pdf"
    printout.build(shown, out, TODAY)
    assert any(w == "internal process wording" for _p, w, _m in printout.scan(out))


def test_a_token_wider_than_its_column_still_lays_out_and_reads_back_whole(tmp_path: Path):
    """2026-10-29: a 39-character file name in a discovery cell could never be
    placed, and the layout added pages forever."""
    long = "Plaintiffs_Responses_to_Form_Interrogatories_Set_One_v2.pdf"
    m = _matter(
        "m1", "1001", "A v. B", "Lee",
        discovery_served_on_client=[{"set": long, "served_by": long, "date": "2026-01-02",
                                     "source": {"name": long}, "responses_served": {"value": long}}],
    )  # fmt: skip
    shown = cd.shown([m], {"m1": CAL}, TODAY)
    out = tmp_path / "x.pdf"
    stats = printout.build(shown, out, TODAY)
    assert stats["pages"] < 10 and long in "".join("".join(printout.text_of(out)).split())
    assert printout.check(out, shown) == [] and printout.scan(out) == []


def test_a_case_that_cannot_be_laid_out_fails_the_stage_instead_of_hanging(tmp_path: Path, monkeypatch):
    from tasks.litigation.outcome import LitigationFailed

    monkeypatch.setattr(printout, "MAX_CASE_PAGES", 1)
    rows = [{"name": f"Defendant {i}", "status": "Served"} for i in range(60)]
    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee", defendants=rows)], {"m1": CAL}, TODAY)
    try:
        printout.build(shown, tmp_path / "x.pdf", TODAY)
    except LitigationFailed as exc:
        assert str(exc).startswith("stage_unfinished: book:")
    else:
        raise AssertionError("a case over the page cap must fail the stage")


def _words(n: int, w: int = 6) -> str:
    return " ".join("n" * w for _ in range(n))


def _d12_entry(j: int) -> dict:
    return {
        "item": _words(3, 5), "direction": "Served on client", "party": _words(2, 7),
        "served": {"date": None, "source": None}, "due": {"date": None, "source": None},
        "response": {"date": "2026-02-01", "value": _words(4),
                     "source": {"file_id": "f", "name": "f.pdf", "doc_date": "2026-02-01"}},
        "extension": {"date": None, "detail": _words(2, 5), "source": None},
        "notes": _words(26 + (j % 4) * 3),
    }  # fmt: skip


def test_a_case_the_layout_engine_cycles_on_prints_once_and_whole(tmp_path: Path):
    """A synthetic shape (found by search, no client text) on which MuPDF's
    layout repeats the same pages forever at the full frame; before the fix
    it failed the whole book at the page cap (2026-10-30, 1 case of 230)."""
    import pymupdf

    from tasks.litigation.discovery12 import sections as d12

    m = _matter("m1", "1001", "A v. B", "Lee", defendants=[{"name": _words(4), "status": "Served"}])
    shown = cd.shown([m], {"m1": CAL}, TODAY)
    shown[0]["discovery12"] = {
        "read": True,
        "sections": {k: [_d12_entry(j) for j in range(14)] for k, _l in d12.SECTIONS[:3]},
        "flags": [_words(5)],
    }
    out = tmp_path / "x.pdf"
    stats = printout.build(shown, out, TODAY)
    with pymupdf.open(out) as doc:
        body = [p.get_text().rsplit("page ", 1)[0] for p in doc]
    assert stats["pages"] == len(body) < 20
    assert all(t.strip() for t in body) and len(set(body)) == len(body)
    assert printout.check(out, shown) == [] and printout.scan(out) == []


def test_the_pdf_prints_portrait(tmp_path: Path):
    """2026-10-30: Chris prints the book portrait, not landscape."""
    import pymupdf

    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee")], {"m1": CAL}, TODAY)
    out = tmp_path / "x.pdf"
    printout.build(shown, out, TODAY)
    with pymupdf.open(out) as doc:
        assert doc.page_count >= 2 and all(p.rect.width < p.rect.height for p in doc)


def test_a_blank_or_repeated_page_reads_as_a_cycled_layout():
    assert printout.cycled(["a", "b", "", "c"]) and printout.cycled(["a", "b", "c", "b"])
    assert not printout.cycled(["a", "b", "c"])


def test_a_case_whose_layout_cycles_is_laid_out_again_in_a_shorter_frame(tmp_path: Path, monkeypatch):
    real, tried = printout._lay, []

    def first_cycles(html_: str, trim: float):
        tried.append(trim)
        return None if trim == 0.0 and "1001" in html_ else real(html_, trim)

    monkeypatch.setattr(printout, "_lay", first_cycles)
    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee")], {"m1": CAL}, TODAY)
    out = tmp_path / "x.pdf"
    stats = printout.build(shown, out, TODAY)
    assert printout.TRIMS[1] in tried and stats["pages"] == len(printout.text_of(out)) >= 2
    assert printout.check(out, shown) == [] and printout.scan(out) == []


def _bands_over_text(pdf: Path) -> list[str]:
    """Every filled shape thicker than a border rule (over 1 point both ways)
    that crosses a line of text, as 'page N at y=...'."""
    import pymupdf

    out = []
    with pymupdf.open(pdf) as doc:
        for i, page in enumerate(doc, 1):
            lines = [pymupdf.Rect(ln["bbox"]) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])]
            for d in page.get_drawings():
                r = d["rect"]
                if d.get("fill") is not None and min(r.width, r.height) > 1 and any(r.intersects(ln) for ln in lines):
                    out.append(f"page {i} at y={r.y0:.0f}")
    return out


def test_no_grey_band_crosses_a_row_on_any_page_of_a_long_case(tmp_path: Path):
    """2026-11-02, the delivered discovery book: MuPDF repainted each table
    header's grey on every later page the table ran onto, a 4-point band across
    a row on 974 of 1,274 pages. A case whose tables run over many pages must
    print with nothing filled across its text."""
    from tasks.litigation.discovery12 import sections as d12

    defs = [{"name": f"Defendant {i} {_words(3)}", "status": "Served"} for i in range(40)]
    shown = cd.shown([_matter("m1", "1001", "A v. B", "Lee", defendants=defs)], {"m1": CAL}, TODAY)
    shown[0]["discovery12"] = {
        "read": True,
        "sections": {k: [_d12_entry(j) for j in range(10)] for k, _l in d12.SECTIONS},
    }
    out = tmp_path / "x.pdf"
    stats = printout.build(shown, out, TODAY)
    assert stats["pages"] >= 8
    assert _bands_over_text(out) == []
    assert printout.check(out, shown) == [] and printout.scan(out) == []


def test_the_band_check_can_fail(tmp_path: Path):
    """The instrument sees a shaded strip across text and ignores a border rule."""
    import pymupdf

    out = tmp_path / "x.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 100), "Row text")
        page.draw_rect(pymupdf.Rect(40, 92, 300, 96), color=None, fill=(0.87, 0.87, 0.87))
        page.draw_rect(pymupdf.Rect(40, 98, 300, 98.5), color=None, fill=(0.6, 0.6, 0.6))
        doc.save(out)
    assert _bands_over_text(out) == ["page 1 at y=92"]


# ---- the run: the calendar reaches the files, never the stored state ---------------------------
def test_a_run_shows_the_calendar_date_in_every_file_and_stores_only_the_papers(tmp_path: Path, pricing_path: Path):
    from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_task, matter_docs
    from openpyxl import load_workbook

    from tasks.litigation import calread, manifest
    from tasks.litigation.run import PRINTOUT_ROLE, LitigationRun

    (tmp_path / "pricing.json").write_text(pricing_path.read_text())
    seat = LitSeat({M1: matter_docs()})
    seat.events[M1] = [
        {"startTime": "2027-03-01T08:30:00", "allDay": False, "subject": "3/1 - Trial dept 9", "isDeleted": False,
         "additionalData": {"LawToolBox": {"id": "x"}}},
    ]  # fmt: skip
    today = dt.date(2026, 10, 7)
    r = LitigationRun(
        make_task(tmp_path / "job"),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=ScriptedLit(),
        log=lambda m: None,
        today=lambda: today,
        readback_pause=0.0,
    )
    v = r.run()
    assert v.verdict == "delivered", v.reason
    kept = (tmp_path / "state" / calread.NAME).read_text()
    assert '"trial"' in kept and "dept 9" not in kept
    pdf = next(f for f in v.files if f["role"] == PRINTOUT_ROLE)
    assert pdf["name"] == printout.path_for(r._out()).name and pdf["sha256"]
    assert "2027-03-01" in "\n".join(printout.text_of(printout.path_for(r._out())))
    wb = load_workbook(r._out(), read_only=True)
    notes = [list(x) for x in wb["Case notes"].iter_rows(values_only=True)]
    wb.close()
    assert any("2027-03-01" in str(c) for row in notes[1:] for c in row)
    stored = manifest.load_prior(tmp_path / "state", M1)
    assert "2027-03-01" not in str(stored.get("next_court_date"))


def test_the_cover_says_when_the_case_values_were_read_never_only_todays_date(tmp_path: Path):
    # 2026-10-30: values read 10-23 printed under "as of 2026-10-30".
    old = _matter("m1", "1001", "A v. B", "Lee", provenance={"task_id": "j", "read_at": "2026-10-23"})
    out = tmp_path / "x.pdf"
    printout.build(cd.shown([old], {"m1": CAL}, TODAY), out, TODAY)
    text = " ".join(" ".join(printout.text_of(out)).split())
    assert "Litigation status as read 2026-10-23, court dates as of 2026-10-29" in text
    same = _matter("m1", "1001", "A v. B", "Lee", provenance={"task_id": "j", "read_at": "2026-10-29"})
    printout.build(cd.shown([same], {"m1": CAL}, TODAY), out, TODAY)
    assert "Litigation status, court dates, as of 2026-10-29" in " ".join(" ".join(printout.text_of(out)).split())


@pytest.mark.parametrize("reads,agrees", [
    (read_as("cmc"), True), (read_as("mediation"), True), (read_as("cmc", itself=False), False),
    (read_as("cmc", off=True), False), (read_as("discovery_cutoff"), False), (read_as(None), False),
])  # fmt: skip
def test_only_a_court_event_on_the_papers_day_is_agreement(reads: dict, agrees: bool):
    papers = {"date": "2026-12-30", "event": "CMC", "source": {"name": "x.pdf"}}
    got = cd.merge({"next_court_date": papers}, [ev("2026-12-30T10:30:00", "x", reads)], TODAY)
    assert got["flag"] == ("" if agrees else cd.DISAGREE)
