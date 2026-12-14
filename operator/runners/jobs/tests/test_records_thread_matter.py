"""A reply on a thread the Operator wrote in carries that thread's matter (``jobs.records.thread``).

WHY (the $0 proof, 2026-12-10). An attorney replied to the Operator's own email about a matter; the matter
number was only in the quoted Operator message. The seat cut the quote (rightly: quoted words are never the
request's own) and answered "your request names no matter", though the thread itself said which matter.

The thread is read from the seat's own stores, never from text: the request index (each request's thread)
and the lane ledgers (each job's matter). A thread bound to two matters holds; a forward from outside, or a
fresh email, binds nothing. Made-up matters, addresses and words only (``records_ws_kit``).
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from records_ws_kit import CLIENT, M1, NUMBER, Seat, pdf

from jobs.records import plan_by_workspace as pbw, thread as thread_mod
from jobs.workspace_plan import REFUSED

THREAD = "AAQkConversationOperatorThread0001"
OUTSIDE = "AAQkConversationOutsideForward0002"
FRESH = "AAQkConversationFreshEmail000003"
EARLIER = "AAMkGraphEarlierRequest000000001"
EARLIER_RFC = "<earlier-0001@example-firm.test>"
NOW = "AAMkGraphThisRequest0000000000002"
OTHER = "24-0999"

#: What the Operator wrote earlier, quoted under the attorney's reply. Its matter number is quoted text.
QUOTED_OPERATOR = (
    "Thanks. Please also send the police report.\n\n"
    "On Mon, Dec 7, 2026 at 9:02 AM Operator <operator@example-firm.test> wrote:\n"
    f"> Matter {NUMBER}, client {CLIENT}.\n> Attached: Intake Form.pdf\n"
)
#: An outside email forwarded in: the number is in what someone outside wrote.
FORWARDED = (
    "Can you send me what we have on this one?\n\n"
    "---------- Forwarded message ---------\n"
    "From: adjuster@outside-carrier.test\n"
    f"Re: your client, matter {NUMBER}, please send the police report.\n"
)


def _seat(tmp_path, monkeypatch) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.file(1, "Police Report.pdf", pdf(3))
    monkeypatch.setenv(thread_mod.AUDIT_DB_ENV, str(tmp_path / "audit.db"))
    monkeypatch.setenv(thread_mod.REQUEST_INDEX_ENV, str(tmp_path / "requests.db"))
    conn = sqlite3.connect(tmp_path / "requests.db")
    conn.executescript(
        "CREATE TABLE requests (vendor_message_id TEXT PRIMARY KEY, internet_message_id TEXT, "
        "received_at REAL NOT NULL, opening_at REAL, thread_ref TEXT);"
        "CREATE TABLE replies (sent_message_id TEXT PRIMARY KEY, in_reply_to TEXT, sent_at REAL NOT NULL);"
    )
    conn.commit()
    conn.close()
    return seat


def _request(tmp_path, graph_id: str, thread: str, rfc: str = "", replied: bool = False) -> None:
    """A request email the index saw, in ``thread``; ``replied``: the Operator answered it in the thread."""
    conn = sqlite3.connect(tmp_path / "requests.db")
    conn.execute(
        "INSERT INTO requests (vendor_message_id, internet_message_id, received_at, thread_ref) VALUES (?,?,?,?)",
        (graph_id, rfc, 1.0, thread),
    )
    if replied:
        conn.execute(
            "INSERT INTO replies (sent_message_id, in_reply_to, sent_at) VALUES (?,?,?)",
            (f"sent-{graph_id}", graph_id, 2.0),
        )
    conn.commit()
    conn.close()


def _drafting_delivered(tmp_path, request_ref: str, matter_number: str) -> None:
    """A drafting job the Operator delivered for ``request_ref`` on ``matter_number``."""
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS drafting_jobs (id TEXT PRIMARY KEY, request_ref TEXT, state TEXT, "
        "matter_number TEXT)"
    )
    conn.execute("INSERT INTO drafting_jobs VALUES (?,?,?,?)", (f"d-{request_ref}", request_ref, "delivered",
                                                                matter_number))  # fmt: skip
    conn.commit()
    conn.close()


def _plan(seat: Seat, job: str, capsys) -> tuple[int, dict]:
    code = pbw.workspace_plan.run(seat.lane, job, pbw.READER, by="workrunner")
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _operator_wrote_on(seat: Seat, tmp_path, matter: str = NUMBER) -> None:
    """An earlier records request in THREAD, on ``matter``, that the Operator answered in the thread."""
    _request(tmp_path, EARLIER, THREAD, EARLIER_RFC, replied=True)
    seat.submit(f"Matter {matter}: the intake form please.", ref=EARLIER, internet_message_id=EARLIER_RFC,
                matter_id=matter)  # fmt: skip


def test_a_reply_on_the_operators_thread_with_the_matter_only_in_the_quote_takes_the_threads_matter(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    _operator_wrote_on(seat, tmp_path)
    _request(tmp_path, NOW, THREAD)
    job = seat.submit(QUOTED_OPERATOR, ref=NOW, subject="RE: Records")
    code, plan = _plan(seat, job, capsys)
    assert code == 0, plan
    assert plan["matter"] == {"id": M1, "number": NUMBER, "client": CLIENT, "from": "thread"}
    assert "whole" not in plan and [r["name"] for r in plan["index"]] == ["Police Report.pdf"]


def test_the_thread_is_read_from_the_records_ledger_when_the_index_never_saw_the_request(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _operator_wrote_on(seat, tmp_path)
    job = seat.submit(QUOTED_OPERATOR, ref=NOW, subject="RE: Records")
    seat.ledger.note_delivery(job, {"conversation_id": THREAD})  # read by the broker at submit
    code, plan = _plan(seat, job, capsys)
    assert code == 0 and plan["matter"]["id"] == M1 and plan["matter"]["from"] == "thread"


def test_a_forwarded_outside_email_quoting_a_matter_number_names_no_matter(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _operator_wrote_on(seat, tmp_path)  # the Operator did write on that matter, in ANOTHER thread
    _request(tmp_path, NOW, OUTSIDE)
    job = seat.submit(FORWARDED, ref=NOW, subject="FYI")
    code, plan = _plan(seat, job, capsys)
    assert code == 0 and plan["whole"] == "no_matter" and plan["matter"] is None


def test_a_thread_bound_to_two_matters_holds_and_never_guesses(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _operator_wrote_on(seat, tmp_path)
    second = "AAMkGraphSecondRequest00000000003"
    _request(tmp_path, second, THREAD, "<second-0003@example-firm.test>")
    _drafting_delivered(tmp_path, "<second-0003@example-firm.test>", OTHER)
    _request(tmp_path, NOW, THREAD)
    job = seat.submit(QUOTED_OPERATOR, ref=NOW, subject="RE: Records")
    code, out = _plan(seat, job, capsys)
    assert code == REFUSED, out
    # Its own code, and no matter number crosses to the workspace (``workspace_plan.refusal_line``).
    assert out["code"] == "thread_many_matters" and NUMBER not in json.dumps(out) and OTHER not in json.dumps(out)


def test_a_request_in_the_thread_the_operator_never_answered_binds_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _request(tmp_path, EARLIER, THREAD, EARLIER_RFC, replied=False)
    seat.submit(f"Matter {NUMBER}: the intake form please.", ref=EARLIER, internet_message_id=EARLIER_RFC,
                matter_id=NUMBER)  # fmt: skip
    _request(tmp_path, NOW, THREAD)
    job = seat.submit(QUOTED_OPERATOR, ref=NOW, subject="RE: Records")
    code, plan = _plan(seat, job, capsys)
    assert code == 0 and plan["whole"] == "no_matter"


@pytest.mark.parametrize("indexed", [True, False], ids=["indexed", "never-indexed"])
def test_a_fresh_email_naming_no_matter_still_answers_no_matter(tmp_path, monkeypatch, capsys, indexed):
    seat = _seat(tmp_path, monkeypatch)
    _operator_wrote_on(seat, tmp_path)
    if indexed:
        _request(tmp_path, NOW, FRESH)
    job = seat.submit("Please send the police report.", ref=NOW, subject="Records", matter_id=NUMBER)
    code, plan = _plan(seat, job, capsys)
    assert code == 0 and plan["whole"] == "no_matter" and plan["matter"] is None
