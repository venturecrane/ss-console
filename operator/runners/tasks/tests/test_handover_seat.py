"""Root's half of a hand-over on the seat (``tasks/handover_seat.py``): each subcommand is one broker verb,
and a delivery always asks the broker to send its one reply in code. Every value is invented."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tasks import handover_seat, wording_rules_store

OWED = "01JHANDOVER000000000000000"


def _broker(answers: dict[str, dict]):
    calls: list[dict] = []

    def request(payload: dict) -> dict:
        calls.append(payload)
        return answers.get(payload["action"], {"ok": True})

    return request, calls


def test_a_delivery_is_recorded_then_its_reply_sent_by_the_broker(tmp_path) -> None:
    """FALSIFIER: drop the task_note_send call and the firm is never told."""
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "files": [], "answer": [{"x": 1}]}))
    request, calls = _broker(
        {"handed_deliver": {"ok": True, "delivered": True}, "task_note_send": {"ok": True, "outcome": "sent"}}
    )
    out = handover_seat.run(["deliver", str(path)], request)
    assert out == {"ok": True, "delivered": True, "already": False, "reply": "sent"}
    assert [c["action"] for c in calls] == ["handed_deliver", "task_note_send"]
    assert calls[1] == {"action": "task_note_send", "kind": "handover_job", "job_id": OWED}


def test_a_refused_delivery_sends_nothing(tmp_path) -> None:
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "revision", "files": []}))
    request, calls = _broker({"handed_deliver": {"ok": False, "error": "nothing_filed"}})
    assert handover_seat.run(["deliver", str(path)], request) == {"ok": False, "error": "nothing_filed"}
    assert [c["action"] for c in calls] == ["handed_deliver"]


def test_a_delivery_of_a_row_already_delivered_asks_for_its_reply_again(tmp_path) -> None:
    """A staged hand-over's finish run again after its reply did not go (document_deliverables/support/handover_finish.py):
    the row is closed, and the same delivery still asks the broker for the row's one reply, sent once per row."""
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "files": [], "answer": [{"x": 1}]}))
    request, calls = _broker(
        {
            "handed_deliver": {"ok": True, "delivered": False, "code": "already_delivered"},
            "task_note_send": {"ok": True, "outcome": "sent"},
        }
    )
    out = handover_seat.run(["deliver", str(path)], request)
    assert out == {"ok": True, "delivered": False, "already": True, "reply": "sent"}
    assert [c["action"] for c in calls] == ["handed_deliver", "task_note_send"]


FILE = {"file_id": "fi-1", "name": "Brief.docx", "bytes": 9, "sha256": "b" * 64}
ROW = {"ok": True, "row": {"id": OWED, "matter_id": "m-1"}}


def _record(tmp_path, files: list[dict]) -> str:
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "new_document", "files": files, "answer": []}))
    return str(path)


def test_a_named_file_not_on_the_matter_at_its_sha_is_never_delivered_or_replied_and_pages(tmp_path) -> None:
    """THE CORE RULE on the seat (review of #4663): a record naming a file never filed (a held filing delivered
    after a switch flip) reads back as not there. FALSIFIER: trust the record's file ids, and it is delivered."""
    request, calls = _broker({"handed_row": ROW, "handed_end": {"ok": True, "ended": True}})
    read: list[tuple[str, str]] = []
    out = handover_seat.run(
        ["deliver", _record(tmp_path, [FILE])], request, lambda: lambda m, f: read.append((m, f)) or "c" * 64
    )
    assert out == {"ok": False, "error": "unproven_on_matter"} and read == [("m-1", "fi-1")]
    assert [c["action"] for c in calls] == ["handed_row", "handed_end"]
    assert calls[1]["code"] == "work_not_finished"


def test_a_filing_on_a_row_whose_matter_is_only_the_seats_guess_is_refused_by_the_file_check(tmp_path) -> None:
    """The broker reads a guessed matter as none (``matter_id`` "", the guess apart as ``inferred_matter_id``):
    no file is proven on the guess, the row ends could-not and nothing is delivered or replied. FALSIFIER: read
    ``inferred_matter_id`` here and a filing lands on a matter nobody confirmed."""
    guessed = {"ok": True, "row": {"id": OWED, "matter_id": "", "inferred_matter_id": "m-1"}}
    request, calls = _broker({"handed_row": guessed, "handed_end": {"ok": True, "ended": True}})
    read: list[tuple[str, str]] = []
    out = handover_seat.run(
        ["deliver", _record(tmp_path, [FILE])], request, lambda: lambda m, f: read.append((m, f)) or "b" * 64
    )
    assert out == {"ok": False, "error": "unproven_on_matter"} and read == []
    assert [c["action"] for c in calls] == ["handed_row", "handed_end"]


def test_a_named_file_on_the_matter_at_its_sha_is_delivered_then_replied(tmp_path) -> None:
    request, calls = _broker(
        {"handed_row": ROW, "handed_deliver": {"ok": True, "delivered": True}, "task_note_send": {"outcome": "sent"}}
    )
    out = handover_seat.run(["deliver", _record(tmp_path, [FILE])], request, lambda: lambda m, f: "b" * 64)
    assert out["ok"] is True and out["reply"] == "sent"
    assert [c["action"] for c in calls] == ["handed_row", "handed_deliver", "task_note_send"]


def test_a_matter_that_cannot_be_read_refuses_and_ends_nothing(tmp_path) -> None:
    def no_reader():
        raise RuntimeError("no connector")

    request, calls = _broker({"handed_row": ROW})
    out = handover_seat.run(["deliver", _record(tmp_path, [FILE])], request, no_reader)
    assert out == {"ok": False, "error": "no_matter_read"} and [c["action"] for c in calls] == ["handed_row"]


def test_a_row_already_delivered_skips_the_read_and_asks_only_for_its_reply(tmp_path) -> None:
    request, calls = _broker(
        {
            "handed_row": {"ok": False, "error": "already_delivered"},
            "handed_deliver": {"ok": True, "delivered": False, "code": "already_delivered"},
            "task_note_send": {"outcome": "sent"},
        }
    )

    def never():
        raise AssertionError("no read of a row already delivered")

    out = handover_seat.run(["deliver", _record(tmp_path, [FILE])], request, never)
    assert out["already"] is True and out["reply"] == "sent"


def test_asking_whether_a_reply_went_out_after_the_claim_is_one_verb_and_reclaim_is_named() -> None:
    request, calls = _broker({})
    handover_seat.run(["answered", OWED], request)
    handover_seat.run(["answered", OWED, "reclaim"], request)
    assert handover_seat.run(["answered", OWED, "now"], request) == {"ok": False, "error": "usage"}
    assert calls == [{"action": "handed_answered", "owed_id": OWED, "reclaim": False},
                     {"action": "handed_answered", "owed_id": OWED, "reclaim": True}]  # fmt: skip


def test_staging_a_row_is_one_verb(tmp_path) -> None:
    request, calls = _broker({})
    handover_seat.run(["stage", OWED], request)
    handover_seat.run(["stage", OWED, "T-1", "T-2"], request)
    assert calls == [{"action": "handed_stage", "owed_id": OWED, "tasks": t} for t in ([], ["T-1", "T-2"])]


TASKS = [{"id": "T-1", "lane": "drafting", "matter_id": "m-1"}, {"id": "T-2", "lane": "records", "matter_id": "m-2"}]


@pytest.mark.parametrize(
    ("task", "matters", "read_on"),
    [
        ("T-1", ("m-1", "m-2"), "m-1"),
        ("T-2", ("m-1", "m-2"), "m-2"),
        ("T-9", ("m-1", "m-2"), None),  # not on the row
        (None, ("m-1", "m-2"), None),  # which matter was it for?
        (None, ("m-1", "m-1"), "m-1"),
        ("T-2", ("m-1", None), None),  # its matter was never set
    ],
)
def test_a_file_is_read_back_on_its_own_tasks_matter(tmp_path, task, matters, read_on) -> None:
    """The matter is the seat's row's, whatever the delivery says it is."""
    tasks = [{**t, "matter_id": m} for t, m in zip(TASKS, matters, strict=True)]
    row = {"ok": True, "row": {"id": OWED, "matter_id": "m-1", "tasks": tasks, "envelope": {"tasks": tasks}}}
    request, calls = _broker({"handed_row": row, "task_note_send": {"outcome": "sent"}})
    read: list[str] = []
    file = {**FILE, "matter_id": "m-9", **({"task": task} if task else {})}
    out = handover_seat.run(
        ["deliver", _record(tmp_path, [file])], request, lambda: lambda m, _f: read.append(m) or "b" * 64
    )
    acts = [c["action"] for c in calls]
    if read_on is None:
        assert out == {"ok": False, "error": "unproven_on_matter"} and read == []
        assert acts == ["handed_row", "handed_end"] and calls[1]["code"] == "work_not_finished"
    else:
        assert out["ok"] is True and read == [read_on] and calls[1]["files"][0].get("task") == task


@pytest.mark.parametrize("task", ["T-1", "T-2", None])
def test_a_file_of_a_row_from_before_tasks_is_read_back_on_the_rows_matter(tmp_path, task) -> None:
    """Two lists on one old row: the seat reads them as two tasks, and only the first may show the row's matter."""
    tasks = [{**TASKS[0], "matter_id": "m-1"}, {**TASKS[1], "matter_id": None}]
    row = {"id": OWED, "matter_id": "m-1", "tasks": tasks, "envelope": {"submitted": []}}
    request, _calls = _broker({"handed_row": {"ok": True, "row": row}, "task_note_send": {"outcome": "sent"}})
    path, read = _record(tmp_path, [{**FILE, **({"task": task} if task else {})}]), []
    out = handover_seat.run(["deliver", path], request, lambda: lambda m, _f: read.append(m) or "b" * 64)
    assert out["ok"] is True and read == ["m-1"]


def test_a_file_on_another_tasks_matter_is_never_delivered(tmp_path) -> None:
    held = {"m-1": "b" * 64}  # the bytes are on the first task's matter; the file says it is the second's
    row = {"ok": True, "row": {"id": OWED, "matter_id": "m-1", "tasks": TASKS, "envelope": {"tasks": TASKS}}}
    request, calls = _broker({"handed_row": row})
    path = _record(tmp_path, [{**FILE, "task": "T-2"}])
    out = handover_seat.run(["deliver", path], request, lambda: lambda m, _f: held.get(m))
    assert out["ok"] is False and [c["action"] for c in calls] == ["handed_row", "handed_end"]


def test_the_other_subcommands_are_one_verb_each(tmp_path) -> None:
    request, calls = _broker({})
    handover_seat.run(["row", OWED], request)
    handover_seat.run(["mail", OWED], request)
    handover_seat.run(["end", OWED, "needs_firm_input"], request)
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"job_id": OWED, "kind": "legal_memo", "stop_code": "x", "handover": True}))
    handover_seat.run(["stop-open", str(path)], request)
    assert [c["action"] for c in calls] == ["handed_row", "handed_mail", "handed_end", "handed_stop_open"]
    assert handover_seat.run(["delete", OWED], request) == {"ok": False, "error": "usage"}


def test_a_report_of_costs_reaches_the_broker_with_only_its_requests(tmp_path) -> None:
    request, calls = _broker({})
    path = tmp_path / "usage.json"
    path.write_text(json.dumps({"requests": [{"request": OWED}], "more": 1}))
    handover_seat.run(["usage-report", str(path)], request)
    assert calls == [{"action": "usage_report", "requests": [{"request": OWED}]}]
    assert handover_seat.client_timeout(["usage-report", str(path)]) == handover_seat.FILE_TIMEOUT_S


def test_only_root_runs_it(capsys) -> None:
    assert handover_seat.main(["row", OWED], euid=lambda: 1000) == 2
    assert '"not_root"' in capsys.readouterr().out


def test_the_firms_answer_is_read_by_two_verbs() -> None:
    """The workspace reads the thread after a job's question, and one attached file (workspace_broker/firm_answer.py)."""
    request, calls = _broker({})
    handover_seat.run(["answers", "<req-1@firm.example>", "2026-01-01T00:00:00Z"], request)
    handover_seat.run(["answer-file", "AAMkREPLY1=", "ATT-1"], request)
    assert calls == [
        {"action": "firm_answer_thread", "request_ref": "<req-1@firm.example>", "since": "2026-01-01T00:00:00Z"},
        {"action": "firm_answer_file", "graph_message_id": "AAMkREPLY1=", "attachment_id": "ATT-1"},
    ]


def test_a_file_larger_than_one_answer_is_asked_for_piece_by_piece_by_byte_offset() -> None:
    """A whole number of bytes is the only offset passed: anything else is the usage refusal, never a broker ask."""
    request, calls = _broker({})
    handover_seat.run(["answer-file", "AAMkREPLY1=", "ATT-1", "8388608"], request)
    assert calls == [
        {"action": "firm_answer_file", "graph_message_id": "AAMkREPLY1=", "attachment_id": "ATT-1", "offset": 8388608}
    ]
    for bad in ("-1", "8e6", ""):
        assert handover_seat.run(["answer-file", "AAMkREPLY1=", "ATT-1", bad], request) == {
            "ok": False,
            "error": "usage",
        }
    assert len(calls) == 1


def test_a_chronologys_record_reaches_the_broker_with_its_delivery(tmp_path) -> None:
    """FALSIFIER: drop "chronology" from _deliver's keys and the seat refuses every chronology as not recorded."""
    chron = {"covered": {"covered": ["D-1"], "uncovered": [], "pulled": 1}, "read": [{"file_id": "D-1", "pages": [1]}]}
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "files": [], "answer": [], "chronology": chron}))
    request, calls = _broker({"handed_deliver": {"ok": True, "delivered": True}})
    handover_seat.run(["deliver", str(path)], request)
    assert calls[0]["chronology"] == chron


# -- the workspace's own reply, the quiet ending and the matter (2026-12-15) ---------------------------------


def test_the_workspaces_message_is_passed_to_the_broker_and_an_old_callers_request_is_todays(tmp_path) -> None:
    sent = {"handed_deliver": {"ok": True, "delivered": True}, "task_note_send": {"ok": True, "outcome": "sent"}}
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "files": [], "message": "It is due March 3.",
                                "left": "the memo"}))  # fmt: skip
    request, calls = _broker(sent)
    assert handover_seat.run(["deliver", str(path)], request)["reply"] == "sent"
    assert calls[0]["message"] == "It is due March 3." and calls[0]["left"] == "the memo"
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "files": [], "answer": [{"x": 1}]}))
    request, calls = _broker(sent)
    handover_seat.run(["deliver", str(path)], request)
    assert not {"message", "left"} & set(calls[0])


@pytest.mark.parametrize("form", ["already_answered", "nothing_asked"])
def test_a_quiet_ending_sends_no_reply(tmp_path, form: str) -> None:
    """FALSIFIER: ask task_note_send after a quiet ending and the broker is asked to word a reply it has none for."""
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": form}))
    request, calls = _broker({"handed_deliver": {"ok": True, "delivered": True}})
    out = handover_seat.run(["deliver", str(path)], request)
    assert out == {"ok": True, "delivered": True, "already": False, "reply": "none"}
    assert [c["action"] for c in calls] == ["handed_deliver"]


def test_a_quiet_ending_still_sends_the_one_sentence_the_broker_owes(tmp_path) -> None:
    """A rule stated beside the work: how it was taken reaches the person even when the work needs no answer.
    FALSIFIER: end at the delivery and the person is never told their rule was taken."""
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"owed_id": OWED, "form": "nothing_asked"}))
    request, calls = _broker({"handed_deliver": {"ok": True, "delivered": True, "reply_owed": True},
                              "task_note_send": {"ok": True, "outcome": "sent"}})  # fmt: skip
    assert handover_seat.run(["deliver", str(path)], request)["reply"] == "sent"
    assert [c["action"] for c in calls] == ["handed_deliver", "task_note_send"]


def _matter_request(tmp_path, number: str, mid: str) -> str:
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"owed_id": OWED, "number": number, "id": mid}))
    return str(path)


def test_the_matter_is_set_only_as_the_seats_connector_reads_the_number(tmp_path) -> None:
    """THE NUMBER-TO-ID CHECK is the seat's lookup, not the caller's word.
    FALSIFIER: pass the caller's id through and a mistyped id lands on another matter's row."""
    ids = {"31-0042": "mat-42", "31-0077": "mat-77"}
    lookup = lambda: ids.get  # noqa: E731 - the seat's lookup, faked as a dict read
    request, calls = _broker({"handed_matter": {"ok": True, "set": True, "matter_id": "mat-42"}})
    out = handover_seat.run(["matter", _matter_request(tmp_path, " 31-0042 ", "mat-42")], request, matter_of=lookup)
    assert out["set"] is True
    assert calls == [{"action": "handed_matter", "owed_id": OWED, "id": "mat-42", "number": "31-0042"}]
    for number, mid, code in (
        ("31-0042", "mat-77", "matter_mismatch"),
        ("31-9999", "mat-42", "matter_not_found"),
        ("", "mat-42", "bad_matter"),
    ):
        request, calls = _broker({})
        got = handover_seat.run(["matter", _matter_request(tmp_path, number, mid)], request, matter_of=lookup)
        assert got == {"ok": False, "error": code} and calls == []

    def broken():
        def find(_number: str) -> str:
            raise LookupError("down")

        return find

    request, calls = _broker({})
    got = handover_seat.run(["matter", _matter_request(tmp_path, "31-0042", "mat-42")], request, matter_of=broken)
    assert got == {"ok": False, "error": "no_matter_read"} and calls == []


def test_a_file_piece_waits_longer_on_the_broker_than_any_other_verb_and_inside_the_seat_call(monkeypatch) -> None:
    """FALSIFIER: one 120 s client for every verb and a piece from a slow mailbox fails before the mailbox answers;
    a wait past the workspace's own bound on one seat call and the console is cut first."""
    seen: list[float] = []

    class Client:
        def __init__(self, _path: str, timeout: float) -> None:
            seen.append(timeout)

        def _request(self, payload: dict) -> dict:
            return {"ok": True}

    monkeypatch.setattr(handover_seat, "BrokerClient", Client)
    monkeypatch.setenv(handover_seat.SOCKET_ENV, "/invented/broker.sock")
    handover_seat.main(["answer-file", "AAMkREPLY1=", "ATT-1", "0"], euid=lambda: 0)
    handover_seat.main(["answers", "<req-1@firm.example>", "2026-01-01T00:00:00Z"], euid=lambda: 0)
    assert seen == [handover_seat.FILE_TIMEOUT_S, handover_seat.BROKER_TIMEOUT_S] == [600.0, 120.0]
    calls = Path(__file__).resolve().parents[3] / "document_deliverables" / "support" / "seat_calls.py"
    bound = int(re.search(r"^TIMEOUT_S = (\d+)$", calls.read_text(encoding="utf-8"), re.M).group(1))
    assert handover_seat.FILE_TIMEOUT_S < bound


def _proc(root: Path, pid: int, cmd: str, env: dict[str, str]) -> None:
    d = root / str(pid)
    d.mkdir(parents=True)
    (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
    (d / "environ").write_bytes("\0".join(f"{k}={v}" for k, v in env.items()).encode())


def test_a_root_command_with_no_settings_takes_only_the_connectors_names_from_the_gateway(tmp_path) -> None:
    """FALSIFIER: drop connector_env from matter_sha and a delivery naming files is refused as unread, every
    time, because the workspace runs root's commands from an empty environment."""
    import os

    uid = os.getuid()
    _proc(tmp_path, 7, "python other-thing", {"SMOKEBALL_CLIENT_ID": "wrong-process"})
    _proc(
        tmp_path,
        9,
        "python /x/hermes gateway run",
        {
            "SMOKEBALL_CLIENT_ID": "cid-invented",
            "SMOKEBALL_API_KEY": "key-invented",
            "SMOKEBALL_ENVIRONMENT": "production",
            "OTHER_SECRET": "never-copied",
        },
    )
    environ: dict[str, str] = {"PATH": "/usr/bin", "SMOKEBALL_ENVIRONMENT": "kept"}
    handover_seat.connector_env(environ, tmp_path, uid)
    assert environ == {
        "PATH": "/usr/bin",
        "SMOKEBALL_ENVIRONMENT": "kept",
        "SMOKEBALL_CLIENT_ID": "cid-invented",
        "SMOKEBALL_API_KEY": "key-invented",
    }


def test_settings_already_set_are_left_alone_and_no_gateway_adds_nothing(tmp_path) -> None:
    import os

    _proc(tmp_path, 9, "hermes gateway run", {"SMOKEBALL_CLIENT_ID": "from-gateway"})
    have = {"SMOKEBALL_CLIENT_ID": "own"}
    handover_seat.connector_env(have, tmp_path, os.getuid())
    assert have == {"SMOKEBALL_CLIENT_ID": "own"}
    none: dict[str, str] = {}
    handover_seat.connector_env(none, tmp_path, os.getuid() + 1)  # the gateway is another user's process
    assert none == {}


def _ruled(tmp_path, sub: str, record: dict) -> dict:
    request, calls = _broker({"rule_record_stated": {"ok": True, "accepted": True, "held": "ab12cd34"}})
    path = tmp_path / "p.json"
    path.write_text(json.dumps(record))
    assert handover_seat.run([sub, str(path)], request)["held"] == "ab12cd34"
    [call] = calls
    assert call.pop("action") == "rule_record_stated"
    return call


@pytest.mark.parametrize("how", ["stated", "learned"])
def test_a_rule_reaches_the_one_route_with_what_it_is_and_nothing_else(tmp_path, how) -> None:
    """FALSIFIER: pass the file on whole, and the workspace says who wrote it or answers the second reading itself."""
    rule = {"message_id": "M-1", "rule": "Captions go in small capitals.", "proof": ["small capitals, please"],
            "about": "layout", "kinds": ["memo"], "whose": "sender", "reader": "", "matter": "", "how": how,
            "evidence": [{"kind": "said", "file": "fi-1"}], "after_reply": True}  # fmt: skip
    theirs = {"owed_id": OWED, "sender": "x@firm.example", "read": "right", "held": "ab12cd34"}
    assert _ruled(tmp_path, "rule", {**rule, **theirs}) == rule


@pytest.mark.parametrize(
    ("quote", "about", "want"),
    [
        ("Every caption in  small capitals.", "layout", ("Every caption in small capitals.", ["memo"], "sender")),
        (["Never:", "use Latin"], None, ("Never: use Latin", ["memo"], "sender")),
        ("No em dashes.", "emails", ("No em dashes.", [], "everyone")),  # today's word for it: the test below
    ],
)
def test_a_workspace_one_release_behind_reaches_the_same_route_as_a_stated_rule(tmp_path, quote, about, want) -> None:
    old = {"owed_id": OWED, "quote": quote, "kind": "memo", "signer": "Avery Q", "about": about, "x": 1}
    rule, kinds, whose = want
    proof = quote if isinstance(quote, list) else [quote]
    assert _ruled(tmp_path, "prefer", old) == {"owed_id": OWED, "rule": rule, "proof": proof, "how": "stated",
                                               "about": {"emails": "your_emails"}.get(about, about or "wording"),
                                               "kinds": kinds, "whose": whose}  # fmt: skip


def test_an_older_rule_for_our_emails_is_about_what_the_seat_keeps_them_under(tmp_path) -> None:
    """FALSIFIER: pass on the older word, "emails", which the seat's one route takes for nothing it keeps."""
    old = {"owed_id": OWED, "quote": "No em dashes.", "kind": "memo", "signer": "Avery Q", "about": "emails"}
    assert _ruled(tmp_path, "prefer", old)["about"] == wording_rules_store.ABOUT_EMAILS


# -- a correction SMD saved after the delivery ---------------------------------------------------------

NEW = {"file_id": "fi-1", "bytes": 11, "sha256": "d" * 64}


def _corrected(tmp_path, held: dict, read, files=(NEW,)):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"owed_id": OWED, "files": list(files)}))
    calls: list[dict] = []

    def request(payload: dict) -> dict:
        calls.append(payload)
        return held if payload.get("look") else {"ok": True, "recorded": 1}

    return handover_seat.run(["correct", str(path)], request, lambda: read), calls


def test_a_correction_is_read_back_on_its_own_tasks_matter_then_recorded(tmp_path) -> None:
    """The matter is the one the delivery's entry names a task on. FALSIFIER: read the row's first matter."""
    tasks = [{"id": "t-1", "matter_id": "m-1"}, {"id": "t-2", "matter_id": "m-2"}]
    row = {"envelope": {"tasks": []}, "tasks": tasks, "matter_id": "m-1"}
    held = {"ok": True, "row": row, "files": [{**FILE, "task": "t-2"}]}
    read: list[tuple[str, str]] = []
    out, calls = _corrected(tmp_path, held, lambda m, f: read.append((m, f)) or "d" * 64)
    assert out == {"ok": True, "recorded": 1} and read == [("m-2", "fi-1")]
    ask = {"action": "handed_correct", "owed_id": OWED, "files": [NEW]}
    assert calls == [{**ask, "look": True}, ask]


@pytest.mark.parametrize("there", ["b" * 64, None])
def test_a_correction_not_on_the_matter_at_its_sha_refuses_and_changes_nothing(tmp_path, there) -> None:
    """FALSIFIER: share ``deliver``'s ending and a delivered row is ended could-not and paged."""
    out, calls = _corrected(tmp_path, {**ROW, "files": [FILE]}, lambda m, f: there)
    assert out == {"ok": False, "error": "unproven_on_matter"}
    assert [c["action"] for c in calls] == ["handed_correct"] and calls[0]["look"] is True


def test_a_correction_the_broker_refuses_or_whose_matter_is_unread_records_nothing(tmp_path) -> None:
    out, calls = _corrected(tmp_path, {"ok": False, "error": "not_in_delivery"}, lambda m, f: "d" * 64)
    assert out["error"] == "not_in_delivery" and len(calls) == 1

    def down(_m, _f):
        raise OSError("no answer")

    out, calls = _corrected(tmp_path, {**ROW, "files": [FILE]}, down)
    assert out == {"ok": False, "error": "no_matter_read"} and len(calls) == 1
