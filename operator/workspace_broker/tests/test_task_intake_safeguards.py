"""A gateway's task request passed to the workspace runs only the kind's SAFEGUARDS (task_intake ``handing``):
who may ask, the class switched on, the allowance. Its routing checks, the task already underway and the
duplicate, are the workspace agent's to judge (2026-12-15: a second memo on a matter with a memo open was
refused underway, its words went to the running task, and the new request reached no one). With the switch off
every check is today's. Real kinds of work, real ledgers; every value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import handed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.demand_verbs import DemandVerbs
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker
from workspace_broker.tests import test_demand_verbs as demand_t
from workspace_broker.tests import test_drafting_verbs as drafting_t


@pytest.fixture
def seat(tmp_path):
    """test_drafting_verbs' broker, with its audit database where the intake opens rows."""
    broker, db, yaml_path, queue = _drafting(tmp_path)
    broker.audit_db_path = db
    return broker, db, yaml_path, queue


def _drafting(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(drafting_t._yaml())
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = drafting_t.GATEWAY_PID, drafting_t.AGENT_UID, writer
    broker.drafting = DraftingVerbs(DraftingLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    return broker, db, yaml_path, queue


FIRST = "<CAfirst-memo@mail.firm.example>"
SECOND = "<CAsecond-memo@mail.firm.example>"


@pytest.fixture
def switch(monkeypatch):
    """The seat's ``request`` handed request switch: on(True) / on(False)."""
    state = {"on": False}
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({handed.REQUEST}) if state["on"] else frozenset())
    return lambda on: state.update(on=on)


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE reason = 'request' ORDER BY created_at")]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _memo(broker, ref: str, **over):
    return drafting_t.submit(broker, request_ref=ref, document_class="memo", request_text=f"Invented memo ask {ref}.",
                             **over)  # fmt: skip


def test_a_second_memo_on_a_matter_with_a_memo_open_is_handed_not_refused(seat, switch) -> None:
    """FALSIFIER: run the ledger's collisions while handing and the second memo is refused ``underway``: no row
    opens, and the overlay carries its words to the running memo instead."""
    broker, db, _yaml, queue = seat
    switch(False)
    first = _memo(broker, FIRST)
    assert first["accepted"] is True
    switch(True)
    got = _memo(broker, SECOND)
    assert got.get("handed_to_workspace") is True and not got.get("underway"), got
    (row,) = _rows(db)
    assert row["request_ref"] == SECOND and json.loads(row["envelope_json"])["work_kind"] == "drafting"
    assert len(drafting_t.queued(queue)) == 1  # only the first memo's task is queued


def test_with_the_switch_off_the_second_memo_is_refused_underway_as_today(seat, switch) -> None:
    broker, db, _yaml, queue = seat
    switch(False)
    assert _memo(broker, FIRST)["accepted"] is True
    got = _memo(broker, SECOND)
    assert got["accepted"] is False and got["code"] == "underway" and got["underway"] is True
    assert _rows(db) == [] and len(drafting_t.queued(queue)) == 1


def test_a_safeguard_still_refuses_while_handing(seat, switch) -> None:
    """The variation: who may ask is a safeguard, never skipped. A person not named as an administrator is the
    kind's own refusal, and nothing is handed."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = _memo(broker, SECOND, requested_by="stranger@firm.example")
    assert got["accepted"] is False and got["code"] == "not_admin"
    assert _rows(db) == [] and drafting_t.queued(queue) == []


def test_a_class_not_switched_on_still_refuses_while_handing(seat, switch) -> None:
    broker, db, yaml_path, _queue = seat
    yaml_path.write_text(drafting_t._yaml(classes="'memo'"))
    switch(True)
    got = drafting_t.submit(broker, request_ref=SECOND)  # a mediation brief, not switched on
    assert got["accepted"] is False and got["code"] == "class_not_enabled" and _rows(db) == []


@pytest.fixture
def dseat(tmp_path):
    """test_demand_verbs' broker, with the demand kind's real verbs and ledger."""
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(demand_t.YAML.format(allowance=25))
    queue = tmp_path / "demand-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = demand_t.GATEWAY_PID, demand_t.AGENT_UID, writer
    broker.demand = DemandVerbs(DemandLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    broker.audit_db_path = db
    return broker, db, yaml_path, queue


def test_a_second_demand_on_a_matter_with_a_demand_open_is_handed(dseat, switch) -> None:
    """The demand kind's own underway check (demand_ledger ``twin``) is routing too."""
    broker, db, _yaml, queue = dseat
    switch(False)
    assert demand_t.submit(broker, request_ref=FIRST)["accepted"] is True
    switch(True)
    got = demand_t.submit(broker, request_ref=SECOND)
    assert got.get("handed_to_workspace") is True, got
    assert [r["request_ref"] for r in _rows(db)] == [SECOND]
    switch(False)
    refused = demand_t.submit(broker, request_ref="<CAthird-demand@mail.firm.example>")
    assert refused["accepted"] is False and "underway" in refused["reason"]


# -- a request SMD was already told of: the handed request still opens (2026-12-21) ------------------------------
# The kind's own accept closes the owed item a refused earlier submit of the same email recorded
# (smd_owed.close_for_task). The handed path raised before that close, so the handed request saw "SMD has this email
# by hand", did not open, and the submit fell through to the kind of work: a seat task the workspace's old recipe ran.


def _owed(db: str, ref: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE request_ref = ? ORDER BY created_at", (ref,))
        ]
    finally:
        conn.close()


def test_a_corrected_resubmit_after_an_owed_refusal_is_handed_not_queued(seat, switch) -> None:
    """FALSIFIER: without the close the memo is accepted onto the seat's queue (the recipe's), no row opens."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    env = drafting_t._envelope(request_ref=FIRST, document_class="memo")
    assert smd_owed.owe_drafting(db, broker.ledger.append, env, "envelope_invalid")
    switch(True)
    got = _memo(broker, FIRST)
    assert got.get("handed_to_workspace") is True, got
    assert drafting_t.queued(queue) == []
    (row,) = _rows(db)
    assert row["request_ref"] == FIRST
    owed = [r for r in _owed(db, FIRST) if r["reason"] == ""]
    assert len(owed) == 1 and owed[0]["closed_at"] and "workspace" in owed[0]["closed_why"]


def test_an_owed_addition_on_the_same_email_is_answered_by_the_hand_over_too(seat, switch) -> None:
    """The variation the fix was not built from: the other kind the kind's accept answers, an addition."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    assert smd_owed.owe_addition(db, broker.ledger.append, task_id="01JAAAAAAAAAAAAAAAAAAAAAAA",
                                 request_ref=FIRST, document_class="memo", matter_number="900201", state="failed")  # fmt: skip
    switch(True)
    got = _memo(broker, FIRST)
    assert got.get("handed_to_workspace") is True and drafting_t.queued(queue) == [], got
    (addition,) = [r for r in _owed(db, FIRST) if r["kind"] == smd_owed.KIND_ADDITION]
    assert addition["closed_at"] and "workspace" in addition["closed_why"]


def test_an_owed_item_of_another_class_stays_smds_and_the_memo_is_handed_on(seat, switch) -> None:
    """A refusal on the same email for ANOTHER document is still SMD's: nothing closes it, and the memo goes to the
    workspace, told that SMD has the other document."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    other = drafting_t._envelope(request_ref=FIRST, document_class="mediation_brief")
    assert smd_owed.owe_drafting(db, broker.ledger.append, other, "envelope_invalid")
    switch(True)
    for _ in range(2):
        assert _memo(broker, FIRST).get("handed_to_workspace") is True and drafting_t.queued(queue) == []
    assert [r["closed_at"] for r in _owed(db, FIRST)] == [None, None]
    (row,) = _rows(db)
    assert f"SMD answers: {smd_owed.KIND_DRAFTING}" in row["envelope_json"]


def test_root_submit_still_queues_the_seat_task(seat, switch) -> None:
    """SMD's own submit (root) is never passed on: it queues the kind's task, owed item or not."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = drafting_t.call(broker, "drafting_task_submit", pid=1, uid=0,
                          envelope=drafting_t._envelope(request_ref=SECOND, document_class="memo"))  # fmt: skip
    assert got["accepted"] is True and len(drafting_t.queued(queue)) == 1 and _rows(db) == []


@pytest.mark.parametrize("kind", ["rule_stated", "rule_stated_unrecorded", "rule_not_recorded", "rule_install_failed"])
def test_a_request_beside_a_rule_is_handed_on_whatever_became_of_the_rule(seat, switch, kind) -> None:
    """2026-12-30: an email stated a rule and asked for work. The rule's save failed, and SMD's item for it was read as
    "SMD has this email": the work never reached the workspace. FALSIFIER: count any one of these as holding the email."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    switch(True)
    assert smd_owed.record(db, broker.ledger.append, kind, FIRST, "an invented rule, to record by hand")
    got = _memo(broker, FIRST)
    assert got.get("handed_to_workspace") is True, got
    (row,) = _rows(db)
    assert row["request_ref"] == FIRST and row["taker"] == "workspace" and not drafting_t.queued(queue)


def test_the_row_opens_beside_another_item_and_closes_only_the_memos_own(seat, switch) -> None:
    """E owes a refused memo AND a help item, with a memo running on the matter: the row takes the memo, whose item it
    closes, and says that SMD answers the question."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    switch(False)
    assert _memo(broker, SECOND)["accepted"] is True  # the memo running on the matter
    assert smd_owed.owe_drafting(db, broker.ledger.append, drafting_t._envelope(request_ref=FIRST, document_class="memo"),
                                 "envelope_invalid")  # fmt: skip
    assert smd_owed.record(db, broker.ledger.append, smd_owed.KIND_HELP, FIRST, "an invented help item")
    switch(True)
    _memo(broker, FIRST)
    (row,) = _rows(db)
    assert len(drafting_t.queued(queue)) == 1
    assert (
        f"SMD answers: {smd_owed.KIND_HELP}" in row["envelope_json"]
        and smd_owed.KIND_DRAFTING not in row["envelope_json"]
    )
    closed = {r["kind"]: bool(r["closed_at"]) for r in _owed(db, FIRST)}
    assert (closed[smd_owed.KIND_DRAFTING], closed[smd_owed.KIND_HELP]) == (True, False)


def test_a_doubled_space_matter_number_still_matches_its_owed_item(seat, switch) -> None:
    """The close reads the number as the owed item was written (stripped, never re-spaced)."""
    from workspace_broker import smd_owed

    broker, db, _yaml, queue = seat
    matter = {"id": drafting_t.MATTER, "number": "9002  01"}
    env = drafting_t._envelope(request_ref=FIRST, document_class="memo", matter=matter)
    assert smd_owed.owe_drafting(db, broker.ledger.append, env, "envelope_invalid")
    switch(True)
    got = _memo(broker, FIRST, matter=matter)
    assert got.get("handed_to_workspace") is True, got
    assert [r["closed_at"] is not None for r in _owed(db, FIRST) if r["kind"] == smd_owed.KIND_DRAFTING] == [True]


def test_a_chronology_with_no_class_or_number_never_closes_a_drafting_item(tmp_path, switch) -> None:
    """Another kind's ask: the drafting item stored '' / '' (a twice-malformed submit) is not its to answer."""
    from workspace_broker import smd_owed

    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    assert smd_owed.owe_drafting(db, writer.append, {"request_ref": FIRST}, "envelope_invalid")
    switch(True)
    for work_kind in ("medchron", "drafting"):
        smd_owed.record(db, None, handed.KIND_JOB_REQUEST, FIRST, "x", page=False, close_first=(work_kind, "", ""))
    assert [r["closed_at"] for r in _owed(db, FIRST) if r["kind"] == smd_owed.KIND_DRAFTING] == [None]
    # The check can fail: with a class and number named, the drafting kind's row does close it.
    assert smd_owed.owe_drafting(db, writer.append, drafting_t._envelope(request_ref=SECOND), "envelope_invalid")
    assert smd_owed.record(db, None, handed.KIND_JOB_REQUEST, SECOND, "x", page=False,
                           close_first=("drafting", "mediation_brief", "900201"))  # fmt: skip
    assert [r["closed_at"] is None for r in _owed(db, SECOND) if r["kind"] == smd_owed.KIND_DRAFTING] == [False]


# -- a drafting ask naming none of the listed documents (2026-12-23) ----------------------------------------------
# The document class was the gate to the handed request: an ask outside the listed documents was refused before it, and
# the firm told a limit. On a seat that hands requests over it now opens the row with no class; elsewhere it is
# refused as before (envelope_invalid: the model's to correct once, then owed).

THIRD = "<CAthird-ask@mail.firm.example>"


def _unlisted(broker, ref: str, klass: str = "", **over):
    """A drafting envelope whose class is ``klass``. The tool always sends the key ("" when the model left the
    class out, test_drafting_tools); an envelope without it is malformed, as before."""
    env = drafting_t._envelope(request_ref=ref, request_text=f"Invented ask {ref}: draft a motion in limine.", **over)
    env["document_class"] = klass
    return drafting_t.call(broker, "drafting_task_submit", envelope=env)


@pytest.mark.parametrize("klass", ["", "motion_in_limine", "Motion in limine", "other"])
def test_an_ask_naming_no_listed_document_is_handed_with_no_class(seat, switch, klass) -> None:
    """FALSIFIER: keep the class as the handed request's gate (validate_envelope's list) and no row opens. A class in
    other words ("Motion in limine", a stand-in "other") is carried as "", never as a library kind."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = _unlisted(broker, THIRD, klass)
    assert got.get("handed_to_workspace") is True and got["code"] == "handed_to_workspace", got
    assert got["smd_told"] is False and drafting_t.queued(queue) == []
    (row,) = _rows(db)
    assert row["request_ref"] == THIRD and row["document_class"] == ""
    env = json.loads(row["envelope_json"])
    assert env["work_kind"] == "drafting" and env["matter"]["number"] == "900201"


def test_an_ask_naming_no_listed_document_never_reaches_the_class_label(seat, switch, monkeypatch) -> None:
    """With only memos switched on, the per-class check never looks a class-less ask up (a KeyError before)."""
    from workspace_broker import drafting_unlisted

    class Labels(dict):
        def __getitem__(self, key):
            assert key != "", "CLASS_LABEL read for a class-less ask"
            return super().__getitem__(key)

    monkeypatch.setattr(drafting_unlisted, "CLASS_LABEL", Labels(drafting_unlisted.CLASS_LABEL))
    broker, db, yaml_path, queue = seat
    yaml_path.write_text(drafting_t._yaml(classes="'memo'"))
    switch(True)
    got = _unlisted(broker, THIRD, "")
    assert got.get("handed_to_workspace") is True, got
    assert [r["document_class"] for r in _rows(db)] == [""] and drafting_t.queued(queue) == []


def test_off_the_switch_an_ask_naming_no_listed_document_is_refused_as_before(seat, switch) -> None:
    """A seat that does not hand requests over: the broker answers as it did before, envelope_invalid, the model's
    to correct once and owed the second time, for an administrator and for anyone else alike (the envelope is
    read before who asked, as before). FALSIFIER: admit "" off the switch and a seat task is queued with no class."""
    broker, db, yaml_path, queue = seat
    switch(False)
    off = _unlisted(broker, "<CAoff-memo@mail.firm.example>", "Memo")  # another spelling: as before too
    assert off["code"] == "envelope_invalid", off
    for who in ("admin@firm.example", "stranger@firm.example"):
        ref = f"<CAoff-{who[:5]}@mail.firm.example>"
        first = _unlisted(broker, ref, "motion_in_limine", requested_by=who)
        assert first["code"] == "envelope_invalid" and first["correct_call"] is True, first
        again = _unlisted(broker, ref, "")
        assert again["code"] == "envelope_invalid" and again["smd_told"] is True, again
    assert _rows(db) == [] and drafting_t.queued(queue) == []
    # A listed class switched off leaves no mark off the switch (no class-less ask can follow it there).
    yaml_path.write_text(drafting_t._yaml(classes="'mediation_brief'"))
    assert drafting_t.submit(broker, request_ref=THIRD, document_class="memo")["code"] == "class_not_enabled"
    conn = sqlite3.connect(db)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert "drafting_class_refusals" not in tables


def test_a_listed_class_switched_off_is_still_refused_on_a_switched_seat_under_its_class(seat, switch) -> None:
    """The variation: a class that IS one of the listed documents, not switched on for the firm (here the Order to
    Show Cause response), is never turned into a class-less handed request: the per-class switch still governs it."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = drafting_t.submit(broker, request_ref=THIRD, document_class="osc_response")
    assert got["accepted"] is False and got["code"] == "class_not_enabled", got
    assert "Order to Show Cause" in got["reason"] and _rows(db) == [] and drafting_t.queued(queue) == []


def test_a_class_less_ask_from_someone_not_an_administrator_is_still_refused(seat, switch) -> None:
    """Who may ask is unchanged: a class-less ask from a person not named as an administrator is the kind's own
    refusal, and nothing is handed."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = _unlisted(broker, THIRD, "", requested_by="stranger@firm.example")
    assert got["accepted"] is False and got["code"] == "not_admin" and _rows(db) == []


def test_a_class_less_ask_whose_row_cannot_open_is_owed_never_a_seat_task(seat, switch, monkeypatch) -> None:
    from workspace_broker import handed

    broker, _db, _yaml, queue = seat
    switch(True)
    monkeypatch.setattr(handed, "reason_for", lambda _kind, _code: "")
    got = _unlisted(broker, THIRD, "")
    assert (got["accepted"], got["code"], got["smd_told"]) == (False, "with_smd", True), got
    assert drafting_t.queued(queue) == []


@pytest.mark.parametrize("spelled", ["Memo", "memo ", "MEMO", "a memo", "deposition_outline", "Deposition-Outline"])
def test_a_listed_class_in_another_spelling_is_judged_under_its_class(seat, switch, spelled) -> None:
    """Review 1 of #4846: a near-miss spelling of a listed class was handed class-less, stepping round the
    firm's per-class switch. It is that class: refused while switched off, queued under it while on. The spellings
    are derived from the class names and their labels (drafting_unlisted ``listed_class``), none typed in."""
    from workspace_broker.drafting_unlisted import listed_class

    named = listed_class(spelled)
    assert named in ("memo", "depo_outline")
    broker, db, yaml_path, queue = seat
    switch(True)
    yaml_path.write_text(drafting_t._yaml(classes="'mediation_brief'"))
    off = _unlisted(broker, THIRD, spelled)
    assert off["code"] == "class_not_enabled" and off["document_class"] == named and _rows(db) == [], off
    yaml_path.write_text(drafting_t._yaml(classes=f"'{named}'"))
    on = _unlisted(broker, "<CAfourth-ask@mail.firm.example>", spelled)
    assert on.get("handed_to_workspace") is True and [r["document_class"] for r in _rows(db)] == [named], on


def _envelope_of(db, ref: str) -> dict:
    (row,) = [r for r in _rows(db) if r["request_ref"] == ref]
    return json.loads(row["envelope_json"])


def test_an_email_asking_for_a_switched_off_document_and_another_hands_the_other_over(seat, switch) -> None:
    """Re-review of #4846: one email asks for a memo (switched off) and a motion in limine. The memo is refused once,
    under its class; the other document is handed, never refused for the memo, and its row names the memo as not
    to be drafted. FALSIFIER: judge the class-less ask under the email's refused class and it is refused twice."""
    broker, db, yaml_path, queue = seat
    yaml_path.write_text(drafting_t._yaml(classes="'mediation_brief'"))
    switch(True)
    first = drafting_t.submit(broker, request_ref=THIRD, document_class="memo")
    assert first["code"] == "class_not_enabled", first
    second = _unlisted(broker, THIRD, "motion_in_limine")
    assert second.get("handed_to_workspace") is True, second
    assert _envelope_of(db, THIRD)["not_switched_on"] == ["memo"]
    assert drafting_t.queued(queue) == []


def test_the_same_document_resent_without_its_class_is_handed_carrying_the_refused_kind(seat, switch) -> None:
    broker, db, yaml_path, queue = seat
    yaml_path.write_text(drafting_t._yaml(classes="'mediation_brief'"))
    switch(True)
    assert drafting_t.submit(broker, request_ref=THIRD, document_class="memo")["code"] == "class_not_enabled"
    again = _unlisted(broker, THIRD, "")
    assert again.get("handed_to_workspace") is True, again
    assert _envelope_of(db, THIRD)["not_switched_on"] == ["memo"]
    other = "<CAfifth-ask@mail.firm.example>"  # another email carries nothing
    assert _unlisted(broker, other, "motion_in_limine").get("handed_to_workspace") is True
    assert "not_switched_on" not in _envelope_of(db, other)


def test_a_switched_off_mark_is_pruned_past_its_window(seat, switch, monkeypatch) -> None:
    """A mark older than KEEP_DAYS is deleted at the next write; nothing else keeps the store."""
    from workspace_broker import drafting_unlisted as du

    broker, db, yaml_path, _queue = seat
    du.class_refused(db, "<CAold@mail.firm.example>", "memo")
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE drafting_class_refusals SET at='2000-01-01T00:00:00.000Z'")
    conn.close()
    assert du.refused_classes(db, "<CAold@mail.firm.example>") == ["memo"]
    du.class_refused(db, "<CAnew@mail.firm.example>", "depo_outline")
    assert du.refused_classes(db, "<CAold@mail.firm.example>") == []
    assert du.refused_classes(db, "<CAnew@mail.firm.example>") == ["depo_outline"]
