"""An email is one request that keeps every ask in it (``handover.tasks_of``; the ``tasks`` option): each joins the
email's one row as a task on its own matter, whatever its kind and in whatever order; the delivery makes them, or the
seat tells SMD once and says so in the one reply. Real intake, ledgers and delivery; every value is invented."""

from __future__ import annotations

import itertools
import json

import pytest

from workspace_broker import handover, handover_return, handover_settle, handover_tasks, job_intake, smd_owed
from workspace_broker.delivered_wording import REPORT_CALLED
from workspace_broker.handover_return import Refused
from workspace_broker.litigation_report import ACTS, REPORTS
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests.test_handover_chronology_debit import ALL_TIME, CHRON
from workspace_broker.tests.test_litigation_handed import (  # noqa: F401 - the fixtures are used by name
    ASKS,
    _answered,
    _ask,
    _claimed,
    _held,
    _over,
    _record,
    _ref,
    _reply,
    _rows,
    _smds,
    handing,
    seat,
)

HARLAN, ORTEGA = "0a1b2c3d-1111-4222-8333-444455556666", "0a1b2c3d-7777-4888-8999-aaaabbbbcccc"
NUMBER = {HARLAN: "24-0117", ORTEGA: "24-0230"}
WORKBOOK = "Matters covered: 12."


@pytest.fixture
def on(handing, monkeypatch):
    """The seat of the litigation tests with the option on; ``options`` is what its file lists."""
    options = [handover.TASKS]
    monkeypatch.setattr(handover.lane_takers, "authored_list", lambda key: options)
    broker, db, *_ = handing
    return broker, db, options


def _want(broker, lane: str, matter: str = HARLAN, n: int = 1, by_number: bool = False) -> dict:
    """A submit of email ``n`` whose lane's own checks passed."""
    named = {"matter_id": NUMBER[matter]} if by_number else {"matter": {"id": matter, "number": NUMBER[matter]}}
    sent = {"request_ref": _ref(n), "requested_by": lv.ADMIN, "request_text": "Please.", **named}
    return job_intake.hand(broker, f"{lane}_job_submit", {"envelope": sent})


def _row(db: str) -> dict:
    (row,) = _held(db)
    return handover_return.read_row(db, row["id"])


def _told(db: str) -> list[dict]:
    return [r for r in _rows(db) if r["kind"] == smd_owed.KIND_RECORDS]


def _file(task: str | None, n: int = 1) -> dict:
    return {
        "file_id": f"F-{n}",
        "name": f"{n}.docx",
        "bytes": 10,
        "sha256": "e" * 64,
        **({"task": task} if task else {}),
    }


def _paper(task: str) -> dict:
    return {"file_id": "P-1", "name": "Chart.pdf", "handle": "a" * 32, "sha256": "f" * 64, "task": task}


def _deliver(db: str, row: dict, files: list, chron=None, attach=None, left=None) -> dict:
    form = "new_document" if files else "answer"
    return handover_return.deliver(db, None, row["id"], form, files, [], chron, "Here it is.", attach=attach, left=left)


ASK = {
    "list": lambda b: _ask(b),
    "papers": lambda b: _want(b, "records", ORTEGA, by_number=True),
    "memo": lambda b: _want(b, "drafting", HARLAN),
}
LANE = {"list": "litigation", "papers": "records", "memo": "drafting"}


@pytest.fixture
def mailed(monkeypatch):
    """Papers pass the send's own checks (held elsewhere, test_handover_attach_reply)."""
    monkeypatch.setattr(handover_settle, "vet", lambda *_a: None)


@pytest.mark.parametrize("order", list(itertools.permutations(ASK)))
def test_three_asks_in_any_order_are_one_row_and_one_reply_each_on_its_matter(on, mailed, order) -> None:
    broker, db, _o = on
    for name in (*order, *order):  # each submitted twice, as a turn that tries again does
        assert ASK[name](broker)["handed_to_workspace"] is True
    first = _row(db)
    lanes = [LANE[o] for o in order if o != "list"]
    assert [t["lane"] for t in first["tasks"] if t["lane"] != "litigation"] == lanes and len(first["tasks"]) == 3
    assert first["tasks"][0]["lane"] == lanes[0]
    assert first["envelope"]["lane"] == lanes[0]  # what the agents make, and its matter, whichever came first
    assert first["matter_number"] == {"records": NUMBER[ORTEGA], "drafting": NUMBER[HARLAN]}[lanes[0]]
    handover_settle.set_matter(db, first["id"], ORTEGA, NUMBER[ORTEGA])  # the papers' ask gave a number alone
    by = {t["lane"]: t for t in _row(db)["tasks"]}
    matters = {k: t["matter_id"] for k, t in by.items()}
    assert matters == {"litigation": lv.LIBRARY, "records": ORTEGA, "drafting": HARLAN}
    _record(broker, by["litigation"]["id"], stage="built", matters_total=12)
    files = [_file(by["drafting"]["id"], 1), _file(by["litigation"]["id"], 2)]
    out = _deliver(db, first, files, attach=[_paper(by["records"]["id"])])
    (kept,) = _rows(db, "handover_deliveries")
    assert out["delivered"] is True and _told(db) == []
    assert json.loads(kept["attach_json"])["words"] == f"Here it is.\n\n{WORKBOOK}"
    assert _rows(db, "litigation_jobs")[0]["state"] == "delivered"


@pytest.mark.parametrize("order", list(itertools.permutations(ASK)))
@pytest.mark.parametrize("made", list(ASK))
def test_what_was_not_made_is_told_to_smd_once_and_said_in_the_reply(on, mailed, order, made) -> None:
    broker, db, _o = on
    for name in order:
        ASK[name](broker)
    row = _row(db)
    by = {t["lane"]: t["id"] for t in row["tasks"]}
    _record(broker, by["litigation"], stage="built", matters_total=12)
    line, left = "Not made: the litigation list.", "the memo or the papers, whose pages\n could not be read"
    if made == "papers":
        _deliver(db, row, [], attach=[_paper(by["records"])], left=left)
        said = json.loads(_rows(db, "handover_deliveries")[0]["attach_json"])["words"]
    else:
        _deliver(db, row, [_file(by[LANE[made]])], left=left)
        said = _reply(db, row["id"])
    assert said.split("\n\n") == [
        "Here it is.",
        WORKBOOK if made == "list" else line,
    ]  # the agents' own words say theirs
    (item,) = _told(db)
    assert item["closed_at"] is None and (line in item["detail"]) is (made != "list")
    assert "the memo or the papers, whose pages could not be read" in item["detail"]
    assert _rows(db, "litigation_jobs")[0]["state"] == ("delivered" if made == "list" else "failed")
    assert _deliver(db, row, [_file(by["drafting"])])["code"] == "already_delivered" and len(_told(db)) == 1


def test_a_list_not_made_holds_no_place_in_the_allowance(on, handing) -> None:
    broker, db, _o = on
    handing[2].write_text(
        handing[2]
        .read_text()
        .replace(
            "          discovery_breakdown: 'on'\n",
            "          discovery_breakdown: 'on'\n          litigation_list_allowance_per_cycle: 1\n",
        )
    )
    ASK["memo"](broker)
    ASK["list"](broker)
    row = _row(db)
    _record(broker, row["tasks"][1]["id"], stage="built")
    assert broker.litigation.list_allowance("")["used"] == 1
    _deliver(db, row, [_file(row["tasks"][0]["id"])])
    assert broker.litigation.list_allowance("")["used"] == 0


def test_words_alone_answer_an_ask_the_agents_make_and_never_a_list(on) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    row = _row(db)
    _deliver(db, row, [], left="  ")
    assert _reply(db, row["id"]) == "Here it is." and _told(db) == []
    _ask(broker, 2)
    _want(broker, "drafting", ORTEGA, n=2)
    second = next(r["id"] for r in _held(db) if r["closed_at"] is None)
    _deliver(db, {"id": second}, [])
    assert _reply(db, second) == "Here it is.\n\nNot made: the litigation list." and len(_told(db)) == 1


@pytest.mark.parametrize("files", [0, 1])
def test_what_the_agents_could_not_make_is_smds_once_in_their_words(on, files) -> None:
    """A reply in words, or one draft of two: code never guesses which ask was answered."""
    broker, db, _o = on
    _want(broker, "drafting", HARLAN)
    _want(broker, "drafting", ORTEGA)
    row = _row(db)
    made = [_file(row["tasks"][0]["id"])] * files
    for _ in range(2):
        _deliver(db, row, made, left="the second memo: its matter could not be read. " + "x" * 900)
    (item,) = _told(db)
    assert "the second memo: its matter could not be read." in item["detail"]
    assert len(item["detail"]) <= smd_owed.DETAIL_MAX and _reply(db, row["id"]) == "Here it is."


def test_the_verb_passes_what_was_left(on) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    sent = {"owed_id": _row(db)["id"], "form": "answer", "message": "Here it is.", "left": "the memo"}
    assert handover_return.verb(broker, "handover_deliver", sent, 0, None)["delivered"] is True
    assert "the memo" in _told(db)[0]["detail"]


@pytest.mark.parametrize("beside", [None, "memo", "papers"])
def test_a_paper_never_stands_for_a_list(on, mailed, beside) -> None:
    broker, db, _o = on
    ASK["list"](broker)
    if beside:
        ASK[beside](broker)
    row = _row(db)
    by = {t["lane"]: t["id"] for t in row["tasks"]}
    files = [_file(by["drafting"])] if beside == "memo" else []
    with pytest.raises(Refused, match="paper_for_built"):
        _deliver(db, row, files, attach=[_paper(by["litigation"])])
    assert _held(db)[0]["closed_at"] is None and _told(db) == []


def _again(broker, lane: str, *matters: dict) -> None:
    for named in matters:
        sent = {"request_ref": _ref(1), "requested_by": lv.ADMIN, "request_text": "Please.", **named}
        assert job_intake.hand(broker, f"{lane}_job_submit", {"envelope": sent})["handed_to_workspace"] is True


ID, NUM = {"matter": {"id": HARLAN}}, {"matter_id": NUMBER[HARLAN]}
BOTH = {"matter": {"id": HARLAN, "number": NUMBER[HARLAN]}}
OTHER = {"matter": {"id": ORTEGA, "number": NUMBER[ORTEGA]}}


@pytest.mark.parametrize(
    ("asks", "matters"),
    [
        ((BOTH, NUM), [HARLAN]),
        ((NUM, BOTH), [None]),
        ((BOTH, ID), [HARLAN]),
        ((ID, NUM), [HARLAN, None]),  # an id and a number are never compared: twice there, and harmless
        (({}, OTHER), [None, ORTEGA]),  # an ask with no matter never swallows one that names its own
        ((OTHER, {}, BOTH), [ORTEGA, None, HARLAN]),
        (({}, {}), [None]),
        ((BOTH, {**BOTH, "document_class": "memo"}), [HARLAN, HARLAN]),  # two documents of one kind
    ],
)
def test_the_same_ask_again_is_one_task_and_any_doubt_is_a_new_one(on, asks, matters) -> None:
    broker, db, _o = on
    _again(broker, "drafting", *asks)
    row = _row(db)
    assert [t["matter_id"] for t in row["tasks"]] == matters
    _deliver(db, row, [_file(row["tasks"][-1]["id"])])
    assert _reply(db, row["id"]) == "Here it is." and _told(db) == []


@pytest.mark.parametrize("first", ["drafting", "demand"])
def test_an_ask_that_gives_only_a_number_the_row_knows_is_on_that_matter(on, first) -> None:
    broker, db, _o = on
    _again(broker, first, BOTH)
    _again(broker, "records", NUM)
    assert [t["matter_id"] for t in _row(db)["tasks"]] == [HARLAN, HARLAN]
    _want(broker, "medchron", ORTEGA, by_number=True)
    assert _row(db)["tasks"][2]["matter_id"] is None  # no ask gave that number's id


@pytest.mark.parametrize("option", [True, False])
@pytest.mark.parametrize("beside", ["another list", "a paper"])
def test_a_row_from_before_tasks_ends_whole_whatever_stopped(on, mailed, option, beside) -> None:
    """Its workspace is a release behind, or the option is off: made with any document, not made with none, SMD told by
    nobody here, no line. The same seat with ``left`` sent to it by mistake says no more."""
    broker, db, options = on
    options.clear()
    ASK["list"](broker)
    if beside == "another list":
        _ask(broker, request_text=ASKS["deadlines"])
    row = _row(db)
    one, *rest = (t["id"] for t in row["tasks"])
    _record(broker, one, stage="stopped", matters_total=12)
    for t in rest:
        _record(broker, t, stage="built", matters_total=12)
    options += [handover.TASKS] * option
    files, papers = ([_file(None)], None) if rest else ([], [_paper(one)])
    _deliver(db, row, files, attach=papers, left="the first list")
    assert _told(db) == []
    assert {j["state"] for j in _rows(db, "litigation_jobs")} == {"delivered" if rest else "failed"}
    if rest:
        assert _reply(db, row["id"]).split("\n\n")[0] == "Here it is." and "Not made" not in _reply(db, row["id"])
    else:
        assert json.loads(_rows(db, "handover_deliveries")[0]["attach_json"])["words"] == "Here it is."


def test_two_drafts_on_two_matters_are_two_tasks_and_a_file_for_neither_is_refused(on) -> None:
    broker, db, _o = on
    for matter in (HARLAN, ORTEGA, HARLAN):
        _want(broker, "drafting", matter)
    row = _row(db)
    assert [t["matter_id"] for t in row["tasks"]] == [HARLAN, ORTEGA] and row["matter_id"] == HARLAN
    for bad in (_file("T-9"), _file(None)):
        with pytest.raises(Refused, match="unknown_task"):
            _deliver(db, row, [bad])
    assert _held(db)[0]["closed_at"] is None and _told(db) == []
    _deliver(db, row, [_file(row["tasks"][1]["id"])])
    assert _reply(db, row["id"]) == "Here it is." and _told(db) == []


def test_a_one_task_rows_file_needs_no_name(on) -> None:
    broker, db, _o = on
    ASK["list"](broker)
    row = _row(db)
    _record(broker, row["tasks"][0]["id"], stage="built", matters_total=12)
    _deliver(db, row, [_file(None)])
    assert _reply(db, row["id"]) == f"Here it is.\n\n{WORKBOOK}" and _told(db) == []


@pytest.mark.parametrize("order", [("medchron", "drafting"), ("drafting", "medchron")])
def test_a_chronologys_pages_are_charged_to_its_own_matter_whatever_was_asked_first(on, order) -> None:
    broker, db, _o = on
    for lane in order:
        _want(broker, lane, ORTEGA if lane == "medchron" else HARLAN)
    row = _row(db)
    files = [_file(t["id"], n) for n, t in enumerate(row["tasks"], 1)]
    with pytest.raises(Refused):
        _deliver(db, row, files)  # no record of its pages
    _deliver(db, row, files, CHRON)
    (job,) = _rows(db, "medchron_jobs")
    assert (job["matter_id"], job["matter_number"]) == (ORTEGA, NUMBER[ORTEGA])
    assert MedchronLedger(db).debits(ALL_TIME)["pages"] == 5


def test_a_chronology_not_made_charges_nothing_and_two_matters_are_not_one_record(on) -> None:
    broker, db, _o = on
    for lane, matter in (("medchron", HARLAN), ("drafting", HARLAN), ("medchron", ORTEGA)):
        _want(broker, lane, matter)
    row = _row(db)
    one, memo, two = (t["id"] for t in row["tasks"])
    with pytest.raises(Refused, match="chronology_one_only"):
        _deliver(db, row, [_file(one), _file(two, 2)], CHRON)
    _deliver(db, row, [_file(memo)])
    assert MedchronLedger(db).debits(ALL_TIME)["pages"] == 0
    assert _reply(db, row["id"]) == "Here it is."


@pytest.mark.parametrize("ended", ["staged", "closed", "back_with_smd"])
def test_an_ask_too_late_for_its_row_is_smds_once_and_one_already_on_it_is_not(on, ended) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    row = _row(db)
    if ended == "staged":
        handover_settle.stage(db, row["id"], [row["tasks"][0]["id"]])
    else:
        (_answered if ended == "closed" else _over)(db, row["id"])
    for _ in range(2):
        _smds(ASK["list"](broker))
    assert len(_told(db)) == 1 and ASK["memo"](broker)["handed_to_workspace"] is True and len(_told(db)) == 1


def test_a_task_that_joined_after_the_plan_is_never_staged_over(on) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    row = _row(db)
    _claimed(db, row["id"])
    planned = [t["id"] for t in row["tasks"]]
    ASK["list"](broker)
    with pytest.raises(Refused, match="new_task"):
        handover_settle.stage(db, row["id"], planned)
    assert _held(db)[0]["staged_at"] == ""
    assert handover_settle.stage(db, row["id"], [t["id"] for t in _row(db)["tasks"]])["staged"] is True


@pytest.mark.parametrize("given", [None, []])
@pytest.mark.parametrize("asks", [["memo"], ["memo", "list"]])
def test_a_caller_that_names_no_task_stages_the_row(on, asks, given) -> None:
    """A workspace a release behind, and SMD's own tools, keep no plan of tasks."""
    broker, db, _o = on
    for name in asks:
        ASK[name](broker)
    assert handover_settle.stage(db, _row(db)["id"], given)["staged"] is True


def test_a_task_that_joins_as_the_row_is_being_staged_is_still_seen(on, monkeypatch) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    row, real = _row(db), handover_return.read_open

    def then_joined(*a):
        found = real(*a)
        ASK["list"](broker)
        return found

    monkeypatch.setattr(handover_return, "read_open", then_joined)
    with pytest.raises(Refused, match="new_task"):
        handover_settle.stage(db, row["id"], [t["id"] for t in row["tasks"]])


@pytest.mark.parametrize("old", ["list", "memo"])
def test_a_row_written_before_tasks_keeps_its_work_when_one_joins(on, old) -> None:
    broker, db, options = on
    options.clear()
    ASK[old](broker)
    if old == "list":
        _ask(broker, request_text=ASKS["deadlines"])
    before = _row(db)
    kept = json.loads(_held(db)[0]["envelope_json"])
    assert handover.TASKS not in kept
    assert [t["envelope"] for t in before["tasks"]] == [
        b["envelope"] for b in kept.get("submitted", [{"envelope": {}}])
    ]
    options.append(handover.TASKS)
    ASK["memo" if old == "list" else "list"](broker)
    after = _row(db)
    kept_on = after["tasks"][1:] if old == "list" else after["tasks"][:-1]
    assert kept_on == before["tasks"] and len(before["tasks"]) == (2 if old == "list" else 1)
    assert (after["matter_id"], after["envelope"]["lane"]) == (HARLAN, "drafting")


def test_a_row_written_before_tasks_ends_as_it_always_did(on) -> None:
    """Whatever its files name: the workspace that made them may be a release ahead or behind."""
    broker, db, options = on
    options.clear()
    ASK["list"](broker)
    _ask(broker, request_text=ASKS["discovery12"])
    row = _row(db)
    for t in row["tasks"]:
        _record(broker, t["id"], stage="built", matters_total=12)
    assert handover_settle.stage(db, row["id"])["staged"] is True
    _deliver(db, row, [_file(row["tasks"][0]["id"]), _file("another", 2)])
    assert {j["state"] for j in _rows(db, "litigation_jobs")} == {"delivered"} and _told(db) == []
    assert "Not made" not in _reply(db, row["id"])


def test_with_the_option_off_again_a_row_with_tasks_takes_no_more_and_loses_none(on) -> None:
    broker, db, options = on
    ASK["list"](broker)
    options.clear()
    before = _held(db)
    assert ASK["list"](broker)["handed_to_workspace"] is True
    _smds(ASK["memo"](broker))
    _smds(_ask(broker, request_text=ASKS["deadlines"]))
    assert _held(db) == before


@pytest.mark.parametrize("ask", ["list", "memo"])
@pytest.mark.parametrize("named", [0, 1])
def test_an_ask_joins_an_email_handed_over_whole_and_no_finished_work_is_called_not_made(
    on, monkeypatch, ask, named
) -> None:
    """The Worker may name either of the two for a draft; a list's file is its run's own."""
    broker, db, _o = on
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST, handover.NO_REPLY}))
    assert smd_owed.record(db, None, smd_owed.KIND_NO_REPLY, _ref(1), "nothing answered", page=False)
    assert [(t["id"], t["lane"], t["matter_id"]) for t in _row(db)["tasks"]] == [(handover.FIRST_TASK, "", None)]
    ASK[ask](broker)
    row = _row(db)
    assert len(row["tasks"]) == 2
    _deliver(db, row, [_file(row["tasks"][named]["id"])])
    missed = ask == "list" and not named
    assert ("Not made" in _reply(db, row["id"])) is missed and len(_told(db)) == missed


def test_work_for_its_asker_alone_never_joins_another_emails_row(on) -> None:
    broker, db, _o = on
    _want(broker, "drafting", n=2)
    got = job_intake.Asked(ref=_ref(1), sender="", words="", matter_id="", matter_number="", document_class="")
    assert job_intake._add(db, _held(db)[0]["id"], got, {"request_text": "The same memo, and more."})
    _smds(ASK["list"](broker))
    _smds(ASK["papers"](broker))
    assert _want(broker, "demand")["handed_to_workspace"] is True
    assert [t["lane"] for t in _row(db)["tasks"]] == ["drafting", "demand"]


@pytest.mark.parametrize("beside", [True, False])
def test_no_other_email_is_added_to_a_row_holding_work_for_its_asker_alone(on, beside) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    if beside:
        ASK["papers"](broker)
    matter = {"id": HARLAN, "number": NUMBER[HARLAN]}
    got = job_intake.asked({"request_ref": _ref(2), "matter": matter})
    kept = {"lane": "drafting", "matter": matter}
    assert job_intake.attach(db, "drafting", got, kept, lambda _ref: frozenset({"thread"})) is not beside


def test_a_joined_tasks_matter_is_its_own_number_and_never_moves_the_rows(on) -> None:
    broker, db, _o = on
    ASK["memo"](broker)
    ASK["papers"](broker)
    row = _row(db)
    with pytest.raises(Refused, match="operator_matter"):
        handover_settle.set_matter(db, row["id"], lv.LIBRARY, "LIB-1")  # neither ask named it
    assert handover_settle.set_matter(db, row["id"], ORTEGA, NUMBER[ORTEGA])["set"] is True
    after = _row(db)
    assert after["matter_id"] == HARLAN and _held(db)[0]["matter_number"] == NUMBER[HARLAN]
    assert [t["matter_id"] for t in after["tasks"]] == [HARLAN, ORTEGA]


def test_the_rows_own_matter_set_by_the_workspace_is_its_first_tasks(on) -> None:
    broker, db, _o = on
    ASK["papers"](broker)
    ASK["memo"](broker)
    row = _row(db)
    assert row["matter_id"] == "" and row["tasks"][0]["matter_number"] == NUMBER[ORTEGA]
    handover_settle.set_matter(db, row["id"], ORTEGA, NUMBER[ORTEGA])
    after = _row(db)
    assert after["matter_id"] == ORTEGA and [t["matter_id"] for t in after["tasks"]] == [ORTEGA, HARLAN]


def test_a_later_request_finds_what_a_joined_ask_was_given(on) -> None:
    broker, db, _o = on
    ASK["papers"](broker)
    _want(broker, "drafting", ORTEGA)
    row = _row(db)
    _deliver(db, row, [_file(row["tasks"][0]["id"], 1), _file(row["tasks"][1]["id"], 2)])
    _want(broker, "drafting", HARLAN, n=2)
    _want(broker, "drafting", ORTEGA, n=2)
    later = next(r["id"] for r in _held(db) if r["closed_at"] is None)
    assert [f["file_id"] for f in handover_return.read_row(db, later)["delivered"]] == ["F-2"]


@pytest.mark.parametrize(("klass", "found"), [("memo", ["F-2"]), ("mediation_brief", []), ("", ["F-2"])])
def test_a_joined_ask_finds_the_earlier_documents_of_its_own_class(on, klass, found) -> None:
    broker, db, _o = on
    _again(broker, "records", OTHER)
    _again(broker, "drafting", {**BOTH, "document_class": "memo"})
    row = _row(db)
    _deliver(db, row, [_file(row["tasks"][0]["id"], 1), _file(row["tasks"][1]["id"], 2)])
    for lane, named in (("demand", OTHER), ("drafting", {**BOTH, "document_class": klass})):
        sent = {"request_ref": _ref(2), "requested_by": lv.ADMIN, "request_text": "Again.", **named}
        job_intake.hand(broker, f"{lane}_job_submit", {"envelope": sent})
    later = next(r["id"] for r in _held(db) if r["closed_at"] is None)
    assert [f["file_id"] for f in handover_return.read_row(db, later)["delivered"]] == found


def test_every_report_the_workspace_makes_has_its_words() -> None:
    assert set(REPORT_CALLED) == set(REPORTS) - set(ACTS) - {"status"}  # the list itself is the lane's own words


def test_two_lists_are_two_tasks_and_only_the_one_filed_is_counted(on) -> None:
    broker, db, _o = on
    for report in ("status", "deadlines", "status"):
        _ask(broker, request_text=ASKS[report])
    row = _row(db)
    one, two = (t["id"] for t in row["tasks"])
    for t in (one, two):
        _record(broker, t, stage="built", matters_total=12)
    _deliver(db, row, [_file(one)])
    assert _reply(db, row["id"]) == f"Here it is.\n\n{WORKBOOK}\n\nNot made: the deadlines report."
    assert [(j["id"], j["state"]) for j in _rows(db, "litigation_jobs")] == [(one, "delivered"), (two, "failed")]


def test_a_list_first_then_a_draft_is_the_row_a_draft_first_then_a_list_is(on) -> None:
    """The agents read the row's one matter: with the lists' own there, a draft asked for second is never made."""
    broker, db, _o = on

    def memo(n: int) -> None:
        sent = {"request_ref": _ref(n), "requested_by": lv.ADMIN, "request_text": "A memo and the list, please.",
                "matter": {"id": HARLAN, "number": NUMBER[HARLAN]}, "document_class": "memo"}  # fmt: skip
        job_intake.hand(broker, "drafting_job_submit", {"envelope": sent}, {"revise_of": "J-1"})

    _ask(broker, 1)
    _claimed(db, _held(db)[0]["id"])  # the workspace has begun on the list
    memo(1)
    memo(2)
    _ask(broker, 2)
    seen = []
    for held in _held(db):
        row = handover_return.read_row(db, held["id"])
        own = {k: row[k] for k in ("matter_id", "matter_number", "document_class")}
        env = {k: v for k, v in row["envelope"].items() if k != "tasks"}
        seen.append((own, env, [(t["lane"], t["matter_id"]) for t in row["tasks"]]))
    assert seen[0] == seen[1] and seen[0][0] == {
        "matter_id": HARLAN,
        "matter_number": "24-0117",
        "document_class": "memo",
    }


def test_a_draft_that_names_no_matter_leaves_the_lists_matter_to_the_lists(on) -> None:
    broker, db, _o = on
    ASK["list"](broker)
    sent = {"request_ref": _ref(1), "requested_by": lv.ADMIN, "request_text": "And a memo."}
    job_intake.hand(broker, "drafting_job_submit", {"envelope": sent})
    row = _row(db)
    assert (row["matter_id"], row["matter_number"]) == ("", "")
    handover_settle.set_matter(db, row["id"], ORTEGA, NUMBER[ORTEGA])
    assert [t["matter_id"] for t in _row(db)["tasks"]] == [ORTEGA, lv.LIBRARY] and _row(db)["matter_id"] == ORTEGA


@pytest.mark.parametrize("form", handover_settle.QUIETS)
def test_an_ending_with_no_reply_still_tells_smd_of_a_list_that_joined(on, monkeypatch, form) -> None:
    broker, db, _o = on
    monkeypatch.setattr(handover_settle, "quiet_ok", lambda *_a: None)  # the reply that answered: held elsewhere
    ASK["memo"](broker)
    row = _row(db)
    ASK["list"](broker)
    handover_return.deliver(db, None, row["id"], form, [], None)
    (item,) = _told(db)
    assert "Not made: the litigation list." in item["detail"] and "drafting" not in item["detail"]
    assert _reply(db, row["id"]) == ""


@pytest.mark.parametrize("order", list(itertools.permutations(["list", "deadlines", "memo"])))
def test_the_agents_read_the_first_ask_they_make_in_every_order(on, order) -> None:
    broker, db, _o = on
    for name in order:
        _ask(broker, request_text=ASKS["deadlines"]) if name == "deadlines" else ASK[name](broker)
        tasks = _row(db)["tasks"]
        assert handover_tasks.read(tasks) is tasks[0] and _row(db)["matter_id"] == tasks[0]["matter_id"]
    row = _row(db)
    assert (row["matter_id"], row["matter_number"], row["envelope"]["lane"]) == (HARLAN, NUMBER[HARLAN], "drafting")


THIRD = "0a1b2c3d-2222-4333-8444-ddddeeeeffff"
NUMBER[THIRD] = "24-0345"


def _set(db: str, *matters: str) -> list:
    """The matters of the row's tasks after each of the workspace's calls."""
    seen = []
    for m in matters:
        handover_settle.set_matter(db, _held(db)[0]["id"], m, NUMBER[m])
        seen.append({t["lane"]: t["matter_id"] for t in _row(db)["tasks"]})
    return seen


@pytest.mark.parametrize("order", list(itertools.permutations(["drafting", "records", "demand"])))
def test_a_corrected_matter_moves_every_task_that_took_it_and_none_the_ask_named(on, order) -> None:
    """The demand names its matter, the other two none. FALSIFIER: move the first task alone, and the other's work is
    saved on the wrong client's matter."""
    broker, db, _o = on
    for lane in order:
        _again(broker, lane, OTHER if lane == "demand" else {})
    first, second, third = _set(db, ORTEGA, HARLAN, THIRD)
    assert first == {"drafting": ORTEGA, "records": ORTEGA, "demand": ORTEGA}
    assert second == {"drafting": HARLAN, "records": HARLAN, "demand": ORTEGA}
    assert third == {"drafting": THIRD, "records": THIRD, "demand": ORTEGA}  # corrected again
    assert _row(db)["matter_id"] == _row(db)["tasks"][0]["matter_id"]
    handover_settle.stage(db, _held(db)[0]["id"])
    with pytest.raises(Refused, match="staged"):
        _set(db, HARLAN)


@pytest.mark.parametrize("first", ["drafting", "demand"])
def test_a_matter_a_waiting_ask_named_by_number_is_no_correction_of_another(on, first) -> None:
    """The papers' ask gives only a number: looking it up must not move work already on its own matter."""
    broker, db, _o = on
    _again(broker, first, {})
    _set(db, HARLAN)
    _again(broker, "medchron", {})
    _set(db, HARLAN)
    ASK["papers"](broker)
    own = {first: HARLAN, "medchron": HARLAN}
    looked_up, corrected = _set(db, ORTEGA, THIRD)
    assert looked_up == {**own, "records": ORTEGA}
    assert corrected == {first: THIRD, "medchron": THIRD, "records": ORTEGA}  # the number was the ask's own
    assert _row(db)["matter_id"] == THIRD and _held(db)[0]["matter_number"] == NUMBER[THIRD]


def test_a_correction_moves_an_ask_that_joined_a_row_on_its_own_matter(on) -> None:
    broker, db, _o = on
    _again(broker, "drafting", BOTH)
    _again(broker, "records", {})
    assert [s["records"] for s in _set(db, ORTEGA, THIRD, HARLAN)] == [ORTEGA, THIRD, HARLAN]
    assert _row(db)["matter_id"] == HARLAN and _held(db)[0]["matter_number"] == NUMBER[HARLAN]


def _matters(db: str) -> list:
    return [t["matter_id"] for t in _row(db)["tasks"]]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_two_asks_with_no_matter_are_each_set_and_corrected_alone(on, order) -> None:
    """Through the verb, by the field the workspace sends. FALSIFIER: move every task the workspace set."""
    broker, db, _o = on
    _again(broker, "drafting", {})
    _again(broker, "records", {})
    row, want = _row(db), [None, None]
    ids = [t["id"] for t in row["tasks"]]
    for n, matter in [*zip(order, (HARLAN, ORTEGA), strict=True), *zip(order, (THIRD, HARLAN), strict=True)]:
        sent = {"owed_id": row["id"], "id": matter, "number": NUMBER[matter], "task": ids[n]}
        assert handover_settle.verb(broker, "handover_matter", sent, 0, None)["set"] is True
        want[n] = matter
        assert _matters(db) == want and _row(db)["matter_id"] == (want[0] or "")
        assert _held(db)[0]["matter_number"] == NUMBER.get(want[0], "")


@pytest.mark.parametrize("first", ["named", "matterless"])
def test_a_named_tasks_matter_is_never_set_by_its_id(on, first) -> None:
    broker, db, _o = on
    asks = [("drafting", BOTH), ("records", {})]
    for lane, named in asks if first == "named" else asks[::-1]:
        _again(broker, lane, named)
    ASK["papers"](broker)  # by number alone
    row = _row(db)
    by = {(t["lane"], t.get("matter_number")): t["id"] for t in row["tasks"]}
    memo, papers = by["drafting", NUMBER[HARLAN]], by["records", NUMBER[ORTEGA]]

    def one(matter: str, task: str) -> dict:
        return handover_settle.set_matter(db, row["id"], matter, NUMBER[matter], task)

    before = _matters(db)
    for task in (memo, papers):
        with pytest.raises(Refused, match="operator_matter"):
            one(THIRD, task)
    with pytest.raises(Refused, match="unknown_task"):
        one(THIRD, "T-9")
    assert one(HARLAN, memo)["set"] is False and _matters(db) == before
    assert one(THIRD, by["records", None])["set"] is True and one(ORTEGA, papers)["set"] is True
    assert {t["id"]: t["matter_id"] for t in _row(db)["tasks"]} == {
        memo: HARLAN,
        papers: ORTEGA,
        by["records", None]: THIRD,
    }
    with pytest.raises(Refused, match="operator_matter"):
        one(THIRD, papers)
    handover_settle.stage(db, row["id"])
    with pytest.raises(Refused, match="staged"):
        one(HARLAN, by["records", None])


@pytest.mark.parametrize("n", [0, 1])
def test_one_task_is_corrected_to_a_matter_another_still_waits_for(on, n) -> None:
    broker, db, _o = on
    _again(broker, "drafting", {})
    _again(broker, "demand", {})
    _set(db, HARLAN)
    ASK["papers"](broker)
    row = _row(db)
    handover_settle.set_matter(db, row["id"], ORTEGA, NUMBER[ORTEGA], row["tasks"][n]["id"])
    assert _matters(db) == [ORTEGA if n == at else HARLAN for at in (0, 1)] + [None]


@pytest.mark.parametrize("stamp", [handover_settle.WORKSPACE, smd_owed.INFERRED])
@pytest.mark.parametrize("by_id", [True, False])
@pytest.mark.parametrize("named", [BOTH, NUM, {}])
def test_an_ask_that_goes_first_never_takes_the_stamp_of_the_matter_before_it(on, stamp, by_id, named) -> None:
    """The row's matter was the workspace's, or the seat's guess; the ask that goes first has its own, or none yet.
    FALSIFIER: keep the stamp, and the workspace moves a matter the ask itself named."""
    broker, db, _o = on
    ASK["list"](broker)
    held = _held(db)[0]
    env = {**json.loads(held["envelope_json"]), smd_owed.SET_BY: stamp}
    conn = smd_owed._connect(db)
    job_intake._write(conn, held["id"], env)
    conn.commit()
    conn.close()
    _again(broker, "drafting", named)
    row = _row(db)
    assert smd_owed.SET_BY not in row["envelope"] and row["matter_id"] == (HARLAN if named is BOTH else "")
    task = row["tasks"][0]["id"] if by_id else ""

    def put(matter: str) -> dict:
        return handover_settle.set_matter(db, row["id"], matter, NUMBER[matter], task)

    if named:
        with pytest.raises(Refused, match="operator_matter"):
            put(ORTEGA)
        put(HARLAN)
    else:
        assert put(ORTEGA)["set"] is True and put(HARLAN)["set"] is True  # the workspace's own, so it is corrected
    assert _matters(db) == [HARLAN, lv.LIBRARY] and _row(db)["matter_id"] == HARLAN
