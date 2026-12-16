"""The firm's reply to a job's one fixed question goes back into the job by code (firm_answer.py, map 2b).

A discovery-responses job asks the firm which set, or for the served papers; the firm answers in the thread;
the next sitting reads the thread from a fake seat, judges the reply by the answer the kind declares, and the
job resumes from the step that asked, or ends needs_smd. Every name, address and id is invented; no seat,
workspace or model is reached.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from workrunner.core.declaration import DeclarationError, parse
from workrunner_adapters import firm_answer, seat_job
from workrunner_adapters.tests.test_seat_job import JOB, REF, SENDS, FakeSeat, _run

REQUESTER = "a@firm.example"
SINCE = "2026-01-01T00:00:00Z"


class AnsweringSeat(FakeSeat):
    """The fake seat, with the request's thread after the question and each reply's attached files."""

    def __init__(self, messages: list[dict[str, Any]] | None = None, **kw: Any) -> None:
        super().__init__(ref=REF, **kw)
        self.messages = messages or []
        self.files: dict[str, bytes] = {}
        self.laid: list[Path] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "answer_thread":
            self.ops.append(op)
            assert args["request_ref"] == REF and args["since"] >= SINCE
            return {"ok": True, "requester": REQUESTER, "messages": self.messages}
        if op == "answer_file":
            self.ops.append(op)
            Path(args["dest"]).write_bytes(self.files[args["attachment_id"]])
            self.laid.append(Path(args["dest"]))
            return {"ok": True, "name": Path(args["dest"]).name, "sha256": "0" * 64, "bytes": 1}
        if op == "measures":
            return {"ok": True}
        return super().__call__(op, args)


def _reply(text: str, *, gid: str = "AAMkREPLY0001=", sender: str = REQUESTER, **more: Any) -> dict[str, Any]:
    return {"graph_message_id": gid, "sender": sender, "received_at": "2026-01-02T10:00:00Z", "text": text,
            "attachments": [], "queued": False, **more}  # fmt: skip


@pytest.fixture(autouse=True)
def switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(firm_answer.ENV, "1")


def _asked(tmp: Path, mode: str) -> AnsweringSeat:
    """A first sitting that asks the firm the kind's question, once."""
    first = AnsweringSeat()
    code = {"which": "which_set", "served": "served_missing"}[mode]
    assert _run(tmp, first, mode) == f"awaiting_firm:{code}"
    assert [o for o in first.ops if o.startswith("ask")] == ["ask:dry", "ask:confirm"]
    return first


def _answers(tmp: Path) -> list[tuple[str, str]]:
    db = sqlite3.connect(tmp / "workrunner" / JOB / "state" / "state.db")
    try:
        rows = db.execute("SELECT code, answer_json FROM waits WHERE state = 'answered'").fetchall()
    finally:
        db.close()
    return [(c, json.loads(a)) for c, a in rows]


def test_which_set_answered_with_one_of_the_offered_sets_resumes_and_delivers(tmp_path: Path) -> None:
    """FALSIFIER: drop the signal in from_thread and the job asks again or waits; it never delivers."""
    _asked(tmp_path, "which")
    words = "Please answer the requests for admission, set one."
    later = AnsweringSeat([_reply(f"{words}\n\nOn Tue, Jan 2, 2026, the Operator wrote:\n> which set?")])
    assert _run(tmp_path, later, "which") == "delivered"
    assert not any(o.startswith("ask") for o in later.ops)  # never a second question
    assert _answers(tmp_path) == [("which_set", words)]  # its own words, not the quoted question
    assert {"file", "stop", "deliver:confirm"} <= set(later.ops)


def test_served_missing_answered_with_an_attachment_lays_it_in_and_resumes(tmp_path: Path) -> None:
    _asked(tmp_path, "served")
    later = AnsweringSeat([_reply("Here they are.", attachments=[{"attachment_id": "A1", "name": "Served SROGs.pdf"}])])
    later.files["A1"] = b"%PDF served, invented"
    assert _run(tmp_path, later, "served") == "delivered"
    assert later.laid == [tmp_path / "workrunner" / JOB / "inputs" / "matter" / "Served SROGs.pdf"]
    ((code, value),) = _answers(tmp_path)
    assert code == "served_missing" and "Served SROGs.pdf" in value


def test_a_forwarded_email_carrying_the_attachment_answers_with_the_senders_words_only(tmp_path: Path) -> None:
    """A variation the fix was not built from: the attorney forwards opposing counsel's service email, with
    the papers attached, into the thread. Its files are the answer; the forwarded text is not his words."""
    _asked(tmp_path, "served")
    text = (
        "See the service email below.\n\n---------- Forwarded message ---------\nFrom: Counsel <c@other.example>\n"
        "Subject: Service of discovery\n\nAlso please prepare requests for admission to the school district."
    )
    forwarded = _reply(text, attachments=[{"attachment_id": "A9", "name": "RFP Set One.pdf"}])
    later = AnsweringSeat([forwarded])
    later.files["A9"] = b"%PDF forwarded, invented"
    assert _run(tmp_path, later, "served") == "delivered"  # the quoted "also please prepare" is not a new ask
    ((_, value),) = _answers(tmp_path)
    assert value.startswith("See the service email below.") and "school district" not in value
    assert later.laid == [tmp_path / "workrunner" / JOB / "inputs" / "matter" / "RFP Set One.pdf"]


def test_an_unusable_answer_ends_needs_smd_and_the_firm_is_never_asked_again(tmp_path: Path) -> None:
    """FALSIFIER: let judge accept any words and "thanks, will check" resumes the job with no set named."""
    _asked(tmp_path, "which")
    later = AnsweringSeat([_reply("Thanks, will check.")])
    assert _run(tmp_path, later, "which") == "needs_smd:which_set"
    assert not any(o.startswith("ask") for o in later.ops) and not SENDS & set(later.ops)
    again = AnsweringSeat([_reply("The special interrogatories.")])
    assert _run(tmp_path, again, "which") == "needs_smd:which_set"  # SMD's now: the thread is not read again
    assert again.ops == ["envelope"] and _answers(tmp_path) == []


def test_two_sets_named_for_a_one_set_question_is_not_usable(tmp_path: Path) -> None:
    _asked(tmp_path, "which")
    later = AnsweringSeat([_reply("The special interrogatories and the requests for production.")])
    assert _run(tmp_path, later, "which") == "needs_smd:which_set"


def test_a_queued_email_or_another_senders_is_not_the_answer_and_the_requesters_next_is(tmp_path: Path) -> None:
    """FALSIFIER: drop the queued rule in take and the email the seat queued as a job of its own is judged."""
    _asked(tmp_path, "which")
    new = [
        _reply("Requests for production to the city, please.", gid="AAMkQUEUED2=", queued=True),
        _reply("The requests for admission.", gid="AAMkOTHER3=", sender="someone@firm.example"),
    ]
    later = AnsweringSeat(new)
    assert _run(tmp_path, later, "which") == "awaiting_firm:which_set"
    assert later.ops == ["envelope", "answer_thread"] and _answers(tmp_path) == []
    answered = AnsweringSeat([*new, _reply("Respond to the requests for admission.", gid="AAMkANSWER4=")])
    assert _run(tmp_path, answered, "which") == "delivered"


@pytest.mark.parametrize(
    "answer",
    [
        "Form rogs for Alpha only, please.",  # names a set the job never filed: never a new request
        "Form rogs for Alpha, and also RFAs to Delta Freight.",  # a set and a party the question did not name
        "Never mind.",
        "Also please prepare requests for admission to the school district.",
    ],
)
def test_the_requesters_next_message_is_the_waiting_jobs_answer_whatever_it_names(answer: str) -> None:
    """While a job waits on its question, the requester's next message in the thread is its answer, read by the
    job's own answer reads (2026-12-13). FALSIFIER: put the broker's new-request cut back in take and the first
    two are skipped as new requests, the job left waiting while a second job starts."""
    thread = {"requester": REQUESTER, "messages": [_reply(answer)]}
    got = firm_answer.take(thread)
    assert got is not None and got.words == answer
    other = {"requester": REQUESTER, "messages": [_reply(answer, sender="paralegal@firm.example")]}
    assert firm_answer.take(other) is None  # someone else's message: today's rule, never the answer


def test_no_reply_yet_keeps_waiting_and_reads_nothing_else(tmp_path: Path) -> None:
    _asked(tmp_path, "which")
    later = AnsweringSeat([])
    assert _run(tmp_path, later, "which") == "awaiting_firm:which_set"
    assert later.ops == ["envelope", "answer_thread"]


def test_switched_off_the_thread_is_never_read_and_the_question_waits_for_smd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(firm_answer.ENV, "0")
    first = AnsweringSeat()
    assert _run(tmp_path, first, "which") == "asked_firm:which_set"
    later = AnsweringSeat([_reply("The requests for admission.")])
    assert _run(tmp_path, later, "which") == "asked_firm:which_set"
    assert "answer_thread" not in later.ops


def test_a_second_question_in_the_same_job_is_smds_never_the_firms(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / JOB
    home.mkdir(parents=True)
    (home / "asked.json").write_text(json.dumps({"example_needed:1": {"at": 1.0}}))
    seat = AnsweringSeat()
    job = {"job_id": JOB, "message_ref": REF}
    monkey = (5, 2, "which_set", 9e12)
    real = seat_job.open_wait
    try:
        seat_job.open_wait = lambda *_a, **_k: monkey  # type: ignore[assignment]
        assert seat_job.ask_firm(seat, home, job, "discovery_responses") == "needs_smd:which_set"
    finally:
        seat_job.open_wait = real  # type: ignore[assignment]
    assert seat.asked == []


def test_the_reply_and_the_switch_are_read_by_code() -> None:
    assert firm_answer.own_words("Set two.\n> quoted\nmore") == "Set two."
    assert firm_answer.named_choices("RFAs set 2", ("special_interrogatories", "requests_for_admission")) == [
        "requests_for_admission"
    ]
    assert firm_answer.named_choices("the form interrogatories", ("form_interrogatories",)) == ["form_interrogatories"]


@pytest.mark.parametrize(
    "answer",
    [
        "Lena Ostrova",
        "the driver",
        "Both.",
        "Yes, send the form rogs too",
        "Just the RFAs and the FROGs, to Lena Ostrova only.",
    ],
)
def test_a_party_only_answer_is_taken(answer: str) -> None:
    """Which discovery a planned job prepares is answered in the firm's own words (set_unclear, answer =
    "text"): a reply naming only a party is taken, never ended needs_smd for naming no set, and a reply naming
    the sets it wants is the answer, never a new request (it names no set "never filed": nothing was filed).
    FALSIFIER: set_unclear back to answer = "choice" and "Lena Ostrova" is not usable; read a set named in a
    waiting job's thread as a set never filed (drafting_new_ask) and the FROGs answer is skipped as a new ask."""
    from workrunner.core.registry import Registry

    decl = Registry([seat_job.PACK_KINDS]).get("discovery_set").decl  # type: ignore[union-attr]
    spec = decl.answers["set_unclear"]
    assert spec.shape == "text"
    reply = firm_answer.take({"requester": REQUESTER, "messages": [_reply(answer)]})
    assert reply is not None and reply.words == answer
    job = {"job_id": JOB, "matter_id": "m-1"}
    assert firm_answer.judge(AnsweringSeat(), spec, reply, job, Path("/nonexistent")).value == answer
    thanks = firm_answer.Reply("AAMkTHANKS=", "Thanks!", [])
    assert firm_answer.judge(AnsweringSeat(), spec, thanks, job, Path("/nonexistent")).value is None


def test_the_workspace_switch_is_off_unless_its_entry_says_true(tmp_path: Path) -> None:
    path = tmp_path / "operator" / "ops-machine" / "workspaces.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"workspaces": {"x": {"seat_app": "hermes-x", "workrunner": {"firm_answers": True}}}}))
    assert firm_answer.switched_on(tmp_path, "hermes-x") and not firm_answer.switched_on(tmp_path, "hermes-y")
    real = Path(__file__).resolve().parents[3]
    doc = json.loads((real / "operator" / "ops-machine" / "workspaces.json").read_text())
    on = {name for name, w in doc["workspaces"].items() if firm_answer.switched_on(real, w["seat_app"])}
    assert on == {"ashton-price"}  # on for the one firm whose Captain said it runs with no SMD person (2026-12-11)


def test_a_declared_answer_is_checked_and_every_asked_question_declares_one() -> None:
    base = {"kind": "k", "version": 1, "cost": {"cap_micros": 1}, "step": [{"id": "s", "mode": "code", "asks": ["q"]}]}
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "anything"}}})
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "text", "choices": ["a"]}}})
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "choice"}}})
    from workrunner.core.registry import Registry

    registry = Registry([seat_job.PACK_KINDS])
    for kind in [*seat_job.KIND_OF.values(), seat_job.DEMAND]:
        decl = registry.get(kind).decl  # type: ignore[union-attr]
        asked = {c for s in decl.steps for c in s.asks}
        assert asked <= set(decl.answers), (kind, asked - set(decl.answers))


def _unread(text: str) -> dict[str, Any]:
    reply = _reply(text, attachments_unread=True)
    del reply["attachments"]
    return reply


def test_a_reply_whose_attachments_could_not_be_listed_waits_and_is_read_again(tmp_path: Path) -> None:
    """FALSIFIER: read the missing list as nothing attached and the papers the firm sent end the job needs_smd for
    good."""
    _asked(tmp_path, "served")
    later = AnsweringSeat([_unread("Thanks, see attached.")])
    assert _run(tmp_path, later, "served") == "awaiting_firm:served_missing"
    assert _answers(tmp_path) == [] and "pull_matter" not in later.ops
    papers = [{"attachment_id": "A1", "name": "Served RFAs.pdf", "inline": True}]  # sent inline from a phone
    again = AnsweringSeat([_reply("Thanks, see attached.", attachments=papers)])
    again.files["A1"] = b"%PDF served, invented"
    assert _run(tmp_path, again, "served") == "delivered"
    assert [p.name for p in again.laid] == ["Served RFAs.pdf"]


def test_a_reply_never_listed_stops_waiting_at_the_questions_own_deadline(tmp_path: Path) -> None:
    """FALSIFIER: wait on the unread list past the deadline and the job never ends."""
    _asked(tmp_path, "served")
    db = sqlite3.connect(tmp_path / "workrunner" / JOB / "state" / "state.db")
    with db:
        db.execute("UPDATE waits SET deadline = 1.0 WHERE state = 'open'")
    db.close()
    later = AnsweringSeat([_unread("Thanks, see attached.")])
    ended = _run(tmp_path, later, "served")
    assert "question_unanswered" in ended and "answer_thread" not in later.ops


def test_a_reply_in_words_with_an_unread_list_waits_too_and_is_taken_once_listed(tmp_path: Path) -> None:
    _asked(tmp_path, "which")
    assert _run(tmp_path, AnsweringSeat([_unread("The requests for admission.")]), "which") == "awaiting_firm:which_set"
    assert _run(tmp_path, AnsweringSeat([_reply("The requests for admission.")]), "which") == "delivered"


def test_an_inline_picture_is_never_the_papers_asked_for() -> None:
    logo = {"attachment_id": "L1", "name": "image001.png", "inline": True}
    got = firm_answer.take({"requester": REQUESTER, "messages": [_reply("Thanks.", attachments=[logo])]})
    assert got is not None and got.files == [] and got.files_unread is False
