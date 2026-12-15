"""The hand-over's return, seat side (``handover_return.py``, ``handover_reply.py``): the row the workspace
reads, the delivery it records, the could-not it ends with, row g, and the one bound reply.

Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from workspace_broker import bound_replies, fixed_wording, handover, handover_reply, handover_return, smd_owed
from workspace_broker.reply_binding import BindingRefused
from workspace_broker.tests.test_reply_binding import ADMIN, GRAPH_ID, FakeMailbox, _broker, _call, _send

SHA = "a" * 64
FILED = [{"file_id": "F-1", "name": "Brief (revised).docx", "bytes": 1200, "sha256": SHA, "revises": "F-0"}]
ANSWER = [{"sentence": "The deposition is set for March 4.", "file_name": "Notice.pdf", "page": 2}]


@pytest.fixture
def switched(monkeypatch):
    def on(*reasons: str) -> None:
        monkeypatch.setattr(handover, "switched_on", lambda: frozenset(reasons))

    return on


@pytest.fixture
def db(tmp_path):
    pages: list[dict] = []

    def append(row: dict) -> str:
        pages.append({"type": row["action_type"], **json.loads(row["metadata"])})
        return f"row{len(pages)}"

    return str(tmp_path / "audit.db"), append, pages


def _open(path: str, append, ref: str = GRAPH_ID, code: str = "prior_filed_by_smd") -> str:
    env = {"request_ref": ref, "document_class": "mediation_brief", "matter": {"number": "900301"}}
    assert smd_owed.owe_drafting(path, append, env, code) is True
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()


def _row(path: str, owed: str) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE id = ?", (owed,)).fetchone())
    finally:
        conn.close()


# -- the words ----------------------------------------------------------------------------------------


def test_a_document_reply_is_one_fixed_sentence_naming_the_files() -> None:
    assert handover_reply.compose("revision", FILED, []) == (
        'The revised document is filed on the matter as a new version of the same file: "Brief (revised).docx".'
    )
    two = [*FILED, {**FILED[0], "name": "Exhibit A.pdf"}]
    assert "documents are filed" in handover_reply.compose("new_document", two, [])


def test_an_answer_is_its_checked_sentences_inside_a_fixed_frame() -> None:
    text = handover_reply.compose("answer", [], ANSWER)
    assert text.startswith(handover_reply.SENTENCES["answer_lead"])
    assert '- The deposition is set for March 4. ("Notice.pdf", page 2)' in text


@pytest.mark.parametrize(
    "sentence",
    ["Could you send the notice?", "We cannot find the notice.", "I'm unable to open it.", "Let me look into that."],
)
def test_an_answer_sentence_that_asks_or_states_a_limit_is_refused(sentence: str) -> None:
    """FALSIFIER: drop _LIMIT and a question or a limit reaches the firm as an answer."""
    with pytest.raises(handover_reply.Unworded):
        handover_reply.compose("answer", [], [{**ANSWER[0], "sentence": sentence}])


def test_an_answer_sentence_without_its_page_or_a_document_reply_with_answer_words_is_refused() -> None:
    with pytest.raises(handover_reply.Unworded):
        handover_reply.compose("answer", [], [{**ANSWER[0], "page": 0}])
    with pytest.raises(handover_reply.Unworded):
        handover_reply.compose("revision", FILED, ANSWER)
    with pytest.raises(handover_reply.Unworded):
        handover_reply.compose("answer", FILED, ANSWER)


# -- the row the workspace reads --------------------------------------------------------------------


def test_the_workspace_reads_an_open_row_with_its_envelope(db, switched) -> None:
    path, append, _ = db
    switched("change_to_filed")
    owed = _open(path, append)
    row = handover_return.read_row(path, owed)
    assert row["reason"] == "change_to_filed" and row["envelope"]["matter"]["number"] == "900301"
    assert row["delivered"] == [] and row["matter_id"] == ""  # the refused envelope named no matter id


def test_a_row_that_is_not_a_hand_over_or_went_back_to_smd_is_refused(db, switched) -> None:
    path, append, _ = db
    owed = _open(path, append)  # switched off: today's path, not a hand-over row
    with pytest.raises(handover_return.Refused, match="no_such_row"):
        handover_return.read_row(path, owed)
    switched("change_to_filed")
    owed = _open(path, append, ref="AAMkOTHERMESSAGE00002=")
    assert handover.end_could_not(path, append, owed, "needs_firm_input") is True
    with pytest.raises(handover_return.Refused, match="not_the_workspaces"):
        handover_return.read_row(path, owed)


# -- the delivery -----------------------------------------------------------------------------------


def test_a_delivery_is_recorded_once_and_closes_the_row(db, switched) -> None:
    """FALSIFIER: drop the closed_at check and a second delivery records twice."""
    path, append, pages = db
    switched("change_to_filed")
    owed = _open(path, append)
    assert handover_return.deliver(path, append, owed, "revision", FILED, []) == {"ok": True, "delivered": True}
    assert _row(path, owed)["closed_why"] == "handover_delivered"
    again = handover_return.deliver(path, append, owed, "revision", FILED, [])
    assert again == {"ok": True, "delivered": False, "code": "already_delivered"}
    assert smd_owed.open_items(path)["owed"] == []


@pytest.mark.parametrize(
    "files",
    [[{**FILED[0], "file_id": ""}], [{**FILED[0], "sha256": "x"}], [{**FILED[0], "bytes": 0}], []],
)
def test_a_delivery_whose_filing_was_not_read_back_is_refused(db, switched, files) -> None:
    path, append, _ = db
    switched("change_to_filed")
    owed = _open(path, append)
    with pytest.raises(handover_return.Refused):
        handover_return.deliver(path, append, owed, "new_document", files, [])
    assert _row(path, owed)["closed_at"] is None


def test_a_delivery_on_a_row_back_with_smd_is_refused(db, switched) -> None:
    path, append, _ = db
    switched("change_to_filed")
    owed = _open(path, append)
    handover.end_could_not(path, append, owed, "outside_the_file")
    with pytest.raises(handover_return.Refused, match="not_the_workspaces"):
        handover_return.deliver(path, append, owed, "revision", FILED, [])


# -- could-not --------------------------------------------------------------------------------------


def test_the_workspace_ends_a_row_could_not_with_a_listed_code_only(db, switched, monkeypatch) -> None:
    path, append, pages = db
    switched("change_to_filed")
    owed = _open(path, append)

    class Broker:
        audit_db_path = path
        ledger = type("L", (), {"append": staticmethod(append)})()

    for bad in ("deadline", "i_saw_a_name", ""):
        assert handover_return.verb(Broker(), "handover_end", {"owed_id": owed, "code": bad}, 0, 0)["ok"] is False
    out = handover_return.verb(Broker(), "handover_end", {"owed_id": owed, "code": "legal_judgment_needed"}, 0, 0)
    assert out == {"ok": True, "ended": True}
    assert _row(path, owed)["taker"] == handover.TAKER_SMD
    assert "could_not:legal_judgment_needed" in pages[-1]["detail"]


# -- row g --------------------------------------------------------------------------------------------


def _stop(path, append, **over) -> bool:
    args = {
        "job_id": "01JAAAAAAAAAAAAAAAAAAAAAAA",
        "kind": "mediation_brief",
        "stop_code": "revise_not_pinned",
        "request_ref": "<CArowg@mail.firm.example>",
        **over,
    }
    return handover_return.open_stop(path, append, **args)


def test_row_g_opens_for_any_workspace_stop_with_job_stopped_on(db, switched) -> None:
    path, append, _ = db
    assert _stop(path, append) is False  # switched off
    switched("job_stopped")
    assert _stop(path, append) is True
    (row,) = smd_owed.open_items(path)["owed"]
    assert (row["kind"], row["reason"], row["refusal_code"]) == (
        "workspace_job_stopped",
        "job_stopped",
        "revise_not_pinned",
    )


@pytest.mark.parametrize(
    "over",
    [
        {"kind": "as_asked"},  # a hand-over never hands over again
        {"request_ref": ""},  # no request found: nothing to hand over, SMD is mailed
        {"stop_code": "stop_requested"},  # a person's stop
        {"stop_code": "stopped_by_smd"},
        {"stop_code": "held_for_smd_discarded"},  # a person's discard
        {"stop_code": "held_for_smd"},  # the review hold a person configured
        {"stop_code": "review_held"},
        {"stop_code": "cost_declined"},  # a client's declined spend
    ],
)
def test_row_g_never_opens_for_the_general_kind_or_the_two_exceptions(db, switched, over) -> None:
    """FALSIFIER: drop the GENERAL_KIND check and an as_asked ending opens another hand-over, looping."""
    path, append, _ = db
    switched("job_stopped")
    assert _stop(path, append, **over) is False
    assert smd_owed.open_items(path)["owed"] == []


#: Each lane's ledger table, built from the ledger's own CREATE_SQL (never a hand-written table).
LEDGERS = {
    "drafting_jobs": ("drafting_ledger", "CREATE_SQL", "id"),
    "medchron_jobs": ("medchron_ledger", "CREATE_SQL", "id"),
    "demand_jobs": ("demand_ledger", "CREATE_SQL", "id"),
    "records_jobs": ("records_ledger", "CREATE_SQL", "job_id"),
    "litigation_jobs": ("litigation_ledger", "CREATE_SQL", "id"),
    "negotiation_jobs": ("negotiation_ledger", "CREATE_JOBS_SQL", "id"),
    "note_jobs": ("note_ledger", "CREATE_SQL", "id"),
}


def _lane_job(path: str, table: str, job: str, ref: str, delivery: str | None = None) -> None:
    """One job row in the lane's real table: its id, request, matter and delivery as given, every other
    required column an invented filler (invented values)."""
    import importlib

    module, attr, key = LEDGERS[table]
    create = getattr(importlib.import_module(f"workspace_broker.{module}"), attr)
    given = {key: job, "request_ref": ref, "matter_number": "900302", "matter_id": "M-ID-2", "state": "held"}
    if delivery is not None:
        given["delivery_json"] = delivery
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(create)
            row: dict[str, object] = {}
            for _cid, name, kind, notnull, default, _pk in conn.execute(f"PRAGMA table_info({table})"):
                if name in given:
                    row[name] = given[name]
                elif notnull and default is None:
                    row[name] = 0 if "INT" in str(kind).upper() else "x"
            cols = ", ".join(row)
            marks = ", ".join("?" for _ in row)
            conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(row.values()))  # noqa: S608 - the table and its columns are the ledger's own
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("table", "matter"),
    [("drafting_jobs", "M-ID-2"), ("medchron_jobs", "M-ID-2"), ("demand_jobs", "M-ID-2"), ("records_jobs", "M-ID-2"),
     ("litigation_jobs", "")],
)  # fmt: skip
def test_row_g_finds_the_request_and_matter_by_the_jobs_own_id_in_any_lane(db, switched, table, matter) -> None:
    """The workspace names only the job: the seat reads its request from whichever lane's ledger holds it, by
    that ledger's own key (records keys on ``job_id``), and the row's matter from the same job. FALSIFIER: look a
    records job up by ``id`` and it is never found (the table has no such column)."""
    path, append, _ = db
    switched("job_stopped")
    job = "01JBBBBBBBBBBBBBBBBBBBBBBB"
    _lane_job(path, table, job, "<CAlane@mail.firm.example>")
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="revise_no_such_number")
    (row,) = smd_owed.open_items(path)["owed"]
    assert (row["request_ref"], row["refusal_code"]) == ("<CAlane@mail.firm.example>", "revise_no_such_number")
    assert handover_return.read_row(path, row["id"])["matter_id"] == matter


@pytest.mark.parametrize("table", ["negotiation_jobs", "note_jobs"])
def test_a_negotiation_watch_or_a_note_hands_over_like_any_job(db, switched, table) -> None:
    """The one rule has no lane exceptions: the agents there check what was already entered or sent."""
    path, append, _ = db
    switched("job_stopped")
    job = "01JNNNNNNNNNNNNNNNNNNNNNNN"
    _lane_job(path, table, job, "<CAneg@mail.firm.example>")
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="work_failed") is True


@pytest.mark.parametrize(
    "code",
    [
        "work_failed",
        "walled_text",
        "revise_form_by_hand",
        "filing_send_unknown",  # a filing that may be on the matter: the agents check first
        "per_job_cap",
        "a_code_never_seen_before",
        "unknown",
    ],
)
def test_row_g_opens_for_any_job_the_operator_did_not_finish(db, switched, code) -> None:
    """The Captain (12-14): if the Operator doesn't know what to do, the workspace and its agents do it.
    FALSIFIER: put a deny-list back and any of these waits for a person."""
    path, append, _ = db
    switched("job_stopped")
    assert _stop(path, append, stop_code=code) is True
    (row,) = smd_owed.open_items(path)["owed"]
    assert (row["taker"], row["refusal_code"]) == ("workspace", code)


def test_a_job_that_already_filed_still_hands_over_for_the_agents_to_check(db, switched) -> None:
    path, append, _ = db
    switched("job_stopped")
    job = "01JCCCCCCCCCCCCCCCCCCCCCCC"
    _lane_job(path, "drafting_jobs", job, "<CAfiled@mail.firm.example>", json.dumps({"files": [{"name": "x"}]}))
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="rule_unmet") is True


def test_row_g_hands_one_request_over_once(db, switched) -> None:
    """No double hand-over: a second held job for the same request finds the row already open (opened, nothing
    new written); once that row ended could-not (paged, SMD's), a later stop is SMD's and mailed, never reopened."""
    path, append, pages = db
    switched("job_stopped")
    assert _stop(path, append) is True
    assert _stop(path, append, job_id="01JDDDDDDDDDDDDDDDDDDDDDDD") is True
    (row,) = smd_owed.open_items(path)["owed"]
    assert handover.end_could_not(path, append, row["id"], "work_not_finished") is True
    assert _stop(path, append, job_id="01JEEEEEEEEEEEEEEEEEEEEEEE") is False
    assert len(smd_owed.open_items(path)["owed"]) == 1
    assert len(pages) == 1  # the could-not's page alone: opening pages nobody


# -- the one bound reply -----------------------------------------------------------------------------


def _delivered(tmp_path: Path, monkeypatch) -> str:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply"}))
    path = str(tmp_path / "audit.db")
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", GRAPH_ID, "looking_into") is True
    conn = sqlite3.connect(path)
    owed = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
    conn.close()
    handover_return.deliver(path, None, owed, "answer", [], ANSWER)
    return owed


def test_a_delivered_hand_over_replies_once_in_code_words_to_the_emails_sender(tmp_path, monkeypatch) -> None:
    owed = _delivered(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "handover_job", "job_id": owed})
    assert bound["bound"] is True and bound["sender"] == ADMIN
    (text,) = bound["fixed_wording"]
    assert text.startswith(handover_reply.SENTENCES["answer_lead"]) and text.endswith("Thanks,")
    _send(broker, {"kind": "handover_job", "job_id": owed})
    assert bound_replies.claimed(broker.audit_db_path, f"handover_job:{owed}:1:delivered")
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), {"kind": "handover_job", "job_id": owed})
    assert len(box.replies()) == 1


def test_a_hand_over_reply_in_other_words_is_refused_and_keeps_its_one_reply(tmp_path, monkeypatch) -> None:
    owed = _delivered(tmp_path, monkeypatch)
    box = FakeMailbox()
    binding = {"kind": "handover_job", "job_id": owed}
    with pytest.raises(BindingRefused):
        _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": "Done."}, session_id="s")
    assert box.replies() == []


def test_an_undelivered_hand_over_has_no_reply(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply"}))
    path = str(tmp_path / "audit.db")
    smd_owed.owe_not_fulfilled(path, lambda r: "row", GRAPH_ID, "looking_into")
    conn = sqlite3.connect(path)
    owed = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
    conn.close()
    out = _call(_broker(tmp_path, FakeMailbox()), "msgraph_reply_bind", {"kind": "handover_job", "job_id": owed})
    assert out["bound"] is False
    assert fixed_wording.render("handover_job", {"state": "running", "text": "x"}) == []


def test_the_broker_sends_a_delivered_hand_overs_reply_in_code_once(tmp_path, monkeypatch) -> None:
    """The seat's command calls ``job_note_send`` right after the delivery: no model, no gateway turn."""
    owed = _delivered(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    send = {"action": "job_note_send", "kind": "handover_job", "job_id": owed}
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "sent"
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "already_sent"
    assert len(box.replies()) == 1


def test_a_hand_over_back_with_smd_is_never_replied_to(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply"}))
    path = str(tmp_path / "audit.db")
    smd_owed.owe_not_fulfilled(path, lambda r: "row", GRAPH_ID, "looking_into")
    conn = sqlite3.connect(path)
    owed = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
    conn.close()
    handover.end_could_not(path, lambda r: "row", owed, "needs_firm_input")
    box = FakeMailbox()
    out = _broker(tmp_path, box).handle(
        {"action": "job_note_send", "kind": "handover_job", "job_id": owed}, peer_pid=1, peer_uid=0
    )
    assert out["outcome"] == "not_owed" and box.replies() == []


def test_each_return_verb_is_root_only_and_answers_through_the_broker(tmp_path, monkeypatch) -> None:
    """The four verbs as the broker's table dispatches them: root answers, the agent is refused."""
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"change_to_filed", "job_stopped"}))
    broker = _broker(tmp_path, FakeMailbox())
    owed = _open(str(broker.audit_db_path), lambda r: "row")
    root = {"peer_pid": 1, "peer_uid": 0}
    assert broker.handle({"action": "handover_row", "owed_id": owed}, **root)["row"]["id"] == owed
    stop = {"action": "handover_stop_open", "job_id": "01JAAAAAAAAAAAAAAAAAAAAAAA", "kind": "legal_memo",
            "stop_code": "revise_not_pinned", "request_ref": "<CAx@mail.firm.example>", "handover": True}  # fmt: skip
    assert broker.handle(stop, **root) == {"ok": True, "opened": True}
    deliver = {"action": "handover_deliver", "owed_id": owed, "form": "revision", "files": FILED, "answer": []}
    assert broker.handle(deliver, **root) == {"ok": True, "delivered": True}
    end = {"action": "handover_end", "owed_id": owed, "code": "outside_the_file"}
    assert broker.handle(end, **root) == {"ok": True, "ended": False}  # delivered: closed, nothing to end
    with pytest.raises(PermissionError):
        broker.handle({"action": "handover_row", "owed_id": owed}, peer_pid=42, peer_uid=1000)


def _with_spend(path: str, job: str, *, cap_cents: int, budget_cents: int, cents: int, month: str) -> None:
    """The stopped job's limits as its lane's reader records them (job_measures), and its spend this month."""
    from workspace_broker import job_measures

    conn = sqlite3.connect(path)
    try:
        with conn:
            job_measures.ensure(conn, "drafting_jobs")
            conn.execute(
                "UPDATE drafting_jobs SET limits_json = ?, cents = ?, created_at = ? WHERE id = ?",
                (
                    json.dumps({"cap_cents": cap_cents, "budget_cents": budget_cents}),
                    cents,
                    f"{month}-03T10:00:00Z",
                    job,
                ),
            )
    finally:
        conn.close()


def test_a_hand_over_row_carries_the_stopped_jobs_lane_caps(db, switched, monkeypatch) -> None:
    """The Captain (12-14): the hand-over runs inside the firm's per-job and monthly caps, read where the lane
    records them. FALSIFIER: send no limits and every hand-over runs on its own $20 alone."""
    from workspace_broker import job_measures

    monkeypatch.setattr(job_measures, "lifted", lambda *a, **k: False)
    path, append, _ = db
    switched("job_stopped")
    job = "01JKKKKKKKKKKKKKKKKKKKKKKK"
    _lane_job(path, "drafting_jobs", job, "<CAcap@mail.firm.example>")
    month = handover_return._iso_utc()[:7]
    _with_spend(path, job, cap_cents=1000, budget_cents=5000, cents=3500, month=month)
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="work_failed")
    (row,) = smd_owed.open_items(path)["owed"]
    got = handover_return.read_row(path, row["id"])["limits"]
    assert got == {"lane": "drafting", "lifted": False, "per_job_cap_usd": 10.0, "month_left_usd": 15.0}


def test_a_lane_at_its_month_cap_leaves_the_hand_over_nothing_to_spend(db, switched, monkeypatch) -> None:
    from workrunner_adapters import handover_job
    from workspace_broker import job_measures

    monkeypatch.setattr(job_measures, "lifted", lambda *a, **k: False)
    path, append, _ = db
    switched("job_stopped")
    job = "01JMMMMMMMMMMMMMMMMMMMMMMM"
    _lane_job(path, "drafting_jobs", job, "<CAmonth@mail.firm.example>")
    _with_spend(path, job, cap_cents=1000, budget_cents=5000, cents=5200, month=handover_return._iso_utc()[:7])
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="work_failed")
    (row,) = smd_owed.open_items(path)["owed"]
    got = handover_return.read_row(path, row["id"])["limits"]
    assert got["month_left_usd"] == 0.0 and handover_job.within_caps(20.0, got) == 0.0


def test_with_the_seats_limits_lifted_the_hand_over_keeps_its_own_cap(db, switched, monkeypatch) -> None:
    """The seat's own setting (customer.yaml ``limits: proceed``) lifts every lane's caps for the firm's jobs:
    the hand-over follows it, and its own cap alone binds."""
    from workrunner_adapters import handover_job
    from workspace_broker import job_measures

    monkeypatch.setattr(job_measures, "lifted", lambda *a, **k: True)
    path, append, _ = db
    switched("job_stopped")
    job = "01JNNNNNNNNNNNNNNNNNNNNNNP"
    _lane_job(path, "drafting_jobs", job, "<CAlift@mail.firm.example>")
    _with_spend(path, job, cap_cents=1000, budget_cents=5000, cents=5200, month=handover_return._iso_utc()[:7])
    assert handover_return.open_stop(path, append, job_id=job, kind="memo", stop_code="work_failed")
    (row,) = smd_owed.open_items(path)["owed"]
    got = handover_return.read_row(path, row["id"])["limits"]
    assert got["lifted"] is True and handover_job.within_caps(20.0, got) == 20.0


class _NoSql:
    def execute(self, *args, **kwargs):  # pragma: no cover - the assertion is that this never runs
        raise AssertionError("SQL ran for a lane not in LIMITS_SQL")


@pytest.mark.parametrize("lane", ["unknown", "drafting_jobs; DROP TABLE smd_owed", ""])
def test_an_unknown_lane_is_refused_before_any_sql(lane) -> None:
    """Every statement is a literal in one fixed mapping; a lane not in it runs no SQL at all."""
    assert handover_return.recorded_limits(_NoSql(), {"drafting_jobs"}, lane, "01JKKKKKKKKKKKKKKKKKKKKKKK") is None  # type: ignore[arg-type]


def test_the_limits_statements_cover_every_lane_by_its_own_key() -> None:
    from workspace_broker import job_lanes

    assert set(handover_return.LIMITS_SQL) == set(job_lanes.JOB_LANES)
    for lane, (table, statement) in handover_return.LIMITS_SQL.items():
        assert table == f"{lane}_jobs"
        key = "job_id" if lane == "records" else "id"
        assert statement.split() == ["SELECT", "limits_json", "FROM", table, "WHERE", key, "=", "?"]
