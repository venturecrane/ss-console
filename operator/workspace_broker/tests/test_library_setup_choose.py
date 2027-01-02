"""The administrator's choice from a "set up our ..." list: the open list handed out,
what each answer read from their reply does (library_setup_choose.py), and the made file's hand-off to the root writer.
Every refusal path makes nothing; both switch states; the audit rows of a
switched-on seat. Made-up firm."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.knowledge_base import library_setup_wording as W
from workspace_broker.tests.test_library_setup_verbs import ADMIN, OFF, ON, _yaml, call, seat, submit  # noqa: F401 - the fixture, used by name

CANDIDATES = [
    {
        "file_id": "f-old",
        "matter_id": "m-2",
        "matter_number": "1002",
        "saved_on": "2023-11-07",
        "sha256": "a" * 64,
        "score": 90,
    },
    {
        "file_id": "f-new",
        "matter_id": "m-1",
        "matter_number": "1001",
        "saved_on": "2026-05-08",
        "sha256": "b" * 64,
        "score": 70,
    },
]


def _thread(conversations: dict[str, str]):
    return lambda ref: conversations.get(ref, "conv-other")


def _list(broker, ref="<setup1@mail.firm.example>", donors=None, **over) -> str:
    jid = submit(broker, request_ref=ref, **over)["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    report = {"setup_outcome": "candidates", "candidates": CANDIDATES, **({"chart_donors": donors} if donors else {})}
    call(
        broker,
        "drafting_task_record",
        pid=1,
        uid=0,
        task_id=jid,
        state="delivered",
        fields={"cents": 0, "report": report},
    )
    return jid


def ask(broker, sender=ADMIN, ref="<reply1@mail.firm.example>") -> dict:
    """The first call: which lists are open in this thread."""
    return call(broker, "library_setup_choose", envelope={"requested_by": sender, "request_ref": ref})


def answer(broker, asked, sender=ADMIN, ref="<reply1@mail.firm.example>", text="their line", **answers) -> dict:
    """The second call: ``answers`` by kind, each resting on the reply's one line, about the lists ``asked`` gave."""
    lists = {a["id"]: a["list"] for a in asked.get("asked", [])}
    given = {k: {"answer": a, "said": ["their line"], "list": lists.get(k)} for k, a in answers.items()}
    env = {"requested_by": sender, "request_ref": ref, "reply_text": text, "answers": given}
    return call(broker, "library_setup_choose", envelope=env)


def choose(broker, memo="2", ref="<reply1@mail.firm.example>") -> dict:
    asked = ask(broker, ref=ref)
    return answer(broker, asked, ref=ref, memo=memo) if asked.get("asked") else asked


@pytest.fixture
def live(seat):
    broker, db, yaml_path, queue = seat
    yaml_path.write_text(_yaml(switch=ON))
    broker.drafting.thread_of = _thread(
        {"<setup1@mail.firm.example>": "conv-1", "<reply1@mail.firm.example>": "conv-1"}
    )
    return broker, db, yaml_path, queue


def _audit(db: str) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT action_type FROM audit_log ORDER BY rowid")]
    finally:
        conn.close()


# ---- the verb -------------------------------------------------------------------------------


def test_a_valid_choice_queues_one_accept_task_with_the_chosen_documents_ids(live):
    broker, db, _y, queue = live
    parent = _list(broker)
    out = choose(broker)
    assert out["accepted"] is True and out["live"] is True and out["say"] == W.chosen("memo", 2)
    record = json.loads((queue / f"{out['task_id']}.json").read_text())
    assert record["mode"] == "accept" and record["parent_id"] == parent
    assert record["choice"] == {
        "n": 2,
        **{k: CANDIDATES[1][k] for k in ("file_id", "matter_id", "matter_number", "saved_on", "sha256")},
    }
    assert "their line" not in json.dumps(record)
    assert _audit(db)[-1] == "LIBRARY_SETUP_CHOSEN"


def test_the_open_list_is_one_item_in_the_words_the_reader_was_measured_with(live):
    broker, *_ = live
    parent = _list(broker)
    text = (
        "Memos: which should we use? 1. Matter 1002, saved November 7, 2023. "
        "2. Matter 1001, saved May 8, 2026. We recommend 1."
    )
    allowed = ["1", "2", "keep", "point", "unclear", "not_an_answer"]
    item = {"id": "memo", "kind": "library_kind", "text": text, "allowed": allowed, "list": parent}
    assert ask(broker) == {"ok": True, "accepted": False, "asked": [item]}


@pytest.mark.parametrize(
    "said,key",
    [
        ("unclear", "refused_unclear"),
        ("unread", "refused_unread"),
        ("9", "refused_unclear"),
        ("0", "refused_unclear"),
        ("yes", "refused_unclear"),
    ],
)
def test_an_answer_that_chooses_nothing_says_so_and_makes_nothing(live, said, key):
    broker, _db, _y, queue = live
    _list(broker)
    before = set(queue.glob("*.json"))
    out = choose(broker, said)
    assert (out["accepted"], out["reason_key"], out["reason"]) == (False, key, W.say(key, many="memos"))
    assert "The list is still open." in out["reason"] and "?" not in out["reason"]
    assert set(queue.glob("*.json")) == before
    assert choose(broker)["accepted"] is True  # it was


def test_a_reply_about_something_else_says_nothing(live):
    broker, *_ = live
    _list(broker)
    out = choose(broker, "not_an_answer")
    assert out["accepted"] is False and not {"say", "reason", "point"} & set(out)


def test_an_answer_that_rests_on_no_line_of_the_email_makes_nothing(live):
    broker, *_ = live
    _list(broker)
    assert answer(broker, ask(broker), text="another line", memo="2")["reason_key"] == "refused_unclear"


def test_only_the_administrator_who_asked_is_asked_or_heard(live):
    broker, *_ = live
    _list(broker)
    asked = ask(broker)
    for out in (ask(broker, sender="staff@firm.example"), answer(broker, asked, sender="staff@firm.example", memo="2")):
        assert (out["accepted"], out["reason_key"]) == (False, "refused_not_requester") and "asked" not in out


def test_a_reply_in_another_thread_has_no_list(live):
    broker, *_ = live
    _list(broker)
    assert ask(broker, ref="<elsewhere@mail.firm.example>")["reason_key"] == "refused_no_list"


def test_a_thread_the_mailbox_cannot_read_refuses_rather_than_guesses(live):
    broker, *_ = live
    _list(broker)

    def down(_ref):
        raise RuntimeError("graph down")

    broker.drafting.thread_of = down
    assert choose(broker)["reason_key"] == "refused_unreadable"


def test_a_list_a_later_request_replaced_cannot_be_chosen_from(live):
    broker, *_ = live
    _list(broker)
    asked = ask(broker)
    submit(broker, request_ref="<setup9@mail.firm.example>")  # a later "set up our memos"
    assert ask(broker)["reason_key"] == "refused_superseded"
    assert answer(broker, asked, memo="2")["reason_key"] == "refused_superseded"


def test_an_answer_is_held_to_the_list_it_was_asked_about(live):
    """A number means a document on the list they were reading, never the same number on a newer one."""
    broker, *_ = live
    _list(broker)
    asked = ask(broker)
    _list(broker)
    assert answer(broker, asked, memo="2")["reason_key"] == "refused_superseded"


@pytest.mark.parametrize(
    "said,key",
    [
        ("2", "already_chosen"),
        ("1", "refused_chosen"),
        ("keep", "refused_chosen"),
        ("unclear", "refused_chosen"),
    ],
)
def test_a_new_answer_for_a_kind_already_chosen_is_told_what_stands_and_sets_nothing(live, said, key):
    broker, _db, _y, queue = live
    _list(broker)
    assert choose(broker, "2")["accepted"] is True
    before = set(queue.glob("*.json"))
    assert ask(broker)["asked"][0]["text"].endswith(" Already chosen: 2.")
    out = choose(broker, said)
    assert (out["accepted"], out["reason_key"], out["reason"]) == (False, key, W.say(key, n=2, many="memos"))
    assert set(queue.glob("*.json")) == before


def test_another_document_named_for_a_kind_already_chosen_is_a_new_search(live):
    broker, *_ = live
    _list(broker)
    choose(broker, "2")
    out = choose(broker, "point")
    assert [p["kind"] for p in out["point"]] == ["memo"] and "reason" not in out


@pytest.mark.parametrize("ending", ["unusable", "not_a_form", "changed"])
def test_a_choice_whose_document_could_not_be_used_leaves_the_kind_open(live, ending):
    broker, _db, _y, queue = live
    _list(broker)
    jid = choose(broker, "2")["task_id"]
    for state, fields in (("running", {}), ("delivered", {"cents": 0, "report": {"setup_outcome": ending}})):
        call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state=state, fields=fields)
    assert "Already chosen" not in ask(broker)["asked"][0]["text"]
    assert choose(broker, "keep")["say"] == W.chosen_library([("memo", None)])
    assert [p["kind"] for p in choose(broker, "point")["point"]] == ["memo"]
    assert choose(broker, "1")["say"] == W.chosen("memo", 1)
    assert choose(broker, "2")["reason"] == W.say("refused_chosen", n=1, many="memos")  # the new one stands


def test_a_kind_already_chosen_that_the_reply_leaves_alone_says_nothing(live):
    broker, *_ = live
    _list(broker)
    choose(broker)
    assert not {"say", "reason", "point"} & set(choose(broker, "not_an_answer"))


def test_off_the_choice_is_answered_as_today_and_nothing_is_queued(live):
    broker, db, yaml_path, queue = live
    _list(broker)
    yaml_path.write_text(_yaml(switch=OFF))
    before = set(queue.glob("*.json"))
    off = {"ok": True, "accepted": False, "live": False}
    assert ask(broker) == off and answer(broker, {}, memo="2") == off
    assert set(queue.glob("*.json")) == before and "LIBRARY_SETUP_CHOSEN" not in _audit(db)


def test_an_unreadable_switch_queues_a_dark_task_that_holds(live):
    broker, _db, yaml_path, queue = live
    _list(broker)
    yaml_path.write_text(_yaml(switch="logic_in_code:\n  library_setup: loud"))
    out = choose(broker)
    assert out["accepted"] is True and out["live"] is False and "say" not in out
    assert json.loads((queue / f"{out['task_id']}.json").read_text())["live"] is False


# ---- the hand-off ----------------------------------------------------------------------------


def _accept_running(broker) -> str:
    _list(broker)
    jid = choose(broker)["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    return jid


def _store(tmp_path: Path, broker):
    """The REAL establishment spool (its status read is the one the kind polls)."""
    from workspace_broker.establishment_store import EstablishmentStore

    root = tmp_path / "spool"
    for d in ("runs", "results", "staging"):
        (root / d).mkdir(parents=True)
    return EstablishmentStore(root, broker.ledger)


def _intake_answers(store, run_id: str, status: str) -> None:
    """What the root intake writes when a run ends (``EstablishIntake._write_result``)."""
    result = {"schema_version": 1, "run_id": run_id, "phase": "install", "status": status, "reasons": []}
    (store.results_dir / f"{run_id}.json").write_text(json.dumps(result))


def test_the_made_file_is_spooled_in_the_writers_shape(live, tmp_path):
    broker, *_ = live
    broker.establishment = _store(tmp_path, broker)
    jid = _accept_running(broker)
    data = b"made file bytes"
    filed = {"file_id": "lib-1", "version": "v1", "sha256": hashlib.sha256(data).hexdigest()}
    out = call(broker, "library_setup_accept_submit", pid=1, uid=0, task_id=jid, data_b64=base64.b64encode(data).decode(),
               filed=filed, fixed_strings=["Plaintiff's Mediation Brief"], replaces=None)  # fmt: skip
    run = broker.establishment.runs_dir / out["run_id"]
    assert (run / "file.docx").read_bytes() == data
    sub = json.loads((run / "submission.json").read_text())
    assert sub["scope"] == "library_accept" and sub["phase"] == "install"
    acc = sub["acceptance"]
    assert set(acc) == {"kind", "attorney", "file_id", "version", "contract", "accepted_by", "accepted_at", "sha256",
                        "fixed_strings", "replaces", "chart_source"}  # fmt: skip
    assert (acc["kind"], acc["file_id"], acc["version"], acc["contract"], acc["accepted_by"]) == (
        "memo", "lib-1", "v1", "marked", ADMIN)  # fmt: skip
    pending = call(broker, "library_setup_accept_status", pid=1, uid=0, task_id=jid)
    assert pending["status"] == "pending"
    _intake_answers(broker.establishment, out["run_id"], "installed")
    done = call(broker, "library_setup_accept_status", pid=1, uid=0, task_id=jid)
    assert done["status"] == "complete" and done["result"]["status"] == "installed"


DONORS = [{"file_id": "d-1", "matter_id": "m-3", "sha256": "d" * 64, "extra": "dropped"}]


def test_the_hunts_chart_donors_ride_the_choice_and_the_chart_source_rides_the_acceptance(live, tmp_path):
    """The coordinator's decision on #3876: the accept task takes a chartless memo's
    tables' look from the firm's own chart memos the hunt named; the broker hands it
    the ids, and the acceptance carries which one was used."""
    broker, db, *_ = live
    broker.establishment = _store(tmp_path, broker)
    _list(broker, donors=DONORS)
    jid = choose(broker)["task_id"]
    conn = sqlite3.connect(db)
    try:
        (raw,) = conn.execute("SELECT choice_json FROM library_setup_tasks WHERE id=?", (jid,)).fetchone()
    finally:
        conn.close()
    assert json.loads(raw)["chart_donors"] == [{"file_id": "d-1", "matter_id": "m-3", "sha256": "d" * 64}]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    data = b"made file bytes"
    chart = {"from": "firm_memo", "file_id": "d-1", "sha256": "d" * 64}
    filed = {"file_id": "lib-1", "version": "v1", "sha256": hashlib.sha256(data).hexdigest()}
    out = call(broker, "library_setup_accept_submit", pid=1, uid=0, task_id=jid, data_b64=base64.b64encode(data).decode(),
               filed=filed, fixed_strings=[], replaces=None, chart_source=chart)  # fmt: skip
    sub = json.loads((broker.establishment.runs_dir / out["run_id"] / "submission.json").read_text())
    assert sub["acceptance"]["chart_source"] == chart


def test_bytes_that_are_not_the_filed_ones_are_refused(live, tmp_path):
    broker, *_ = live
    broker.establishment = _store(tmp_path, broker)
    jid = _accept_running(broker)
    with pytest.raises(Exception):
        call(broker, "library_setup_accept_submit", pid=1, uid=0, task_id=jid, data_b64=base64.b64encode(b"x").decode(),
             filed={"file_id": "lib-1", "version": "v1", "sha256": "0" * 64}, fixed_strings=[], replaces=None)  # fmt: skip
    assert not list(broker.establishment.runs_dir.iterdir())


def test_only_root_may_hand_off(live, tmp_path):
    broker, *_ = live
    broker.establishment = _store(tmp_path, broker)
    jid = _accept_running(broker)
    with pytest.raises(Exception):
        call(broker, "library_setup_accept_submit", task_id=jid, data_b64="", filed={}, fixed_strings=[], replaces=None)


# ---- the read-back ----------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["accepted", "accepted_pending"])
def test_the_read_back_names_the_document_kind_and_who(live, outcome):
    from workspace_broker import fixed_wording, reply_binding

    broker, db, *_ = live
    jid = _accept_running(broker)
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered",
         fields={"cents": 0, "report": {"setup_outcome": outcome}})  # fmt: skip
    (text,) = fixed_wording.render("drafting_task", reply_binding.task_ledger(broker, "drafting_task").read(jid))
    values = {"saved": "May 8, 2026", "matter": "1001", "file_id": "f-new", **W.names("memo")}
    assert text.startswith(W.say("done_firm", **values))
    assert (W.say("done_pending") in text) is (outcome == "accepted_pending")
    assert _audit(db)[-1] == "LIBRARY_SETUP_ACCEPTED"


def test_a_dark_seat_writes_no_audit_row(seat):
    broker, db, *_ = seat
    _list(broker)
    assert not [t for t in _audit(db) if t.startswith("LIBRARY_SETUP")]
