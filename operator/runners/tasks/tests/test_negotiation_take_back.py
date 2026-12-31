"""SMD takes back an offer the Operator entered on the wrong matter (``tasks.negotiation.take_back``), over the real
connector functions and a made-up Smokeball; the watch's next slots run over ``negotiation_ws_kit``. Every name,
number and date is invented."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, both, carrier_email, event
from test_negotiation_give_way import Watch, cut_short
from smokeball_connector import layout_tools as lt, write_record as wr
from smokeball_connector.layout_sections import DETAILS_KEY, negotiation_view, row_key

from tasks import arrivals
from tasks.negotiation import plan_by_workspace, rows as R, seat_view, state as state_mod, take_back as T

BIND = seat_view.bind_layout  # the real one: the kit's seat puts its own in its place
HEAD = "Entered 3/4/31 from the offer letters and emails saved in this file."
DOC = {"name": "Letter 1", "ext": ".pdf"}
DEMAND = {
    "row": 0,
    **R.figures("ours", 9_000_000, "2031-01-02"),
    "note": R.note("ours", "demand", "Sample Mutual", 9_000_000, False, None, DOC, False),
}


def offer(row: int, cents: int, when: str, answers: dict[str, Any] | None = None) -> dict[str, Any]:
    note = R.note("theirs", "offer", "Sample Mutual", cents, False, answers, DOC, False)
    return {"row": row, **R.figures("theirs", cents, when), "note": note}


FIRST, WRONG = offer(1, 700_000, "2031-02-03", DEMAND), offer(2, 1_100_000, "2031-03-04")


class Smokeball:
    """One matter's tabs, a plaintiff each, kept as the vendor keeps them."""

    def __init__(self) -> None:
        self.tabs: dict[int, dict[str, Any]] = {}
        self.patches: list[tuple[str, list[str]]] = []
        self.sticks = True
        self.on_patch: Any = lambda: None

    def tab(self, pidx: int, rows: list[dict[str, Any]], details: str | None = None) -> None:
        self.tabs[pidx] = {row_key(r["row"], k): v for r in rows for k, v in r.items() if k != "row"}
        if details is not None:
            self.tabs[pidx][DETAILS_KEY] = details

    def get(self, path: str, **_params: Any) -> Any:
        if path.endswith("/layouts"):
            ids = [{"id": f"i{n}", "parentId": "Plaintiff", "parentIndex": n} for n in self.tabs]
            return {"value": [{**i, "description": f"Person {i['parentIndex']}"} for i in ids]}
        tab = self.tabs[int(path.rsplit("/i", 1)[1])]
        return {"values": [{"key": k, "value": v} for k, v in tab.items()]}

    def request(self, method: str, path: str, *, json: Any) -> Any:
        self.on_patch()
        self.patches.append((path, [v["key"] for v in json["values"]]))
        if self.sticks:
            self.tabs[int(path.rsplit("/i", 1)[1])].update({v["key"]: v["value"] for v in json["values"]})

    def view(self, pidx: int = 0) -> dict[str, Any]:
        return negotiation_view(self.tabs[pidx])


@pytest.fixture
def sb(tmp_path, monkeypatch) -> Smokeball:
    vendor = Smokeball()
    # ``bind_layout`` sets these two on the module: put back after the test.
    monkeypatch.setattr(lt, "_client", lt._client)
    monkeypatch.setattr(lt, "load_layout_config", lt.load_layout_config)
    monkeypatch.setattr(lt, "SLEEP", lambda _s: None)
    monkeypatch.setattr(plan_by_workspace, "open_seat", lambda _work_kind: SimpleNamespace(client=vendor))
    monkeypatch.setenv("SMD_DIRECT_WRITE_ACTOR", "pat")
    vendor.work_kind = SimpleNamespace(state_dir=str(tmp_path), broker=SimpleNamespace(settings=dict, recent=list))  # type: ignore[attr-defined]
    vendor.tab(0, [DEMAND, FIRST, WRONG], f"{HEAD} Latest: Sample Mutual offer of $11,000 (3/4/31).")
    return vendor


def go(sb: Any, *argv: str, confirm: str | None = None) -> int:
    how = ["--confirm", confirm] if confirm else ["--dry-run"]
    return T.run(sb.work_kind, T.parse([argv[0], "--matter", M1, "--by", "pat", *argv[1:], *how]))


def shown(sb: Any, capsys: Any, *argv: str) -> dict[str, Any]:
    assert go(sb, *argv) == 0 and sb.patches == []
    return json.loads(capsys.readouterr().out.split("\nNothing was written")[0])


def kept(sb: Any) -> list[dict[str, Any]]:
    return state_mod.load(state_mod.state_dir(sb.work_kind.state_dir) / state_mod.TAKEN_BACK, {}).get(M1, [])


def test_the_dry_run_prints_what_goes_and_its_confirm_clears_it_and_corrects_the_summary(sb, capsys):
    other = offer(0, 500_000, "2031-02-05")
    sb.tab(1, [other], HEAD)
    second = dict(sb.tabs[1])
    p = shown(sb, capsys, "row", "--plaintiff", "0", "--row", "3")
    assert p["clears"] == {k: v for k, v in WRONG.items() if k != "row"} and p["plaintiff"] == "Person 0"
    assert p["summary_after"] == f"{HEAD} Latest: Sample Mutual offer of $7,000 (2/3/31)."
    assert go(sb, "row", "--plaintiff", "0", "--row", "3", confirm=p["digest"]) == 0
    assert sb.view()["rows"] == [DEMAND, FIRST] and sb.view()["details"] == p["summary_after"]
    assert sb.tabs[1] == second and {path[-2:] for path, _ in sb.patches} == {"i0"}
    (was,) = kept(sb)
    assert was["clears"] == p["clears"] and was["status"] == "cleared" and was["by"] == "pat" and was["row"] == 3


def test_a_confirm_of_a_tab_that_changed_since_its_dry_run_writes_nothing(sb, capsys):
    p = shown(sb, capsys, "row", "--row", "3")
    sb.tabs[0][row_key(2, "offer_amount")] = "12000"
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 2 and sb.patches == [] and kept(sb) == []


@pytest.mark.parametrize(
    "change",
    [
        {"note": "Adjuster called"},
        {"note": None},
        {"demand_amount": "15000"},
        {"offer_amount": None, "offer_date": None},
    ],
)
def test_a_row_without_the_form_of_the_operators_entry_is_refused(sb, capsys, change):
    sb.tabs[0].update({row_key(2, k): v for k, v in change.items()})
    assert go(sb, "row", "--row", "3") == 2 and "does not have the form" in capsys.readouterr().err


EARLIER = " (amount not stated in the file)"


@pytest.mark.parametrize(
    "label, ours",
    [
        (f"Our demand{EARLIER}", {}),
        ("Our 998 offer", {"demand_amount": "50000"}),
        ("Our counter", {"demand_date": None, "demand_amount": "50000"}),
    ],
)
def test_a_pair_the_earlier_watch_put_on_one_row_is_taken_back_and_asked_about(sb, capsys, label, ours):
    """Until 2026-12-29 an offer entered in the same run as our figure went on its row, under our figure's note."""
    note = f"{label}, per 'Letter 1' letter"
    sb.tabs[0].update({row_key(2, k): v for k, v in {"demand_date": "2031-03-01", **ours, "note": note}.items()})
    assert go(sb, "row", "--row", "3") == 0
    out = capsys.readouterr().out
    assert T.BOTH in out and T.ASK in out


def test_an_earlier_watchs_words_after_the_label_are_its_own_and_a_single_side_is_not_asked_about(sb, capsys):
    sb.tabs[0][row_key(2, "note")] = (
        f"Sample Mutual offer{EARLIER} (date not stated in the file), per 'Letter 1' letter"
    )
    assert go(sb, "row", "--row", "3") == 0 and T.BOTH not in capsys.readouterr().out


def test_both_sides_under_the_other_sides_note_are_a_persons(sb, capsys):
    sb.tabs[0].update({row_key(2, "demand_amount"): "15000", row_key(2, "demand_date"): "2031-03-01"})
    assert go(sb, "row", "--row", "3") == 2 and "does not have the form" in capsys.readouterr().err


def test_an_empty_row_and_an_unsaid_plaintiff_are_refused(sb, capsys):
    assert go(sb, "row", "--row", "9") == 2 and "is empty" in capsys.readouterr().err
    sb.tab(1, [offer(0, 500_000, "2031-02-05")])
    assert go(sb, "row", "--row", "3") == 2
    err = capsys.readouterr().err
    assert "--plaintiff 0 (Person 0)" in err and sb.patches == []


def test_the_last_figure_gone_leaves_a_summary_that_states_none(sb, capsys):
    sb.tab(0, [offer(0, 1_100_000, "2031-03-04")], f"{HEAD} Latest: Sample Mutual offer of $11,000 (3/4/31).")
    p = shown(sb, capsys, "row", "--row", "1")
    assert go(sb, "row", "--row", "1", confirm=p["digest"]) == 0
    assert sb.view()["rows"] == [] and sb.view()["details"] == HEAD
    assert R.operator_kept(sb.view())  # the watch may still enter this matter's own offers


def test_the_firms_own_summary_is_never_touched(sb, capsys):
    sb.tabs[0][DETAILS_KEY] = "Client wants to try it."
    p = shown(sb, capsys, "row", "--row", "3")
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 0
    assert sb.view()["details"] == "Client wants to try it." and len(sb.patches) == 1
    assert go(sb, "summary") == 2


def test_a_middle_row_goes_with_no_row_moved_and_the_notes_that_answer_it_are_named(sb, capsys):
    """The variation: our own demand, which another row's note answers, the first of three."""
    p = shown(sb, capsys, "row", "--row", "1")
    assert p["rows_that_answer_it"] == [2]
    assert go(sb, "row", "--row", "1", confirm=p["digest"]) == 0
    assert sb.view()["rows"] == [FIRST, WRONG] and sb.view()["empty_rows"][0] == 0


def test_a_clear_that_does_not_read_back_leaves_the_summary_and_says_so(sb, capsys):
    p = shown(sb, capsys, "row", "--row", "3")
    sb.sticks = False
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 3
    err = capsys.readouterr().err
    assert "not confirmed as cleared" in err and "If the row now reads empty, run the summary command" in err
    assert len(sb.patches) == 1
    assert kept(sb)[0]["status"] == "readback_mismatch" and kept(sb)[0]["clears"] == p["clears"]


def test_a_pause_before_the_clear_writes_nothing_and_one_after_it_is_finished_by_the_summary_command(sb, capsys):
    p = shown(sb, capsys, "row", "--row", "3")

    def paused() -> None:
        raise wr.SeatPaused("held")

    sb.on_patch = paused
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 2 and sb.view()["rows"] == [DEMAND, FIRST, WRONG]
    sb.on_patch = lambda: paused() if sb.patches else None
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 3
    assert "the row is cleared; the seat is paused" in capsys.readouterr().err
    sb.on_patch, sb.patches = lambda: None, []
    q = shown(sb, capsys, "summary")
    assert go(sb, "summary", confirm=q["digest"]) == 0 and sb.view()["details"] == p["summary_after"]


def test_a_row_added_by_hand_is_followed_by_the_summary_command_which_writes_the_summary_alone(sb, capsys):
    by_hand = {"row": 3, "offer_amount": "13000", "offer_date": "2031-04-05"}
    sb.tabs[0].update({row_key(3, k): v for k, v in by_hand.items() if k != "row"})
    p = shown(sb, capsys, "summary")
    assert p["summary_after"] == f"{HEAD} Latest: offer of $13,000 (4/5/31)."
    assert go(sb, "summary", confirm=p["digest"]) == 0
    assert [keys for _path, keys in sb.patches] == [[DETAILS_KEY]]
    (was,) = kept(sb)
    assert was["summary_now"] == p["summary_now"] and was["status"] == "written" and "row" not in was
    assert go(sb, "summary") == 2 and "already says" in capsys.readouterr().err


@pytest.mark.parametrize(
    "note",
    [
        f"CLIENT REJECTED 4/2 - {WRONG['note']}",
        "Sample Mutual offer; answers our counter by phone, adjuster to call back; from 'Letter 1' letter",
    ],
)
def test_whose_words_they_are_is_asked_of_whoever_reads_the_dry_run(sb, capsys, note):
    """A person's words can keep the Operator's form: the dry run shows them in full and asks."""
    firm = f"{sb.tabs[0][DETAILS_KEY]} Client will not go below $50,000."
    sb.tabs[0].update({row_key(2, "note"): note, DETAILS_KEY: firm})
    assert go(sb, "row", "--row", "3") == 0
    lines = capsys.readouterr().out.splitlines()
    after = f"{HEAD} Latest: Sample Mutual offer of $7,000 (2/3/31)."
    assert lines[-4:] == [f"NOTE: {note}", f"SUMMARY NOW: {firm}", f"SUMMARY AFTER: {after}", T.ASK]
    assert go(sb, "summary") == 0
    assert capsys.readouterr().out.splitlines()[-1] == T.ASK and sb.patches == []


@pytest.mark.parametrize("verb", ["row", "summary"])
def test_words_added_to_the_summary_after_the_confirm_read_it_are_not_written_over(sb, capsys, monkeypatch, verb):
    if verb == "summary":
        sb.tabs[0][DETAILS_KEY] = HEAD
    args = ["row", "--row", "3"] if verb == "row" else ["summary"]
    p = shown(sb, capsys, *args)
    edited = f"{p['summary_now']} Client will not go below $50,000."
    real = T._keep  # called once the confirm has read the tab, just before the first write

    def edit(*a: Any) -> None:
        real(*a)
        sb.tabs[0][DETAILS_KEY] = edited

    monkeypatch.setattr(T, "_keep", edit)
    assert go(sb, *args, confirm=p["digest"]) == 3
    assert sb.view()["details"] == edited and "run the summary command" in capsys.readouterr().err
    assert kept(sb)[0]["summary_now"] == p["summary_now"]


def test_a_row_added_while_the_summary_is_written_is_not_left_out_of_it(sb, capsys, monkeypatch):
    p = shown(sb, capsys, "row", "--row", "3")
    real = T._keep
    late = {row_key(4, "offer_amount"): "14000", row_key(4, "offer_date"): "2031-05-06"}
    monkeypatch.setattr(T, "_keep", lambda *a: (real(*a), sb.tabs[0].update(late)))
    assert go(sb, "row", "--row", "3", confirm=p["digest"]) == 3
    assert "rows changed meanwhile" in capsys.readouterr().err and sb.view()["details"] == p["summary_now"]


@pytest.mark.parametrize("args", [["row", "--row", "3"], ["summary"]])
def test_nothing_is_taken_back_while_a_run_is_entering_and_could_put_it_back(sb, tmp_path, capsys, monkeypatch, args):
    """Over the real ledger: a run cut short while entering refuses it, and once it is finished it goes on."""
    seat = Watch(tmp_path / "seat", monkeypatch)
    monkeypatch.setattr(plan_by_workspace, "open_seat", lambda _work_kind: seat.sb)
    task, rec, dry, down = cut_short(seat, capsys, monkeypatch)
    entering = seat.work_kind.broker.recent
    monkeypatch.setattr(plan_by_workspace, "open_seat", lambda _work_kind: SimpleNamespace(client=sb))
    monkeypatch.setattr(T.seat_view, "bind_layout", BIND)
    sb.work_kind.broker.recent = entering
    sb.tabs[0][DETAILS_KEY] = HEAD
    assert go(sb, *args) == 2
    err = capsys.readouterr().err
    assert task in err and "workrunner: entering the offers" in err and sb.patches == []
    seat.ledger.record(task, "failed", {"reason": "ended by hand"})
    assert go(sb, *args) == 0


def test_what_was_taken_back_leaves_with_its_matter(sb, capsys):
    p = shown(sb, capsys, "row", "--row", "3")
    go(sb, "row", "--row", "3", confirm=p["digest"])
    state = state_mod.state_dir(sb.work_kind.state_dir)
    assert state_mod.purge_matter(state, M1)["taken_back"] == 1 and kept(sb) == []


def test_the_same_paper_does_not_enter_the_row_again(tmp_path, monkeypatch, capsys):
    """After a take-back the next slot has nothing new to read, and one with another paper that leaves the readers
    naming the old offer again, from the old paper alone, enters nothing."""
    words = "We are authorized to offer $15,000 to resolve all claims."
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter()
    arrivals.commit("negotiation", M1, [], data=seat.state)
    seat.sb.add_file("o1", "Offer o1", carrier_email(words, 5), "2026-10-05T18:00:00Z")
    again = both(event([("o1", 0)], words, "offer", 15000, "2026-10-05"))
    seat.run(again, capsys)
    assert len(seat.sb.tabs[M1][0]["rows"]) == 1
    seat.sb.tabs[M1][0]["rows"].clear()  # the take-back
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, capsys)
    assert plan["planned"] == []
    assert seat.enter(task, seat.record(task, plan, []), capsys)[0] == 0
    seat.sb.add_file("o2", "Offer o2", carrier_email("Please call me.", 9), "2026-10-09T18:00:00Z")
    before = len(seat.sb.writes)
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, capsys)
    assert [d["file_id"] for d in plan["earlier"]] == ["o1"]  # the readers do see the old paper again
    assert seat.enter(task, seat.record(task, plan, again), capsys)[0] == 0
    assert len(seat.sb.writes) == before and seat.sb.tabs[M1][0]["rows"] == {}
