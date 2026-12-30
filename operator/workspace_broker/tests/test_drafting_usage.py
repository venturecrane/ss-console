"""The drafting cost limit's rules, its tables and its report. Every id, amount, address and name here is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import drafting_usage as du
from workspace_broker import drafting_usage_store as store

AT = "2027-01-20T10:00:00.000Z"
IN, NEXT = "2027-01-20T09:00:00Z", "2027-02-15T00:00:01Z"
ONE, TWO, THREE = ("01JZZZZZZZZZZZZZZZZZZZZZZ" + c for c in "123")
SETTINGS = du.Settings(1000.0, 800.0, 250.0, frozenset({"medchron", "demand", "drafting"}))
BLOCK = {"per_cycle_usd": 1000, "tell_at_usd": 800, "ask_step_usd": 250, "work_kinds": ["medchron", "drafting"]}
YAML = """
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        settings:
          chronology_package_cycle_anchor_day: 15
drafting_cost_limit:
  per_cycle_usd: 1000
  tell_at_usd: 800
  ask_step_usd: 250
  work_kinds: [medchron, demand, drafting]
"""


@pytest.fixture
def seat(tmp_path: Path) -> Path:
    (tmp_path / "customer.yaml").write_text(YAML)
    return tmp_path


def owe(
    seat: Path, rid: str, *work_kinds: str, claimed: str = IN, thread: str = "", klass: str = "", **more: Any
) -> None:
    """The seat's own row of a request."""
    tasks = [{"id": str(n), "lane": kind, "matter_id": None, "envelope": {}} for n, kind in enumerate(work_kinds)]
    row = {"id": rid, "created_at": claimed, "kind": "job_request", "request_ref": f"<{rid}@firm.example>",
           "envelope_json": json.dumps({"tasks": tasks}), "claimed_at": claimed, "conversation_id": thread,
           "document_class": klass, "taker": "workspace", "reason": "request", **more}  # fmt: skip
    conn = store.connect(seat / "audit.db")
    with conn:
        conn.execute(
            f"INSERT INTO smd_owed ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",  # noqa: S608 - this test's own column names
            tuple(row.values()),
        )
    conn.close()


def close(seat: Path, rid: str, why: str = "ended") -> None:
    conn = store.connect(seat / "audit.db")
    with conn:
        conn.execute("UPDATE smd_owed SET closed_at = ?, closed_why = ? WHERE id = ?", (AT, why, rid))
    conn.close()


def run(name: str, step: str, usd: float, basis: str = "reported", minute: int = 0, **more: Any) -> dict[str, Any]:
    models = {"model-a": usd} if basis != "limit" else {"not recorded": usd}
    at = f"2027-01-20T09:{minute:02}:00Z"
    return {"run": name, "step": step, "usd": usd, "basis": basis, "models": models, "at": at, "resumes": "", **more}


def payload(rid: str, *runs: dict[str, Any], delivered: bool = True, **more: Any) -> dict[str, Any]:
    counts = {"files": 4, "duplicates": 1, "pages": 90, "scanned_pages": 7}
    return {"request": rid, "begun_at": IN, "ended": "filed", "delivered": delivered, "form": "new_document",
            "change": "", "kinds": [], "counts": counts, "runs": list(runs), **more}  # fmt: skip


def keep(
    seat: Path, *payloads: dict[str, Any], library: tuple[str, ...] = ("mediation_brief",)
) -> dict[str, list[str]]:
    return store.keep(seat / "audit.db", payloads, library_kinds=library, at=AT)


def window(seat: Path, day: str = "2027-01-20") -> du.Window:
    return du.cycle_of(f"{day}T00:00:00.000Z", seat / "customer.yaml")


def figures(seat: Path, day: str = "2027-01-20") -> du.Totals:
    return store.cycle_totals(seat / "audit.db", window(seat, day), SETTINGS)[0]


def at(total: float, in_force: float = 1000.0) -> du.Totals:
    return du.Totals(billed=total, in_force=in_force)


# ---- the setting -------------------------------------------------------------------------------------------


def test_no_block_is_no_limit_and_a_block_that_does_not_read_is_said(tmp_path: Path) -> None:
    assert du.settings_of({}) is None
    read = du.settings_of({du.BLOCK: BLOCK})
    assert read and read.per_cycle_usd == 1000.0 and read.work_kinds == {"medchron", "drafting"}
    bad: list[Any] = [None, [], {**BLOCK, "per_cycle_usd": "1000"}, {**BLOCK, "per_cycle_usd": True},
                      {**BLOCK, "ask_step_usd": 0}, {**BLOCK, "tell_at_usd": 1001}, {**BLOCK, "work_kinds": []},
                      {**BLOCK, "work_kinds": ["letters"]}, {**BLOCK, "copy_to": "a@firm.example"},
                      {**BLOCK, "per_cycle_usd": float("nan")}]  # fmt: skip
    for block in bad:
        with pytest.raises(du.LimitUnread):
            du.settings_of({du.BLOCK: block})
    with pytest.raises(du.LimitUnread):
        du.settings_from_customer_yaml(tmp_path / "none.yaml")


# ---- one payload over another ------------------------------------------------------------------------------


def test_a_payload_sent_again_counts_once(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    sent = payload(ONE, run("eight-1", "lead", 2.0), run("eight-2", "worker", 8.0))
    assert keep(seat, sent) == keep(seat, sent) == {"kept": [ONE], "unknown": [], "refused": []}
    t = figures(seat)
    assert t.billed == t.total == 10.0 and t.by_model["model-a"]["billed"] == 10.0 and not t.open


def test_a_killed_recipe_never_loses_what_was_read_of_it_before_its_files_went(seat: Path) -> None:
    owe(seat, ONE, "medchron")
    keep(seat, payload(ONE, run("recipe-1", "worker", 30.0, "metered")))
    late = run("recipe-1", "not recorded", 400.0, "limit")
    keep(seat, payload(ONE, late, counts=dict.fromkeys(du.COUNTS)))
    t = figures(seat)
    assert (t.billed, t.at_limit, t.unpriced) == (30.0, 0.0, [])
    assert t.counts["pages"] == 90 and not t.uncounted


def test_a_split_by_model_read_while_it_ran_is_kept_and_adds_up_to_the_final_cost(seat: Path) -> None:
    owe(seat, ONE, "medchron")
    keep(seat, payload(ONE, run("recipe-1", "worker", 40.0, "metered", models={"model-a": 30.0, "model-b": 10.0})))
    keep(seat, payload(ONE, run("recipe-1", "worker", 60.0, models={"not recorded": 60.0})))
    assert {m: r["billed"] for m, r in figures(seat).by_model.items()} == {"model-a": 45.0, "model-b": 15.0}


def test_a_run_known_only_at_its_limit_is_never_billed_and_is_said(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "lead", 2.0), run("eight-2", "worker", 50.0, "limit")))
    t = figures(seat)
    assert (t.billed, t.at_limit, t.unpriced) == (2.0, 50.0, [f"{ONE}/eight-2"])


def test_what_is_not_a_payload_is_refused_and_stops_no_other(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    good = payload(ONE, run("eight-1", "lead", 2.0))
    bad = [payload(TWO, run("eight-1", "lead", -1.0)), payload(TWO, run("eight-1", "lead", 1.0, "guess")),
           payload(TWO, run("../eight", "lead", 1.0)), payload(TWO, begun_at="soon"), payload("x"),
           payload(TWO, counts={"files": "4"})]  # fmt: skip
    assert keep(seat, *bad, payload(THREE), good) == {
        "kept": [ONE],
        "unknown": [THREE],
        "refused": [TWO, TWO, TWO, TWO, "x", TWO],
    }


# ---- billed and free ---------------------------------------------------------------------------------------


def test_the_making_and_its_first_check_are_billed_and_every_fix_is_free(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "lead", 1.0), run("eight-2", "worker", 10.0), run("prepare-1", "worker", 5.0),
                       run("eight-3", "checker", 3.0), run("eight-4", "fix", 4.0), run("recipe-1", "fix", 20.0),
                       run("eight-5", "confirm", 2.0)))  # fmt: skip
    t = figures(seat)
    assert t.billed == 19.0 and t.free == {du.FIX: 26.0}


def test_a_step_run_again_after_a_stop_is_billed_once_and_nothing_is_lost(seat: Path) -> None:
    owe(seat, ONE, "medchron")
    keep(
        seat,
        payload(
            ONE,
            run("eight-1", "worker", 6.0, minute=1),
            run("prepare-1", "worker", 5.0, minute=2),  # its pages are kept, and the next run reads them
            run("verify-1", "worker", 1.0, minute=3),
            run("eight-10", "worker", 9.0, minute=20),
            run("verify-2", "worker", 2.0, minute=30),
        ),
    )
    t = figures(seat)
    assert t.billed == 16.0 and t.free == {du.RUN_AGAIN: 7.0}


def test_a_recipe_gone_on_with_is_billed_whole_and_one_begun_afresh_replaces_it(seat: Path) -> None:
    owe(seat, ONE, "medchron")
    owe(seat, TWO, "medchron")
    first, second = run("recipe-1", "worker", 8.0, minute=1), run("recipe-2", "worker", 30.0, minute=9)
    keep(seat, payload(ONE, first, {**second, "resumes": "recipe-1"}), payload(TWO, first, second))
    t = figures(seat)
    assert t.billed == 68.0 and t.free == {du.RUN_AGAIN: 8.0}


def test_a_step_nobody_classified_is_free_and_said(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "polish", 4.0)))
    t = figures(seat)
    assert (t.billed, t.free, t.unknown_steps) == (0.0, {du.UNKNOWN_STEP: 4.0}, [f"{ONE}/eight-1"])


def test_a_step_not_recorded_has_its_own_line_until_it_is_known(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "not recorded", 4.0), run("eight-2", "not recorded", 5.0)))
    t = figures(seat)
    assert (t.billed, t.total, t.free, t.unplaced, t.unknown_steps) == (0.0, 0.0, {}, 9.0, [])
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0), run("eight-2", "worker", 5.0)))
    assert figures(seat).billed == 9.0


def test_work_underway_is_shown_apart_and_leaves_when_nothing_is_delivered(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0), delivered=False, ended=""))
    t = figures(seat)
    assert (t.billed, t.underway, t.total, t.open) == (0.0, 4.0, 4.0, [ONE])
    close(seat, ONE)
    t = figures(seat)
    assert (t.underway, t.total, t.free, t.open) == (0.0, 0.0, {du.NOTHING_DELIVERED: 4.0}, [])


def test_an_answer_with_no_document_is_free(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0), form="answer"))
    assert figures(seat).free == {du.NOTHING_DELIVERED: 4.0}


@pytest.mark.parametrize(
    ("change", "billed"), [("correction", 0.0), ("unclear", 0.0), ("", 0.0), ("made up", 0.0), ("new change", 4.0)]
)
def test_a_change_to_a_delivered_document_is_billed_only_as_a_new_change(
    seat: Path, change: str, billed: float
) -> None:
    owe(seat, ONE, "drafting", claimed="2027-01-16T09:00:00Z", thread="t1",
        closed_at="2027-01-17T09:00:00Z", closed_why="handover_delivered")  # fmt: skip
    owe(seat, TWO, "drafting", thread="t1")
    keep(seat, payload(TWO, run("eight-1", "lead", 4.0), change=change))
    assert figures(seat).billed == billed


def test_a_correction_said_where_nothing_was_delivered_before_is_billed(seat: Path) -> None:
    owe(seat, ONE, "drafting", thread="t1")
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0), change="correction"))
    assert figures(seat).billed == 4.0


def test_a_mixed_request_bills_only_its_drafting_programs(seat: Path) -> None:
    owe(seat, ONE, "medchron", "records")
    owe(seat, TWO, "records")
    runs = (run("eight-1", "worker", 9.0), run("recipe-1", "worker", 30.0, work_kind="medchron"))
    keep(seat, payload(ONE, *runs), payload(TWO, run("eight-1", "worker", 7.0)))
    t = figures(seat)
    assert t.billed == 30.0 and t.free == {du.INCLUDED: 9.0}


def test_a_waived_request_is_free_and_the_first_waiver_stands(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    with pytest.raises(ValueError, match="no such request"):
        store.waive(seat / "audit.db", ONE, who="A Person", why="late", at=AT)
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0)))
    with pytest.raises(ValueError, match="who decided"):
        store.waive(seat / "audit.db", ONE, who="A Person", why=" ", at=AT)
    store.waive(seat / "audit.db", ONE, who="A Person", why="late", at=AT)
    store.waive(seat / "audit.db", ONE, who="Another", why="again", at=AT)
    keep(seat, payload(ONE, run("eight-1", "lead", 5.0)))
    assert figures(seat).free == {du.WAIVED: 5.0}
    with sqlite3.connect(seat / "audit.db") as conn:
        assert conn.execute("SELECT waived_by FROM drafting_usage_requests").fetchall() == [("A Person",)]


# ---- the cycle ---------------------------------------------------------------------------------------------


def test_a_request_delivered_after_the_turn_is_the_begun_cycles(seat: Path) -> None:
    owe(seat, ONE, "drafting", claimed="2027-02-14T23:59:00Z")
    owe(seat, TWO, "drafting", claimed=NEXT)
    late = {**run("eight-2", "worker", 9.0), "at": "2027-02-15T03:00:00Z"}
    keep(seat, payload(ONE, run("eight-1", "lead", 1.0), late), payload(TWO, run("eight-1", "lead", 3.0)))
    assert (figures(seat).billed, figures(seat, "2027-02-15").billed) == (10.0, 3.0)
    conn = store.connect(seat / "audit.db")  # the seat moves its claim when a reply is read: the stamp stays
    with conn:
        conn.execute("UPDATE smd_owed SET claimed_at = ? WHERE id = ?", (NEXT, ONE))
    conn.close()
    keep(seat, payload(ONE, run("eight-1", "lead", 1.0), late))
    assert (figures(seat).billed, figures(seat, "2027-02-15").billed) == (10.0, 3.0)


def test_the_invoice_is_refused_while_a_request_is_open_even_one_not_yet_reported(seat: Path) -> None:
    owe(seat, ONE, "drafting")
    owe(seat, TWO, "medchron")
    owe(seat, THREE, "records")  # included work holds up no invoice
    keep(seat, payload(ONE, run("eight-1", "lead", 4.0)))
    with pytest.raises(du.InvoiceRefused) as refused:
        du.invoice_figure(figures(seat))
    assert refused.value.requests == [TWO]
    close(seat, TWO)
    assert du.invoice_figure(figures(seat)) == 4.0


def test_the_invoice_never_passes_the_amount_in_force() -> None:
    t = du.Totals(billed=1200.0, opening=100.0, in_force=1000.0)
    assert du.invoice_figure(t) == 1000.0
    t.in_force = du.amount_in_force(SETTINGS, [1250.0, 1100.0])
    assert t.in_force == 1250.0 and du.invoice_figure(t) == 1250.0


def test_an_approval_holds_in_its_own_cycle_only_and_once_an_email(seat: Path) -> None:
    db, now, later = seat / "audit.db", window(seat), window(seat, "2027-02-20")
    given = {"who": "ada@firm.example", "words": "Yes", "at": AT}
    assert store.record_approval(db, now, 1250.0, email_id="<a@firm.example>", **given)
    assert not store.record_approval(db, now, 9000.0, email_id="<a@firm.example>", **given)
    assert store.record_approval(db, now, 1100.0, email_id="<b@firm.example>", **given)
    assert (figures(seat).in_force, figures(seat, "2027-02-20").in_force) == (1250.0, 1000.0)
    assert store.claim_email(db, now, du.CAP_EMAIL, 1000.0, 2000.0, at=AT)
    assert not store.claim_email(db, now, du.CAP_EMAIL, 1000.0, 2000.0, at=AT)
    assert store.claim_email(db, now, du.CAP_EMAIL, 1250.0, 2000.0, at=AT)
    assert store.claim_email(db, later, du.CAP_EMAIL, 1000.0, 2000.0, at=AT)


# ---- the document's type -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("made", "listed", "kinds", "expected"),
    [
        (["Mediation-Brief"], "memo", ["drafting"], "mediation brief"),
        (["Letter to Ada Example"], "memo", ["drafting"], "memo"),
        (["Letter to Ada Example"], "", ["drafting"], "other document"),
        ([], "", ["medchron"], "medical chronology"),
        ([], "", ["demand"], "demand letter"),
        ([], "", ["demand", "medchron"], "other document"),
    ],
)
def test_the_documents_type(made: list[str], listed: str, kinds: list[str], expected: str) -> None:
    assert du.document_type(made, listed, kinds, ["mediation_brief"]) == expected


# ---- the hold, the emails, the yes -------------------------------------------------------------------------


def test_only_new_drafting_waits_and_only_at_the_amount_in_force() -> None:
    def waits(kinds: list[str], total: float = 1000.0, begun: bool = False, follows: bool = False) -> bool:
        return du.waits(kinds, begun=begun, follows_delivery=follows, t=at(total), settings=SETTINGS)

    assert waits(["drafting"]) and waits(["medchron", "demand"]) and waits(["drafting"], 1300.0)
    assert not waits(["drafting"], 999.99)
    assert not waits(["drafting"], begun=True) and not waits(["drafting"], follows=True)
    assert not waits(["drafting", "records"]) and not waits(["records"]) and not waits([])


@pytest.mark.parametrize("generated", [False, True])
def test_kinds_of_work_may_come_as_a_list_or_a_generator(generated: bool) -> None:
    def kinds(*names: str) -> Any:
        return (n for n in names) if generated else [*names]

    assert du.is_drafting(kinds("drafting", "medchron"), SETTINGS)
    assert not du.is_drafting(kinds("drafting", "records"), SETTINGS) and not du.is_drafting(kinds(), SETTINGS)
    assert du.waits(kinds("drafting"), begun=False, follows_delivery=False, t=at(1000.0), settings=SETTINGS)
    assert du.document_type([], "", kinds("medchron"), []) == "medical chronology"
    assert du.document_type([], "", kinds("medchron", "demand"), []) == "other document"


def test_which_email_is_due() -> None:
    cap, warning = du.CAP_EMAIL, du.WARNING_EMAIL
    assert du.email_due(at(799.99), SETTINGS, []) == ""
    assert du.email_due(at(800.0), SETTINGS, []) == warning
    assert du.email_due(at(900.0), SETTINGS, [(warning, 1000.0)]) == ""
    assert du.email_due(at(1100.0), SETTINGS, []) == cap  # a jump past both sends one
    assert du.email_due(at(1100.0), SETTINGS, [(cap, 1000.0)]) == ""
    raised = at(1100.0, in_force=1250.0)
    assert du.email_due(raised, SETTINGS, [(cap, 1000.0)]) == ""
    assert du.email_due(at(1250.0, in_force=1250.0), SETTINGS, [(cap, 1000.0)]) == cap


def test_only_the_firms_own_administrators_approve() -> None:
    admins = ["Ada@Firm.example", "ops@smd.services"]
    assert du.may_approve("Ada Example <ada@firm.example>", admins)
    assert not du.may_approve("ops@smd.services", admins)
    assert not du.may_approve("bo@firm.example", admins) and not du.may_approve("", ["", *admins])


ASKED = du.Asked("cap-thread", 1250.0)


@pytest.mark.parametrize(
    ("said", "amount", "words", "thread", "asked", "expected"),
    [
        ("yes", None, "Yes, that's fine", "cap-thread", ASKED, (du.APPROVED, 1250.0)),
        ("yes", None, "Yes, go ahead", "another", ASKED, (du.NOT_A_YES, 1000.0)),
        ("yes", None, "Yes", "", du.Asked("", 1250.0), (du.NOT_A_YES, 1000.0)),
        ("yes", None, "Yes", "warning-thread", None, (du.NOT_A_YES, 1000.0)),
        ("no", 5000, "Not 5,000", "cap-thread", ASKED, (du.NOT_A_YES, 1000.0)),
        ("unclear", None, "Hm", "cap-thread", ASKED, (du.NOT_A_YES, 1000.0)),
        ("yes", 5000, "Sure, bump it to 5k", "another", ASKED, (du.APPROVED, 5000.0)),
        ("yes", 4500, "go to $4,500.00 please", "another", None, (du.APPROVED, 4500.0)),
        ("yes", 4000, "cap it at four thousand", "another", ASKED, (du.APPROVED, 1250.0)),
        ("yes", 1100, "eleven hundred", "another", ASKED, (du.APPROVED, 1100.0)),
        ("yes", 4000, "four thousand", "another", None, (du.APPROVED, 1250.0)),
        ("yes", 40000, "4,000 is fine", "another", ASKED, (du.APPROVED, 1250.0)),
        ("yes", 900, "900 is plenty", "cap-thread", ASKED, (du.NOTHING_CHANGES, 1000.0)),
        ("yes", float("nan"), "yes", "cap-thread", ASKED, (du.NOT_A_YES, 1000.0)),
        ("yes", "5000", "5000", "cap-thread", ASKED, (du.NOT_A_YES, 1000.0)),
    ],
)
def test_what_a_yes_approves(
    said: str, amount: Any, words: str, thread: str, asked: du.Asked | None, expected: tuple[str, float]
) -> None:
    got = du.approval(said, amount, words, conversation_id=thread, asked=asked, t=at(1040.0), settings=SETTINGS)
    assert got == expected


def test_a_second_administrators_plain_yes_changes_nothing() -> None:
    t = at(1040.0, in_force=1250.0)
    got = du.approval("yes", None, "ok", conversation_id="cap-thread", asked=ASKED, t=t, settings=SETTINGS)
    assert got == (du.NOTHING_CHANGES, 1250.0)


# ---- the commands ------------------------------------------------------------------------------------------


def command(seat: Path, *args: str) -> int:
    return du.main([*args, "--db", str(seat / "audit.db"), "--customer-yaml", str(seat / "customer.yaml")])


def test_the_report_and_the_opening_amount(seat: Path, capsys: pytest.CaptureFixture[str]) -> None:
    owe(seat, ONE, "drafting", klass="memo")
    owe(seat, TWO, "medchron")
    keep(
        seat,
        payload(ONE, run("eight-1", "lead", 1.254), run("eight-2", "worker", 10.0, models={"model-b": 10.0})),
        payload(TWO, run("eight-1", "worker", 5.0), counts={**dict.fromkeys(du.COUNTS), "files": 2}),
    )
    opening = ("--opening", "100", "--who", "A Person", "--why", "before recording")
    assert command(seat, "--cycle", "2027-01-20", *opening, "--through", "2027-02-20") == 2
    assert command(seat, "--cycle", "2027-01-20", *opening[:2], "--through", "2027-01-31") == 2
    assert command(seat, "--cycle", "2027-01-20", *opening, "--through", "2027-01-31") == 0
    said = json.loads(capsys.readouterr().out)
    assert said["cycle"]["start"] == "2027-01-15" and said["cycle"]["ends_before"] == "2027-02-15"
    assert said["invoice"] == {"usd": 116.25} and said["billed_usd"] == 16.25 and said["opening_usd"] == 100.0
    assert said["opening"]["through"] == "2027-01-31" and said["opening"]["why"] == "before recording"
    assert said["by_document_type"]["memo"] == {"billed": 11.25, "underway": 0.0, "requests": 1}
    assert said["by_document_type"]["medical chronology"]["requests"] == 1
    assert said["by_model"] == {"model-a": {"billed": 6.25, "requests": 2}, "model-b": {"billed": 10.0, "requests": 1}}
    assert said["counts"] == {"files": 6, "duplicates": 1, "pages": 90, "scanned_pages": 7}
    assert said["requests_without_a_count"] == {"duplicates": 1, "pages": 1, "scanned_pages": 1}
    assert command(seat, "--waive", ONE, "--who", "A Person", "--why", "late") == 0
    capsys.readouterr()
    assert command(seat, "--cycle", "2027-02-14") == 0
    assert json.loads(capsys.readouterr().out)["free_usd"] == {"waived": 11.25}


@pytest.mark.parametrize(("usd", "invoice"), [("9", 11.0), ("0", 2.0)])
def test_no_invoice_while_a_run_has_no_step_until_an_opening_amount_is_entered(
    seat: Path, capsys: pytest.CaptureFixture[str], usd: str, invoice: float
) -> None:
    owe(seat, ONE, "drafting")
    keep(seat, payload(ONE, run("eight-1", "lead", 2.0), run("eight-2", "not recorded", 5.0)))
    assert command(seat, "--cycle", "2027-01-20") == 0
    refused = "1 run(s) have no recorded step and no opening amount is entered"
    said = json.loads(capsys.readouterr().out)["invoice"]
    assert said == {"usd": None, "refused": refused, "runs_with_no_recorded_step": [f"{ONE}/eight-2"]}
    owe(seat, TWO, "drafting")  # both reasons at once, each with its own list
    assert command(seat, "--cycle", "2027-01-20") == 0
    said = json.loads(capsys.readouterr().out)["invoice"]
    assert said["open_requests"] == [TWO] and said["runs_with_no_recorded_step"] == [f"{ONE}/eight-2"]
    close(seat, TWO)
    entered = ("--opening", usd, "--through", "2027-01-31", "--who", "A Person", "--why", "before recording")
    assert command(seat, "--cycle", "2027-01-20", *entered) == 0
    assert json.loads(capsys.readouterr().out)["invoice"] == {"usd": invoice}


def test_a_firm_with_no_limit_has_no_report(seat: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (seat / "customer.yaml").write_text("personas: []\n")
    assert command(seat, "--cycle", "2027-01-20") == 2
    assert "REFUSED" in capsys.readouterr().err
