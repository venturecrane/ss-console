"""A seat put back to this release from the next one reads what that one wrote (docs/plans/product-definition/code-names.md).

Each reader is given one row in this release's names, in the next one's, half in each, and with both on it, and answers
the same, counting it once. What this release writes is held by ``test_seat_stored_names_wait.py``.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
for at in (OPERATOR, OPERATOR / "runners/tasks", OPERATOR / "connectors/_contract", OPERATOR / "hermes-smd-overlay"):
    sys.path.insert(0, str(at))

from records_contract import both_names, review_row  # noqa: E402 - the path is set just above
from shared import handed_cards, heartbeat, review_task, turn_sources  # noqa: E402 - the path is set just above
from tasks import (  # noqa: E402 - the path is set just above
    demand_work_kind,
    drafting_work_kind,
    hand_delivery,
    library_setup_work_kind,
    litigation_work_kind,
    negotiation_work_kind,
    proof_run,
    request_additions,
    resume,
    textcache,
    work_kind_proof,
    workspace_take,
)
from tasks.daemon import Daemon  # noqa: E402 - the path is set just above
from tasks.demand import deliver_by_smd  # noqa: E402 - the path is set just above
from tasks.drafting import exhibit_stage, served  # noqa: E402 - the path is set just above
from tasks.drafting.forms import saved  # noqa: E402 - the path is set just above
from tasks.litigation import finalload, workspace_task  # noqa: E402 - the path is set just above
from tasks.medchron import allowance  # noqa: E402 - the path is set just above
from tasks.negotiation import enter_record  # noqa: E402 - the path is set just above
from workspace_broker import (  # noqa: E402 - the path is set just above
    answered_since,
    bound_replies,
    delivered_wording,
    delivery_proof,
    drafting_ledger,
    drafting_route,
    drafting_waiting,
    handover,
    handover_return,
    handover_settle,
    litigation_handed,
    medchron_take,
    note_filed,
    note_hand_filing,
    rule_reach_said,
    owed_rows,
    smd_owed,
    task_intake,
)

TASK, OTHER = "01J" + "0" * 22 + "A", "01J" + "0" * 22 + "B"
SHA = "a" * 64
_NEW_FIELD = {known: new for new, known in (both_names.FIELDS | both_names.FILE_FIELDS).items()}
_NEW_WORD = {known: new for new, known in both_names.WORDS.items()}


def _word(value: Any) -> Any:
    head, colon, rest = value.partition(":") if isinstance(value, str) else ("", "", "")
    return _NEW_WORD[head] + colon + rest if head in _NEW_WORD else value


def _next(said: Any) -> Any:
    if isinstance(said, list):
        return [_next(v) for v in said]
    if isinstance(said, dict):
        return {_NEW_FIELD.get(k, k): _next(v) for k, v in said.items()}
    return _word(said)


def _half(said: Any) -> Any:
    """Every other renamed key in the next release's name, the first of them included."""
    renamed = [k for k in said if k in _NEW_FIELD]
    return {(_NEW_FIELD[k] if k in renamed[::2] else k): v for k, v in said.items()}


#: How one row may be spelled. A row holding both names is one row.
HOW: dict[str, Callable[[Any], Any]] = {
    "this": lambda said: said,
    "next": _next,
    "half": _half,
    "both": lambda said: {**said, **_next(said)},
}
spelled = pytest.mark.parametrize("how", HOW.values(), ids=HOW)


@pytest.fixture
def db(tmp_path: Path) -> str:
    """The seat's audit database with the indexes its migrations make, and one drafting task SMD stopped."""
    path = str(tmp_path / "audit.db")
    drafting_ledger.DraftingLedger(path)
    conn = smd_owed._connect(path)
    conn.executescript(
        "CREATE TABLE audit_log (id TEXT PRIMARY KEY, ts TEXT, action_type TEXT, metadata TEXT);"
        "CREATE INDEX idx_audit_ts ON audit_log(ts);"
        "CREATE INDEX idx_audit_action_type ON audit_log(action_type, ts);"
    )
    _insert(
        conn, "drafting_tasks", id=TASK, created_at="2026-12-01T00:00:00Z", updated_at="x", state="failed",
        reason="stopped_by_smd: x", request_ref="<r@example.com>", document_class="demand", matter_id="m-1",
    )  # fmt: skip
    conn.commit()
    conn.close()
    bound_replies._connect(path).close()
    return path


def _insert(conn: sqlite3.Connection, table: str, **row: Any) -> None:
    """The row, with something in every other column that must hold a value."""
    for _, name, kind, required, default, key in conn.execute(f"PRAGMA table_info({table})").fetchall():
        if required and default is None and not key:
            row.setdefault(name, 0 if "INT" in kind or "REAL" in kind else "")
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))  # noqa: S608 - this file's own names


def entry(db: str, action: str, said: Any, ts: str = "2026-12-02T00:00:00Z") -> None:
    with sqlite3.connect(db) as conn:
        n = conn.execute("SELECT count(*) FROM audit_log").fetchone()[0]
        conn.execute("INSERT INTO audit_log VALUES (?, ?, ?, ?)", (f"e{n}", ts, action, json.dumps(said)))


PROVEN = {
    "lane": "drafting",
    "job_id": TASK,
    "files": [{"file_id": "f1", "sha256": SHA, "size": 1}],
}
HELD = {"wake_kind": "drafting_job", "wake_job_id": TASK}
BOUND = {"job_id": TASK, "graph_message_id": "g1", "lane": "drafting"}


def _rows(db: str, sql: str, *args: Any) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        return [tuple(r) for r in conn.execute(sql, args)]


def _ledger(db: str) -> Any:
    def connect() -> sqlite3.Connection:
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        return conn

    return SimpleNamespace(_connect=connect)


def _proof_events(db: str) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        found = heartbeat._proof_events(conn, "2026-01-01T00:00:00", "2027-01-01T00:00:00")
    return [(e["tool"], e["code"]) for e in found]


#: Each query over the Record: the entry's type, the entry, what is asked, and the answer.
QUERIES: dict[str, tuple[str, dict[str, Any], Callable[[str], Any], Any]] = {
    "a reply held in a task's own wake": (
        "REPLY_HELD",
        HELD,
        lambda db: delivery_proof.holds_for(db, "drafting_job", TASK, "2026-12-01T00:00:00Z"),
        1,
    ),
    "a failed task SMD filed by hand": (
        "DELIVERY_PROVEN",
        PROVEN,
        lambda db: drafting_route._smd_filed(_ledger(db), {"id": TASK, "reason": ""}),
        True,
    ),
    "a task's files as they were proven": (
        "DELIVERY_PROVEN",
        PROVEN,
        lambda db: len(_rows(db, drafting_ledger.PROVEN_SQL, TASK)),
        1,
    ),
    "a filed paper on the Record": (
        "DELIVERY_PROVEN",
        PROVEN,
        lambda db: _rows(db, note_filed._PROVEN_SQL),
        [("drafting", TASK, SHA)],
    ),
    "a stopped task whose hand filing is recorded": (
        "DELIVERY_PROVEN",
        PROVEN,
        note_hand_filing._unsettled,
        [],
    ),
    "a chronology the workspace gave back": (
        medchron_take.RELEASED_AUDIT_TYPE,
        {"job_id": TASK, "lane": "medchron"},
        lambda db: medchron_take.WorkspaceRelease.was_released(_ledger(db), TASK),
        True,
    ),
    "a reply bound to an email": (
        "REPLY_BINDING",
        BOUND,
        lambda db: _rows(db, review_task._BOUND_SQL, "g1"),
        [(TASK,)],
    ),
    "a delivery that was not proven": (
        "DELIVERY_PROOF_FAILED",
        {"lane": "drafting", "job_id": TASK, "code": "job_stopped"},
        _proof_events,
        [("drafting_job", "proof:job_stopped")],
    ),
}
asked = pytest.mark.parametrize(("action", "said", "ask", "answer"), QUERIES.values(), ids=QUERIES)


@spelled
@asked
def test_each_query_finds_an_entry_in_every_spelling_once(db, how, action, said, ask, answer) -> None:
    before = ask(db)
    entry(db, action, how(said))
    assert ask(db) == answer != before


@asked
def test_no_query_takes_the_runtimes_own_task_id_for_ours(db, action, said, ask, answer) -> None:
    key = "wake_job_id" if "wake_job_id" in said else "job_id"
    before = ask(db)
    theirs = {("task_id" if k == key else k): ("run-77" if k == key else v) for k, v in said.items()}
    if ask is _proof_events:  # it lists every failure, whoever's id is on it
        return
    if key == "job_id" and isinstance(answer, list) and answer and len(answer[0]) == 3:
        answer_now = [("drafting", None, SHA)]
    else:
        answer_now = before
    entry(db, action, theirs)
    assert ask(db) == answer_now


@asked
def test_each_query_reads_the_table_the_way_it_did(db, action, said, ask, answer, monkeypatch) -> None:
    """The Record holds years of entries: hearing two names must not cost an index."""
    entry(db, action, said)
    ran: list[str] = []
    real = sqlite3.connect

    def traced(*args: Any, **kw: Any) -> sqlite3.Connection:
        conn = real(*args, **kw)
        conn.set_trace_callback(ran.append)
        return conn

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", traced)
        ask(db)
    ours = [sql for sql in ran if "audit_log" in sql and "ifnull(json_extract" in sql]
    assert ours
    for sql in ours:
        before = sql
        for known in both_names.FIELDS.values():
            for column in ("metadata", "a.metadata"):
                before = before.replace(both_names.sql(known, column), f"json_extract({column},'$.{known}')")
        assert "ifnull(json_extract" not in before
        plan = [r[3] for r in _rows(db, f"EXPLAIN QUERY PLAN {sql}")]
        assert plan == [r[3] for r in _rows(db, f"EXPLAIN QUERY PLAN {before}")]
        assert any("idx_audit_action_type (action_type=?" in step for step in plan), plan


# ---- the broker's rows ----------------------------------------------------------------------


@spelled
def test_a_replys_key_is_claimed_once_in_either_spelling(db, how) -> None:
    key = f"drafting_job:{TASK}:1:delivered"
    stored = how({"kind": key}).get("kind")
    with sqlite3.connect(db) as conn:
        _insert(
            conn, "bound_replies", binding_key=stored, graph_message_id="g", internet_message_id="<i>",
            claimed_at="t", outcome="sent", located=1,
        )  # fmt: skip
    assert bound_replies.claimed(db, key)
    assert not bound_replies.claim(db, key, "g2", "<i2>", "s")
    assert bound_replies.settled(db, key) == ("sent", True)
    assert [r["key"] for r in delivery_proof.reply_rows(db, "drafting_job", TASK)] == [key]
    bound_replies.settle(db, key, "unknown")
    assert bound_replies.outcome(db, key) == "unknown"
    bound_replies.release(db, key)
    assert not bound_replies.claimed(db, key)


@pytest.mark.parametrize("key", [f"handover_job:{OTHER}:1", f"handed_task:{OTHER}:1"])
def test_a_request_answered_with_no_reply_is_known(db, key) -> None:
    with sqlite3.connect(db) as conn:
        _insert(conn, "smd_owed", id=OTHER, created_at="t", kind="x", request_ref="<i>", reason="no_reply")
        _insert(conn, "bound_replies", binding_key=key, graph_message_id="g", internet_message_id="<i>", claimed_at="t")
    assert bound_replies.no_reply_handed_answered(db, "<i>")


ENVELOPE = {"job_id": TASK, "lane": "drafting", "revise": {"prior_job_id": OTHER}}


@spelled
def test_a_handed_rows_envelope_is_read(how) -> None:
    raw = json.dumps(how(ENVELOPE))
    for read in (handover_return._envelope, task_intake._json, handed_cards._envelope):
        assert read(raw) == ENVELOPE, read
    assert owed_rows.ended_task(raw) == TASK
    assert delivered_wording.obj({"delivery_json": raw}, "delivery_json") == ENVELOPE


@pytest.mark.parametrize("why", ["handover_delivered", "handed_delivered"])
def test_a_delivery_whose_reply_has_not_gone_is_not_finished(why) -> None:
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE smd_owed (id, request_ref, request_graph_id, closed_at, closed_why)")
        conn.execute("CREATE TABLE handover_deliveries (owed_id, text, reply_sent_at)")
        conn.execute("INSERT INTO smd_owed VALUES ('a', '<a>', 'g', '2999-01-01T00:00:00Z', ?)", (why,))
        conn.execute("INSERT INTO handover_deliveries VALUES ('a', '', NULL)")
        assert owed_rows.finished(conn) == {}
        conn.execute("UPDATE handover_deliveries SET reply_sent_at = 't'")
        assert owed_rows.finished(conn) == dict.fromkeys(("<a>", "g"), "2999-01-01T00:00:00Z")


@pytest.mark.parametrize("word", ["drafting_job_stopped", "drafting_task_stopped"])
def test_an_owed_items_page_says_one_kind(word) -> None:
    row = smd_owed.alert_row(word, OTHER, "<r>", "d")
    assert row == smd_owed.alert_row("drafting_job_stopped", OTHER, "<r>", "d")


@spelled
def test_the_requests_own_reply_is_not_an_answer_since(how) -> None:
    said = {
        "verb": answered_since.BOUND_VERB,
        "outcome": "sent",
        "in_reply_to": "<r>",
        "reply_binding": f"{answered_since.OWN_KIND}:{TASK}:1",
    }
    row = {"id": TASK, "conversation_id": "", "request_ref": "<r>", "envelope_json": "{}"}
    assert not answered_since.answer("CONFIRM_SEND_DISPATCHED", how(said), row, frozenset({"<r>"}))


@pytest.mark.parametrize("how", [HOW["this"], HOW["next"]], ids=["this", "next"])
def test_a_request_card_says_the_same_of_a_handed_row(db, how) -> None:
    said = how({"kind": "drafting_job_stopped", "reason": "job_stopped", "closed_why": "handover_delivered"})
    now = dt.datetime(2026, 12, 2, tzinfo=dt.timezone.utc)
    with sqlite3.connect(db) as conn:
        _insert(
            conn, "smd_owed", id=OTHER, created_at="2026-12-01T00:00:00Z", request_ref="<r>", envelope_json="{}", **said
        )
        (row,) = handed_cards.rows(conn, now)
    assert (row["work_kind"], row["reason"], row["why"]) == ("drafting", "job_stopped", "handover_delivered")


@spelled
def test_a_change_that_waited_is_submitted_in_this_releases_names(db, how) -> None:
    ledger = _ledger(db)
    with sqlite3.connect(db) as conn:
        drafting_waiting.ensure(conn)
        _insert(
            conn, "drafting_waiting", id=OTHER, created_at="t", after_job_id=TASK, request_ref="<r>",
            document_class="demand", envelope_json=json.dumps(how(ENVELOPE)),
        )  # fmt: skip
    sent: list[Any] = []

    def submit(env: dict[str, Any], prior: str) -> dict[str, Any]:
        sent.append((env, prior))
        return {"accepted": True, "job_id": OTHER}

    ended = {"id": TASK, "state": "delivered"}
    assert drafting_waiting.release(ledger, ended, submit, lambda *a: True, lambda *a: True) == ["started"]
    assert sent == [(ENVELOPE, TASK)]


@spelled
def test_a_list_asked_for_on_a_handed_row_is_found(db, how) -> None:
    kept = {"list": "status", "lane": "litigation"}
    block = {"lane": "litigation", "id": OTHER, "matter_id": None, "envelope": how(kept)}
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert(
            conn, "smd_owed", id=TASK, created_at="t", kind="x", request_ref="<r>", reason="x",
            taker=handover.TAKER_WORKSPACE, envelope_json=json.dumps({"tasks": [block]}),
        )  # fmt: skip
        assert litigation_handed.asked(conn, OTHER) == ("t", kept)


@pytest.mark.parametrize("how", [HOW["this"], HOW["next"]], ids=["this", "next"])
def test_a_request_that_asked_for_nothing_held_no_work(db, how, monkeypatch) -> None:
    ended = handover_settle.closed_why(handover_settle.nothing_asked.FORM)
    row = {
        "kind": "x",
        "reason": "x",
        "created_at": "t",
        "conversation_id": "c1",
        "envelope_json": '{"lane": "demand"}',
    }
    with sqlite3.connect(db) as conn:
        _insert(conn, "smd_owed", id=OTHER, request_ref="<n>", **how({"closed_why": ended}), **row)
        _insert(
            conn,
            "smd_owed",
            id=TASK,
            request_ref="<r>",
            closed_why=None,
            **{**row, "envelope_json": '{"lane": "drafting"}'},
        )
    monkeypatch.setattr(rule_reach_said.msgraph_lookup, "conversation_ids", lambda *a: {"c1"})
    broker = SimpleNamespace(msgraph=object(), audit_db_path=db)
    assert [row["id"] for row, _own in rule_reach_said._thread(broker, "<q>")] == [TASK]


# ---- the reply plugin -----------------------------------------------------------------------


@pytest.mark.parametrize("word", ["job", "task"])
def test_a_wake_names_its_task(word) -> None:
    assert turn_sources.WAKE_TASK.search(f"DELIVER: drafting {word} {TASK} is ready").groups() == ("drafting", TASK)


@spelled
def test_a_held_reply_names_its_task_and_keeps_its_digest(how) -> None:
    held = how({"kind": "drafting_job", "job_id": TASK})
    row = {"message_id": "m", "job": held}
    digest = review_row.digest(row)
    assert review_row.row_task(row) == {"kind": "drafting_job", "job_id": TASK}
    assert (row["job"], review_row.digest(row)) == (held, digest)


# ---- the runner -----------------------------------------------------------------------------


def _write(path: Path, said: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(said), encoding="utf-8")
    return path


def _work_kind(tmp_path: Path) -> Any:
    return SimpleNamespace(
        WORK_KIND="drafting", run_dir=tmp_path, queue=tmp_path / "queue", task_dir=lambda i: tmp_path / "jobs" / i
    )


@spelled
def test_a_queued_request_and_a_tasks_state_are_read(tmp_path, how) -> None:
    d = _work_kind(tmp_path)
    _write(d.queue / f"{TASK}.json", how(ENVELOPE))
    assert workspace_take.envelope(d, TASK) == workspace_task._dry_envelope(d, TASK) == ENVELOPE
    _write(d.task_dir(TASK) / "daemon.json", how({"state": "x", "lane_key": "drafting/demand"}))
    assert Daemon._daemon_state(d, TASK) == {"state": "x", "lane_key": "drafting/demand"}


@spelled
def test_a_hold_a_proof_and_a_release_are_read(tmp_path, how) -> None:
    said = {"job_id": TASK, "lane": "drafting"}
    _write(tmp_path / work_kind_proof.HOLDS_DIR / f"{TASK}.json", how(said))
    assert work_kind_proof.holds(tmp_path) == [said]
    _write(tmp_path / proof_run.PROOFS_DIR / "drafting" / "a1" / proof_run.RESULT, how(said))
    assert [r["job_id"] for r in proof_run.results(tmp_path)] == [TASK]
    _write(tmp_path / drafting_work_kind.RELEASES, how({"job_id": TASK, "at": 1}))
    assert drafting_work_kind.releases(tmp_path) == [TASK]


@spelled
def test_every_kind_of_work_reads_its_saved_request(tmp_path, how) -> None:
    said = {**ENVELOPE, "requested_by": "a@example.com", "request_ref": "<r>"}
    d = _work_kind(tmp_path)
    _write(d.task_dir(TASK) / "envelope.json", how(said))
    assert litigation_work_kind.LitigationWorkKind._envelope(d, TASK) == said
    for read in (deliver_by_smd._envelope, allowance._envelope, library_setup_work_kind.envelope):
        assert read(d, TASK) == said, read

    d.customer_slug = "a-seat"
    d._seed_from_superseded = d._chown_child = lambda *a: None
    d.broker = SimpleNamespace(
        month_state=lambda _i: (0, 1),
        month_cents=lambda _i: 0,
        status=lambda _i: {"state": "failed"},
        _request=lambda _q: {"replies": []},
    )
    for kind in (demand_work_kind.DemandWorkKind, negotiation_work_kind.NegotiationWorkKind):
        kind._write_job(d, TASK)
        written = json.loads((d.task_dir(TASK) / "job.json").read_text(encoding="utf-8"))
        assert {k: written.get(k) for k in said} == said
        assert not set(written) & set(both_names.FIELDS), written

    d._daemon_state = lambda _i: {"state": "failed"}
    got = hand_delivery.check_task(
        d, TASK, noun="x", recordable=("failed",), resumable_daemon=(), refused_why="", reply_kind="x",
        requester_keys=("requested_by", "request_ref"),
    )  # fmt: skip
    assert got[2] == said


@spelled
def test_a_queued_step_names_its_task(tmp_path, how, monkeypatch) -> None:
    d = _work_kind(tmp_path)
    d._daemon_state = lambda _i: {}
    _write(d.task_dir(TASK) / "envelope.json", ENVELOPE)
    _write(d.queue / f"{resume.MARKER_PREFIX}1.json", how({"job_id": TASK}))
    monkeypatch.setattr(resume, "_requeue", lambda _d, _i, _e, _s, _r, marker: marker.unlink())
    assert resume.take_requests(d) == [TASK]

    _write(d.queue / f"{request_additions.MARKER_PREFIX}1.json", how({"job_id": TASK, "key": "k"}))
    answered: list[str] = []
    monkeypatch.setattr(request_additions, "answer", lambda _d, req: answered.append(req["job_id"]) or {})
    request_additions.take(d)
    assert answered == [TASK]


@pytest.mark.parametrize("name", workspace_take.HOLD_NAMES)
def test_a_release_puts_the_hold_back_under_either_name(tmp_path, name, monkeypatch) -> None:
    d = _work_kind(tmp_path)
    d.queue.mkdir()
    d.broker = SimpleNamespace(record=lambda *a: None)
    _write(d.task_dir(TASK) / name, {"key": "drafting/demand"})
    (tmp_path / work_kind_proof.HOLDS_DIR).mkdir()
    st = {"state": workspace_take.STATE, "lane_key": "drafting/demand"}
    d._daemon_state = lambda _i: st
    monkeypatch.setattr(workspace_take, "row_of", lambda *a: {"state": "running", "reason": "workrunner: x"})
    monkeypatch.setattr(workspace_take, "mine", lambda *a: ({"state": "running", "reason": "workrunner: x"}, st))
    monkeypatch.setattr(workspace_take, "keep_only", lambda *a: None)
    b = SimpleNamespace(waiting="submitted", held_by=lambda _st: None)
    got = workspace_take._release(d, TASK, by="workrunner", b=b)
    assert got["waiting"].endswith("drafting/demand")
    assert work_kind_proof._hold_path(d, TASK).is_file()


SET = {"set_type": "special_interrogatories", "set_number": 1, "propounding_party": "A", "responding_party": "B"}


@spelled
def test_a_tasks_saved_files_are_read(tmp_path, how) -> None:
    fields = {**SET, "request_count": 1, "request_text": "1. x", "drafted_by": "operator", "prior_job": TASK}
    _write(tmp_path / served.PLAN, {"sets": [how(fields)]})
    assert [s.prior_job for s in served.frozen(tmp_path, tmp_path)] == [TASK]
    assert saved._served_of(tmp_path) == {"served": [fields]}

    _write(tmp_path / saved.STORE / "kept.json", how({"job_id": TASK}))
    assert saved.purge(tmp_path, job=TASK) == ["kept.json"]

    _write(tmp_path / "meta.json", how({"job_id": TASK, "at": "t"}))
    assert textcache._read(tmp_path / "meta.json") == {"job_id": TASK, "at": "t"}

    _write(tmp_path / "job.json", how({"job_id": TASK}))
    assert finalload._task_id(tmp_path / "data" / "final.json") == TASK


@spelled
def test_the_price_a_tasks_exhibits_were_approved_under_is_kept(tmp_path, how, monkeypatch) -> None:
    _write(tmp_path / exhibit_stage.PRICE, how({exhibit_stage.CAP_FIELD: 7.5}))
    caps: list[float] = []
    monkeypatch.setattr(exhibit_stage, "use_cap", lambda _run, cap: caps.append(cap))
    exhibit_stage.resume_cap(SimpleNamespace(data=tmp_path))
    assert caps == [7.5]


@spelled
def test_a_record_of_offers_names_its_task(how) -> None:
    said = {"job": TASK, "seen": "a" * 16, "cents": 0, "asks": "", "documents": []}
    assert enter_record.parse(how(said), TASK, {})["seen"] == "a" * 16
