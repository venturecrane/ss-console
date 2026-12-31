"""What a person says once is kept as theirs at a client that is not a law firm, and a law firm's records mean what
they meant before a record named its person.

The seat here is a property manager's: a staff list, the people's names, its own readers, and no roster of signing
attorneys. End to end on the real parts, as ``test_knowledge_kept_examples``. Every person and sentence is invented.
"""

from __future__ import annotations

import logging
import sqlite3

import pytest
import test_rule_record_by_smd as smd
from operator_connector_sdk.library import roster as attorney_roster
from test_knowledge_kept_examples import Kept
from test_rule_retire_by_smd import _install, seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ADMIN, ATTORNEY, FIRM, PARALEGAL, SECOND, roster  # noqa: F401 - the autouse roster too

from workspace_broker import (
    handover_return,
    handover_settle,
    person_purge,
    preference_purge,
    rule_reach,
    rule_reach_said,
    rule_said,
    smd_owed,
)

store = rule_said.wording_rules_store
DANA, LEE = PARALEGAL, SECOND  # staff of the manager's office: addresses on its list, nobody's attorney
LETTERHEAD = "Use our letterhead block on the letters I sign."
NOTICE, NOTICE_SAID = "Give the unit number in the first line of a notice.", "Notices give the unit number first."
MADE = "F-701"
OFFICE = (
    FIRM
    + f"document_readers: [tenants, owners, vendor]\nusers:\n  - email: {DANA}\n    full_name: Dana Vale\n"
    + f"  - email: {LEE}\n    full_name: Lee Marsh\n"
)
SPEC = {"output_class": "work_product", "property": "voice"}


@pytest.fixture
def desk(seat) -> Kept:
    return Kept(seat)


@pytest.fixture
def office(seat, tmp_path, monkeypatch) -> Kept:
    """The property manager's seat, with a notice delivered that was made for Lee."""
    monkeypatch.setenv(attorney_roster.DIR_ENV, str(tmp_path / "no-roster-here"))
    desk = Kept(seat)
    desk.broker.customer_path.write_text(OFFICE)
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(desk.broker.customer_path))
    owed = desk.hand("<CAnotice@mail.firm.example>", "notice", talk="TALK-NOTICE")
    file = {"file_id": MADE, "name": "Notice.docx", "bytes": 900, "sha256": "b" * 64, "person": LEE}
    handover_return.deliver(desk.db, None, owed, "new_document", [file], [], message="Hi Lee,\n\nIt is filed.")
    return desk


def _stated(desk: Kept, by: str, rule: str, **over) -> dict:
    """``by`` states ``rule`` in an email, it is read as theirs and installed; the kept record."""
    kept = desk.keep(desk.mail(by, rule), rule, rule, how="stated", **{"kinds": ["letter"], **over})
    return desk.store()[kept]


def _reached(desk: Kept, kind: str, **about) -> list[str]:
    return [r["text"] for r in store.applicable([*desk.store().values()], kind, **about)]


# -- whose ---------------------------------------------------------------------------------------------------------------


def test_with_no_roster_the_senders_own_letters_are_theirs_and_reach_nobody_elses(office) -> None:
    kept = _stated(office, DANA, LETTERHEAD)
    assert (kept["person"], kept["attorney"], kept["instructed_by"]) == (DANA, DANA, DANA)
    assert _reached(office, "letter", person=DANA) == [LETTERHEAD]
    assert _reached(office, "letter", person=LEE) == _reached(office, "letter") == []
    assert office.smds() == []


@pytest.mark.parametrize("said", [LEE, "lee  marsh"])
def test_an_administrator_states_a_rule_for_a_colleague_by_address_or_name_and_nobody_else_may(office, said) -> None:
    assert _stated(office, ADMIN, "Close with the office hours.", whose=said)["person"] == LEE
    again = "Close with the after-hours line."
    assert office.hold(office.mail(DANA, again), again, again, whose=said, how="stated").get("to_smd") is True


@pytest.mark.parametrize("said", ["sam@elsewhere.example", "Sam Nobody"])
def test_a_name_that_is_nobodys_on_the_staff_list_owns_nothing(office, said) -> None:
    out = office.hold(office.mail(ADMIN, LETTERHEAD), LETTERHEAD, LETTERHEAD, whose=said, how="stated")
    assert out.get("to_smd") is True and office.store() == {}


@pytest.mark.parametrize("by", [LEE, DANA])
def test_a_correction_of_a_notice_teaches_the_person_it_was_made_for(office, by) -> None:
    kept = office.corrects(NOTICE, NOTICE_SAID, by=by, file=MADE, kinds=["notice"])
    record = office.store()[kept]
    assert (record["person"], record["how"], record["instructed_by"]) == (LEE, "learned", by)
    assert _reached(office, "notice", person=[LEE]) == [NOTICE] and _reached(office, "notice", person=DANA) == []


def test_two_changes_nobody_spoke_of_are_learned_for_the_staff_member_too(office) -> None:
    first = office.keep("", NOTICE, evidence=[{"kind": "edit", "file": MADE}], kinds=["notice"])
    assert office.store() == {}
    said = office.mail(LEE, NOTICE_SAID)
    office.keep(said, NOTICE, NOTICE_SAID, answer=f"same_as {first}", evidence=[{"kind": "said", "file": MADE}],
                kinds=["notice"])  # fmt: skip
    assert office.store()[first]["person"] == LEE


def test_the_persons_own_word_takes_the_place_of_a_lesson_about_their_work(office) -> None:
    lesson = office.corrects(NOTICE, NOTICE_SAID, by=DANA, file=MADE, kinds=["notice"])
    now = "Give the street address in the first line of a notice."
    office.keep(office.mail(LEE, now), now, now, answer=f"replaces {lesson}", how="stated", kinds=["notice"])
    assert _reached(office, "notice", person=LEE) == [now]


@pytest.mark.parametrize("by", [LEE, DANA, ADMIN])
def test_what_was_learned_about_a_persons_own_work_is_theirs_to_end_with_no_roster(office, by) -> None:
    """FALSIFIER: whose it is was asked of the roster alone, so at a client with none it was "someone else's"."""
    lesson = office.corrects(NOTICE, NOTICE_SAID, by=ADMIN, file=MADE, kinds=["notice"])
    [seen] = smd._agent(office.broker, action="rule_undo_list", sender=by)["rules"]
    assert seen["whose"] == ("someone_else" if by == DANA else "yours")
    assert seen["covers"]["whose"] == ("sender" if by == LEE else LEE)
    asked = {"action": "rule_stated_undo", "rule_id": lesson, "quote": "Stop doing that."}
    out = smd._agent(office.broker, **asked, sender=by, message_id=office.mail(by, "Stop doing that."))
    assert out["accepted"] is True and (out.get("wait") is True) is (by != DANA)
    office.install()
    assert [*office.store()] == ([lesson] if by == DANA else [])


@pytest.mark.parametrize(("by", "gone"), [(DANA, True), (ADMIN, True), (LEE, False)])
def test_a_rule_still_held_when_it_is_taken_back_is_never_installed(office, by, gone) -> None:
    """Stated, not read yet, then withdrawn. FALSIFIER: a held rule was on no list, so it could not be withdrawn, and
    the sweeper read and installed it afterwards."""
    held = office.hold(office.mail(DANA, LETTERHEAD), LETTERHEAD, LETTERHEAD, how="stated", kinds=["letter"])["held"]
    office.waiting()  # offered to the sweeper, whose answer comes only after the withdrawal
    listed = smd._agent(office.broker, action="rule_undo_list", sender=by)["rules"]
    assert [(r["id"], r["own"]) for r in listed] == ([(held, False)] if gone else []), "nothing yet to be the same as"
    asked = {"action": "rule_stated_undo", "rule_id": held, "quote": "Never mind that."}
    out = smd._agent(office.broker, **asked, sender=by, message_id=office.mail(by, "Never mind that."))
    assert bool(out.get("say")) is gone and "wait" not in out
    if gone:
        late = {**office.told[held], "action": "rule_record_stated", "held": held, "read": "right"}
        assert smd._agent(office.broker, **late)["accepted"] is False
        office.install()
        assert office.store() == {} and office.waiting() == {} and smd._runs(office.broker) == []


def test_a_persons_removal_takes_what_the_brokers_database_keeps_of_them_and_nobody_elses(office, tmp_path) -> None:
    """FALSIFIER: the purge and its probe never opened the broker's database, so both said clean over an email's words
    held for a reading, whose a delivered notice was, and what SMD was told."""
    for by, words in ((LEE, "Sign my notices with the after-hours line."), (DANA, LETTERHEAD)):
        assert office.hold(office.mail(by, words), words, words, how="stated", kinds=["letter"]).get("held")
        told = f"a rule they stated, not kept; read that email and see that it holds, send them nothing; from {by}"
        assert smd_owed.record(office.db, lambda _row: "a-1", smd_owed.KIND_RULE, f"<CA{by}>", told)
    file = {"file_id": "F-702", "name": "Letter.docx", "bytes": 900, "sha256": "c" * 64, "person": DANA}
    owed = office.hand("<CAletter@mail.firm.example>", "letter", talk="TALK-LETTER")
    handover_return.deliver(office.db, None, owed, "new_document", [file], [], message="Hi Dana,\n\nIt is filed.")
    (tmp_path / "volume" / "audit").mkdir(parents=True)
    copy = tmp_path / "volume" / "audit" / "audit.db"
    with sqlite3.connect(office.db) as src, sqlite3.connect(copy) as dst:
        src.backup(dst)
    targets = person_purge.PurgeTargets(data_root=tmp_path / "volume")

    def held(by: str) -> list[tuple[str, int]]:
        return [(f.layer.rpartition("(")[2], f.count) for f in person_purge.probe(by, targets)]

    theirs = [("pending_rules)", 1), ("handover_deliveries)", 1), ("smd_owed)", 1)]
    assert held(LEE) == held(DANA) == theirs
    assert person_purge.purge(LEE.upper(), targets).clean and held(LEE) == [] and held(DANA) == theirs
    with sqlite3.connect(copy) as conn:
        files = [r[0] for r in conn.execute("SELECT files_json FROM handover_deliveries")]
        details = [r[0] for r in conn.execute("SELECT detail FROM smd_owed WHERE detail LIKE '%not kept%'")]
        kept = conn.execute("SELECT text FROM pending_rules").fetchall()
    assert any(MADE in f for f in files), "the delivery itself stays on the record"
    assert sorted(d.rpartition("from ")[2] for d in details) == ["(removed)", DANA] and kept == [(LETTERHEAD,)]


def test_a_roster_that_is_there_and_cannot_be_read_makes_nobody_an_owner(desk, tmp_path, monkeypatch) -> None:
    (tmp_path / "attorneys" / attorney_roster.FILE_NAME).write_text("{")
    assert rule_reach_said.own(DANA) == ""


def test_where_attorneys_sign_staff_still_own_no_documents(desk) -> None:
    out = desk.hold(desk.mail(PARALEGAL, LETTERHEAD), LETTERHEAD, LETTERHEAD, how="stated", kinds=["letter"])
    assert out.get("to_smd") is True


# -- one owner, whichever names a record carries ----------------------------------------------------------------------------

OLD, NEW = {"attorney": "Avery Quill", "matter": "900301"}, {"person": ATTORNEY, "subject": "900301"}


def test_a_record_with_only_the_old_names_and_one_with_only_the_new_are_the_same_owners(desk) -> None:
    owner, canon = rule_reach_said.owner, rule_reach.canon_subject
    assert owner(OLD) == owner(NEW) == owner(OLD | NEW) == ATTORNEY != owner({"attorney": "Blake Orr"})
    assert canon(OLD) == canon(NEW) == canon(OLD | NEW)
    words = {"doc_kinds": ["memo"], "wording": ["x"]}
    about = {"attorney": "Avery Quill", "person": [ATTORNEY], "matter": "900301"}
    for names in (OLD, NEW, OLD | NEW):
        assert store.applicable([names | words], "memo", **about) == [names | words]
        assert store.applicable([names | words], "memo", **{**about, "matter": "900302"}) == []
        assert store.applicable([names | words], "memo", "Blake Orr", person=SECOND, matter="900301") == []


def test_a_new_record_always_carries_the_old_names_for_a_reader_a_release_behind(desk) -> None:
    got = rule_reach.firm_subject({**SPEC, **NEW, "doc_kinds": ["memo"]})
    assert (got["attorney"], got["matter"]) == (ATTORNEY, "900301")


def test_words_kept_before_people_had_addresses_are_the_same_rule_said_again(desk) -> None:
    """Installed under the old name alone; the attorney says it again, and nothing is kept twice."""
    rule = "Sign off with Yours faithfully."
    _install(desk.intake, "0a0b0c0d", text=rule, doc_kinds=["letter"], attorney="Avery Quill")
    out = desk.hold(desk.mail(ATTORNEY, rule), rule, rule, how="stated", kinds=["letter"])
    assert desk.read(out["held"])["proposal_id"] == "0a0b0c0d"
    assert [*desk.store()] == ["0a0b0c0d"]


# -- written to whom --------------------------------------------------------------------------------------------------------


def test_a_reader_the_seat_lists_is_kept_and_reaches_only_what_is_written_to_them(office) -> None:
    rule = "Say when the office is open."
    assert _stated(office, DANA, rule, whose="everyone", reader="tenants")["reader"] == "tenants"
    found = store.read(rule_said.rule_store_read.spec_dir())
    assert found.status == store.OK and found.reason == ""
    assert [r["text"] for r in store.applicable(found.rules, "letter", reader="tenants")] == [rule]
    assert store.applicable(found.rules, "letter", reader="owners") == store.applicable(found.rules, "letter") == []


@pytest.mark.parametrize(("which", "reader", "kept"), [("office", "mediator", False), ("desk", "tenants", False),
                                                        ("desk", "mediator", True), ("office", "owners", True)])  # fmt: skip
def test_the_readers_are_the_seats_own_list_and_a_law_firms_when_it_has_none(which, reader, kept, request) -> None:
    desk = request.getfixturevalue(which)
    out = desk.hold(desk.mail(ADMIN, "Say it plainly."), "Say it plainly.", "Say it plainly.", how="stated",
                    kinds=["letter"], whose="everyone", reader=reader)  # fmt: skip
    assert bool(out.get("held")) is kept and bool(out.get("to_smd")) is not kept


def test_a_reader_no_longer_listed_leaves_out_that_one_rule_and_the_rest_stand(office, caplog) -> None:
    to_tenants, plain = "Say when the office is open.", "Date every letter."
    _stated(office, DANA, to_tenants, whose="everyone", reader="tenants")
    office.broker.customer_path.write_text(OFFICE.replace("tenants, ", ""))
    kept = _stated(office, DANA, plain, whose="everyone")
    with caplog.at_level(logging.WARNING):
        found = store.read(rule_said.rule_store_read.spec_dir())
    assert found.status == store.OK and [r["rule_id"] for r in found.rules] == [kept["rule_id"]]
    assert "does not list" in caplog.text and "does not list" in found.reason


# -- the delivery and the removal -------------------------------------------------------------------------------------------


def test_the_seat_keeps_the_person_a_delivered_file_was_made_for(office) -> None:
    proven = {"file_id": "F-1", "name": "a.docx", "bytes": 3, "sha256": "c" * 64, "person": LEE, "attorney": "Lee"}
    [kept] = handover_settle.files([proven])
    assert (kept["person"], kept["attorney"]) == (LEE, "Lee")


def test_one_persons_rules_are_removed_by_their_address(office) -> None:
    mine = _stated(office, DANA, LETTERHEAD)["rule_id"]
    theirs = _stated(office, LEE, "Close with the office hours.")["rule_id"]
    asked = {"action": preference_purge.VERB, "person": DANA.upper(), "kind": "letter"}
    assert smd._root(office.broker, **asked)["ids"] == {"voice": [mine]}
    assert smd._root(office.broker, **asked, confirm=True)["accepted"] is True
    office.install()
    assert [*office.store()] == [theirs]
    probe = {**asked, "action": preference_purge.PROBE}
    assert smd._root(office.broker, **probe)["remaining"] == []


def test_an_attorneys_old_records_and_new_ones_are_removed_by_address_or_by_name(desk) -> None:
    _install(desk.intake, "0a0b0c0d", text="Old words.", doc_kinds=["letter"], attorney="Avery Quill",
             applied_by=preference_purge.preference_marker.APPLIED_AS)  # fmt: skip
    new = _stated(desk, ATTORNEY, LETTERHEAD)["rule_id"]
    for whose in ({"person": ATTORNEY}, {"attorney": "avery quill"}):
        out = smd._root(desk.broker, action=preference_purge.VERB, kind="letter", **whose)
        assert out["ids"] == {"voice": ["0a0b0c0d", new]}
    both = smd._root(desk.broker, action=preference_purge.VERB, kind="letter", person=ATTORNEY, attorney="Avery Quill")
    assert both["accepted"] is False
