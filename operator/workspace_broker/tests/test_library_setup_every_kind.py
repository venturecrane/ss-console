"""'Set up the document library' at the broker (2026-11-09): one request for every
kind, one reply with one list per kind, what the administrator's answer for each kind
does (a number, keep, another document pointed at, a doubt), and the made file's contract carried to the root writer.
Made-up firm, made-up documents."""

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
from workspace_broker import fixed_wording, reply_binding
from core.knowledge_base.library_setup_ledger import KINDS, EnvelopeError, validate_envelope
from workspace_broker.tests.test_library_setup_choose import _store, _thread, answer, ask
from workspace_broker.tests.test_library_setup_verbs import ADMIN, ON, _yaml, call, envelope, seat, submit  # noqa: F401 - seat is the fixture, used by name

SHA = {"r": "a" * 64, "r2": "b" * 64, "m": "c" * 64, "d": "d" * 64}


def _cand(fid: str, matter: str, saved: str, contract: str, score: int = 50) -> dict:
    return {"file_id": fid, "matter_id": f"mid-{fid}", "matter_number": matter, "saved_on": saved,
            "sha256": SHA.get(fid, "e" * 64), "score": score, "contract": contract}  # fmt: skip


LIBRARY_REPORT = {
    "setup_outcome": "library",
    "kinds": [
        {"kind": "discovery_set", "setup_outcome": "none_found", "found": 0, "candidates": [], "current": None},
        {
            "kind": "discovery_response",
            "setup_outcome": "candidates",
            "found": 7,
            "candidates": [_cand("r", "2024-0113", "2026-05-08", "styles", 90), _cand("r2", "2025-0021", "2026-02-01", "styles")],
            "current": None,
        },
        {"kind": "mediation_brief", "setup_outcome": "none_found", "found": 2, "candidates": [], "current": {"pinned": True}},
        {
            "kind": "memo",
            "setup_outcome": "candidates",
            "found": 4,
            "candidates": [_cand("m", "2024-0113", "2026-03-03", "marked")],
            "current": {"file_id": "lib-1", "version": "v2", "sha256": "f" * 64},
        },
        {
            "kind": "depo_outline",
            "setup_outcome": "candidates",
            "found": 1,
            "candidates": [_cand("d", "2025-0021", "2025-12-12", "styles")],
            "current": None,
        },
    ],
}  # fmt: skip


@pytest.fixture
def live(seat):
    broker, db, yaml_path, queue = seat
    yaml_path.write_text(_yaml(switch=ON))
    broker.drafting.thread_of = _thread(
        {f"<{x}@mail.firm.example>": "conv-1" for x in ("lib1", "reply1", "reply2", "reply3")}
    )
    return broker, db, yaml_path, queue


def _deliver(broker, jid: str, report: dict) -> None:
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    call(
        broker,
        "drafting_task_record",
        pid=1,
        uid=0,
        task_id=jid,
        state="delivered",
        fields={"cents": 0, "report": report},
    )


def _library(broker, report: dict | None = None) -> str:
    out = submit(broker, kind="library", request_ref="<lib1@mail.firm.example>",
                 request_text="Please set up the document library.")  # fmt: skip
    _deliver(broker, out["task_id"], report or LIBRARY_REPORT)
    return out["task_id"]


def _reply(broker, ref: str = "<reply1@mail.firm.example>", **answers) -> dict:
    return answer(broker, ask(broker, ref=ref), ref=ref, **answers)


def _queued(queue: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(queue.glob("*.json"))]


def _rendered(broker, jid: str) -> str:
    (text,) = fixed_wording.render("drafting_task", reply_binding.task_ledger(broker, "drafting_task").read(jid))
    return text


# ---- the request ---------------------------------------------------------------------------


def test_the_kinds_are_every_kind_the_drafting_task_makes_in_the_registrys_order():
    assert KINDS == ("discovery_set", "discovery_response", "mediation_brief", "memo", "depo_outline")
    assert tuple(W.KIND_NAMES) == KINDS


def test_set_up_the_document_library_is_one_task_for_every_kind(live):
    broker, _db, _y, queue = live
    out = submit(broker, kind="library", request_text="Initialize yourself and set up for our firm.")
    assert out["accepted"] is True and out["say"] == W.ack_library()
    (record,) = _queued(queue)
    assert record["setup_kind"] == "library" and "point_matter" not in record


def test_a_second_library_request_while_one_runs_is_refused_in_plain_words(live):
    broker, *_ = live
    submit(broker, kind="library")
    out = submit(broker, kind="library", request_ref="<lib2@mail.firm.example>")
    assert out["accepted"] is False and out["reason"] == W.SENTENCES["refused_underway_library"]


@pytest.mark.parametrize(
    "over,ok",
    [
        ({"kind": "memo", "matter": "2024-0113", "request_text": "Use the memo on matter 2024-0113."}, True),
        ({"kind": "memo", "matter": "2024-9999", "request_text": "Use the memo on matter 2024-0113."}, False),
        ({"kind": "memo", "document": "Case Evaluation", "request_text": "Use our Case Evaluation memo."}, True),
        ({"kind": "memo", "document": "Something else", "request_text": "Use our Case Evaluation memo."}, False),
        ({"kind": "library", "matter": "2024-0113", "request_text": "matter 2024-0113"}, False),
    ],
)
def test_what_a_request_points_at_must_be_its_own_words(over, ok):
    env = envelope(**over)
    if ok:
        assert validate_envelope(env)
    else:
        with pytest.raises(EnvelopeError):
            validate_envelope(env)


def test_a_pointed_request_queues_a_list_of_what_it_points_at(live):
    broker, _db, _y, queue = live
    out = submit(broker, kind="memo", matter="2024-0113", request_text="Set up our memos from matter 2024-0113.")
    assert out["say"] == W.ack_pointed("memo", "2024-0113", False)
    (record,) = _queued(queue)
    assert record["point_matter"] == "2024-0113" and "request_text" not in record


# ---- the reply: one list per kind ------------------------------------------------------


def test_the_library_reply_has_one_section_per_kind_and_says_what_each_uses_now(live):
    broker, *_ = live
    text = _rendered(broker, _library(broker))
    assert text.startswith(W.SENTENCES["library_lead"])
    assert "Discovery sets: we found none of the firm's own, so they stay as they are." in text
    assert "Discovery responses: we found 7 of the firm's own." in text
    assert "1. Matter 2024-0113, saved May 8, 2026, file r" in text
    assert "Mediation briefs: we found 2 of the firm's own and none the firm's file could be made from" in text
    assert text.count(W.SENTENCES["now_standard"]) == 3
    assert W.SENTENCES["now_pinned"] in text and W.SENTENCES["now_accepted"] in text
    assert W.SENTENCES["demand_not_listed"] in text and W.SENTENCES["library_question"] in text
    assert text.endswith(W.SENTENCES["outside"])
    assert chr(0x2014) not in text  # no em dash


def test_a_pointed_list_says_what_it_looked_at(live):
    broker, *_ = live
    out = submit(broker, kind="memo", matter="2024-0113", request_text="matter 2024-0113 please",
                 request_ref="<reply2@mail.firm.example>")  # fmt: skip
    _deliver(broker, out["task_id"], {"setup_outcome": "candidates", "candidates": [_cand("m", "2024-0113", "2026-03-03", "marked")], "current": None})  # fmt: skip
    text = _rendered(broker, out["task_id"])
    assert text.startswith(W.say("pointed_matter_lead", matter="2024-0113", **W.names("memo")))


def test_a_matter_the_firm_does_not_have_is_told(live):
    broker, *_ = live
    out = submit(broker, kind="memo", matter="1999-0001", request_text="matter 1999-0001")
    _deliver(broker, out["task_id"], {"setup_outcome": "matter_not_found", "candidates": []})
    assert _rendered(broker, out["task_id"]).startswith(W.say("matter_not_found", matter="1999-0001"))


# ---- the answer, kind by kind ---------------------------------------------------------------


def _accepts(queue: Path) -> dict[str, dict]:
    return {r["document_class"]: r for r in _queued(queue) if r.get("mode") == "accept"}


def test_each_kind_with_a_document_listed_is_one_open_item(live):
    broker, *_ = live
    parent = _library(broker)
    asked = ask(broker)
    assert [a["id"] for a in asked["asked"]] == ["discovery_response", "memo", "depo_outline"]
    assert {a["list"] for a in asked["asked"]} == {parent}
    assert asked["asked"][0]["text"] == (
        "Discovery responses: which should we use? 1. Matter 2024-0113, saved May 8, 2026. "
        "2. Matter 2025-0021, saved February 1, 2026. We recommend 1. In use now: our standard format."
    )


def test_a_number_queues_one_accept_task_for_its_kind_with_the_contract_the_list_named(live):
    broker, _db, _y, queue = live
    parent = _library(broker)
    out = _reply(broker, discovery_response="2", memo="keep", depo_outline="1")
    tasks = _accepts(queue)
    assert out["accepted"] is True and len(out["job_ids"]) == 2
    assert set(tasks) == {"discovery_response", "depo_outline"}
    picked = tasks["discovery_response"]
    assert (picked["choice"]["file_id"], picked["choice"]["contract"]) == ("r2", "styles")
    assert (picked["parent_id"], picked["setup_kind"]) == (parent, "discovery_response")
    assert out["say"] == W.chosen_library([("discovery_response", 2), ("memo", None), ("depo_outline", 1)])


def test_a_doubt_about_two_kinds_is_said_once_and_never_stops_a_clear_choice(live):
    broker, _db, _y, queue = live
    _library(broker)
    out = _reply(broker, discovery_response="unclear", memo="1", depo_outline="unclear")
    doubt = W.say("refused_unclear", many="discovery responses and deposition outlines")
    assert out["accepted"] is True and set(_accepts(queue)) == {"memo"}
    assert out["say"] == f"{W.chosen_library([('memo', 1)])} {doubt}" and "reason" not in out


def test_a_kind_they_did_not_mention_stays_open_and_unsaid(live):
    broker, *_ = live
    _library(broker)
    out = _reply(broker, discovery_response="not_an_answer", memo="1", depo_outline="not_an_answer")
    assert out["say"] == W.chosen_library([("memo", 1)])
    chosen = [a["id"] for a in ask(broker)["asked"] if "Already chosen" in a["text"]]
    assert chosen == ["memo"]


def test_one_answer_that_could_not_be_read_changes_nothing_for_any_kind(live):
    broker, _db, _y, queue = live
    _library(broker)
    assert _reply(broker, memo="1", depo_outline="unread")["reason_key"] == "refused_unread"
    assert _accepts(queue) == {}


def test_a_document_they_name_is_handed_back_with_their_words_and_the_request_finds_it(live):
    broker, _db, _y, queue = live
    _library(broker)
    out = _reply(broker, memo="point", depo_outline="1")
    assert out["point"] == [{"kind": "memo", "attorney": None, "said": ["their line"]}]
    assert out["say"] == W.chosen_library([("depo_outline", 1)])
    # The turn then names the document through the request verb, and its list is the newest for that kind.
    ref = "<reply2@mail.firm.example>"
    pointed = submit(broker, kind="memo", matter="2023-0777", request_ref=ref, request_text="the one on 2023-0777")
    found = {"setup_outcome": "candidates", "candidates": [_cand("m2", "2023-0777", "2025-01-01", "styles")]}
    _deliver(broker, pointed["task_id"], found)
    asked = ask(broker, ref="<reply3@mail.firm.example>")
    assert {a["id"]: a["list"] == pointed["task_id"] for a in asked["asked"]} == {
        "discovery_response": False,
        "memo": True,
        "depo_outline": False,
    }
    out = answer(broker, asked, ref="<reply3@mail.firm.example>", memo="1")
    assert out["say"] == W.chosen("memo", 1)
    assert _accepts(queue)["memo"]["parent_id"] == pointed["task_id"]


def test_a_pointed_list_that_found_nothing_leaves_the_library_list_open(live):
    broker, *_ = live
    parent = _library(broker)
    out = submit(broker, kind="memo", matter="1999-0001", request_text="matter 1999-0001",
                 request_ref="<reply2@mail.firm.example>")  # fmt: skip
    _deliver(broker, out["task_id"], {"setup_outcome": "none_found", "candidates": []})
    assert {a["id"]: a["list"] for a in ask(broker)["asked"]}["memo"] == parent


def test_a_kind_already_chosen_is_told_what_stands_and_other_kinds_are_still_set(live):
    broker, *_ = live
    _library(broker)
    assert _reply(broker, memo="1")["accepted"] is True
    again = _reply(broker, memo="1", discovery_response="1")
    stands = W.say("already_chosen", n=1, many="memos")
    assert again["say"] == f"{W.chosen_library([('discovery_response', 1)])} {stands}"


def _memo_and_brief_lists(broker) -> None:
    for kind, ref in (("memo", "lib1"), ("mediation_brief", "reply2")):
        out = submit(broker, kind=kind, request_ref=f"<{ref}@mail.firm.example>")
        listed = [_cand("m", "2024-0113", "2026-03-03", "marked"), _cand("d", "2025-0021", "2025-12-12", "styles")]
        _deliver(broker, out["task_id"], {"setup_outcome": "candidates", "candidates": listed})


def test_an_answer_for_a_list_replaced_elsewhere_is_told_so_beside_the_one_that_is_set(live):
    """ "memos 2, briefs 1", when memos were asked for again in another conversation."""
    broker, _db, _y, queue = live
    _memo_and_brief_lists(broker)
    submit(broker, kind="memo", request_ref="<elsewhere@mail.firm.example>")
    assert {a["id"]: a["text"].endswith(" Closed.") for a in ask(broker)["asked"]} == {
        "mediation_brief": False,
        "memo": True,
    }
    out = _reply(broker, memo="2", mediation_brief="1")
    assert out["say"] == f"{W.chosen('mediation_brief', 1)} {W.say('refused_superseded', many='memos')}"
    assert set(_accepts(queue)) == {"mediation_brief"}


def test_an_answer_for_a_list_another_administrator_asked_for_is_told_so(live):
    broker, db, _y, queue = live
    _memo_and_brief_lists(broker)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE library_setup_tasks SET requester='other@firm.example' WHERE document_class='memo'")
    out = _reply(broker, memo="2", mediation_brief="1")
    assert out["say"] == f"{W.chosen('mediation_brief', 1)} {W.say('refused_not_requester', many='memos')}"
    assert set(_accepts(queue)) == {"mediation_brief"}
    assert _reply(broker, memo="not_an_answer", mediation_brief="not_an_answer").keys().isdisjoint({"say", "reason"})


def test_a_newer_library_request_replaces_the_list(live):
    broker, *_ = live
    _library(broker)
    submit(broker, kind="library", request_ref="<lib9@mail.firm.example>")
    assert ask(broker)["reason_key"] == "refused_superseded"


# ---- the contract reaches the root writer ------------------------------------------------


def test_a_styles_file_is_spooled_with_contract_styles_and_anything_else_is_refused(live, tmp_path):
    broker, *_ = live
    broker.establishment = _store(tmp_path, broker)
    _library(broker)
    jid = _reply(broker, discovery_response="1")["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    data = b"made styles base"
    filed = {"file_id": "lib-2", "version": "v1", "sha256": hashlib.sha256(data).hexdigest()}
    req = {
        "task_id": jid,
        "data_b64": base64.b64encode(data).decode(),
        "filed": filed,
        "fixed_strings": [],
        "replaces": None,
    }
    with pytest.raises(Exception):
        call(broker, "library_setup_accept_submit", pid=1, uid=0, contract="prototypes", **req)
    out = call(broker, "library_setup_accept_submit", pid=1, uid=0, contract="styles", **req)
    sub = json.loads((broker.establishment.runs_dir / out["run_id"] / "submission.json").read_text())
    assert (sub["acceptance"]["kind"], sub["acceptance"]["contract"]) == ("discovery_response", "styles")
