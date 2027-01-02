"""Papers of a matter's file on the one reply to a handed request, root's half (``tasks/handed_attach.py``): checked
before the workspace keeps its reply, checked again and spooled when it delivers. A real broker spool; every value is
invented."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, StreamObject
from records_testkit import MATTER, FakeSmokeball, fid, pdf

from tasks import handed_attach, handed_seat
from tasks.records import emails

OWED = "01JHANDOVER000000000000000"
ROW = {"ok": True, "row": {"id": OWED, "matter_id": MATTER}, "supports": ["message", "attach"]}


class Seat:
    """The broker's verbs as root's command calls them, its spool kept as bytes by handle."""

    def __init__(self, **answers) -> None:
        self.answers = {
            "handed_row": ROW,
            "handed_deliver": {"ok": True, "delivered": True},
            "task_note_send": {"ok": True, "outcome": "sent"},
            **answers,
        }
        self.calls: list[dict] = []
        self.spool: dict[str, bytes] = {}
        self.box = FakeSmokeball()

    def request(self, payload: dict) -> dict:
        self.calls.append(payload)
        if payload["action"] == "attachment_put" and "attachment_put" not in self.answers:
            p = payload["payload"]
            handle = p.get("handle") or f"{len(self.spool):032x}"
            assert p["offset"] == len(self.spool.get(handle, b""))
            self.spool[handle] = self.spool.get(handle, b"") + base64.b64decode(p["chunk_b64"])
            assert not p["final"] or hashlib.sha256(self.spool[handle]).hexdigest() == p["sha256"]
            return {"ok": True, "handle": handle}
        return self.answers[payload["action"]]

    def acts(self) -> list[str]:
        return [c["action"] for c in self.calls]

    def paper(self, n: int, name: str, data: bytes, pages: str = "", ext: str = ".pdf") -> dict:
        f = self.box.add(n, name, data)
        self.box.meta[f]["fileExtension"] = ext
        return {"file_id": f, "pages": pages, "sha256": hashlib.sha256(data).hexdigest()}

    def run(self, tmp_path, verb: str, attach, **over) -> dict:
        path = tmp_path / "ask.json"
        path.write_text(json.dumps({"owed_id": OWED, "attach": attach, **over}))
        return handed_seat.run([verb, str(path)], self.request, client_of=lambda: self.box)

    def deliver(self, tmp_path, attach) -> dict:
        return self.run(tmp_path, "deliver", attach, form="answer", files=[], answer=[], message="Attached here.")


def _codes(out: dict) -> list[tuple[str, str]]:
    assert out["ok"] is False and out["error"] == "attach_refused", out
    assert all(r["say"] for r in out["refused"])
    return [(r["file_id"], r["code"]) for r in out["refused"]]


def test_a_check_names_each_paper_and_spools_and_sends_nothing(tmp_path) -> None:
    seat = Seat()
    whole, cut = seat.paper(1, "Clinic visit", pdf(2)), seat.paper(2, "Hospital chart", pdf(9), "3-4,9")
    out = seat.run(tmp_path, "attach", [whole, cut])
    assert out["ok"] is True and [(f["file_id"], f["pages"]) for f in out["files"]] == [
        (fid(1), ""),
        (fid(2), "3-4"),
        (fid(2), "9-9"),
    ]
    assert set(out["files"][0]) == {"file_id", "name", "pages", "size", "task"}
    assert len({f["name"] for f in out["files"]}) == 3 and all(f["name"].endswith(".pdf") for f in out["files"])
    assert "Clinic visit" in out["files"][0]["name"] and out["files"][0]["size"] == len(pdf(2))
    assert seat.acts() == ["handed_row"]


def test_a_delivery_spools_the_checked_papers_and_names_them_to_the_broker(tmp_path) -> None:
    seat = Seat()
    asks = [seat.paper(1, "Clinic visit", pdf(2)), seat.paper(2, "Hospital chart", pdf(9), "3-4")]
    assert seat.deliver(tmp_path, asks) == {"ok": True, "delivered": True, "already": False, "reply": "sent"}
    assert seat.acts() == ["handed_row", "attachment_put", "attachment_put", "handed_deliver", "task_note_send"]
    sent = seat.calls[3]["attach"]
    assert seat.spool[sent[0]["handle"]] == pdf(2)  # whole: the matter's own bytes
    assert len(PdfReader(io.BytesIO(seat.spool[sent[1]["handle"]])).pages) == 2
    assert [hashlib.sha256(seat.spool[a["handle"]]).hexdigest() for a in sent] == [a["sha256"] for a in sent]


def test_a_large_paper_goes_to_the_spool_in_pieces(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(handed_attach, "CHUNK_BYTES", 100)
    seat = Seat()
    assert seat.deliver(tmp_path, [seat.paper(1, "Clinic visit", pdf(2))])["reply"] == "sent"
    assert seat.acts().count("attachment_put") > 2 and list(seat.spool.values()) == [pdf(2)]


def test_a_saved_email_goes_as_a_pdf_with_every_attachment_it_holds(tmp_path, monkeypatch) -> None:
    """Only the ``.msg`` reader is stubbed; the PDF is the real render. Names like these were once left out by a
    list of words. FALSIFIER: leave either out in ``emails`` and the copy has too few pages."""
    held = ["Draft visit summary.pdf", "Notes re intake.pdf"]
    mail = {"subject": "Visit", "body": "Please see attached.", "attachments": [(n, pdf(2)) for n in held]}
    monkeypatch.setattr(emails, "read", lambda _raw: mail)
    seat = Seat()
    assert seat.deliver(tmp_path, [seat.paper(1, "Adjuster letter.msg", b"mail", ext=".msg")])["reply"] == "sent"
    (sent,) = next(c for c in seat.calls if c["action"] == "handed_deliver")["attach"]
    assert sent["name"].endswith(".pdf") and ".msg" not in sent["name"]
    pages = PdfReader(io.BytesIO(seat.spool[sent["handle"]])).pages
    assert len(pages) == 5 and "not in this copy" not in pages[0].extract_text()


def test_each_paper_that_cannot_go_is_named_with_its_own_reason(tmp_path) -> None:
    seat = Seat()
    good, moved = seat.paper(1, "A", pdf(1)), seat.paper(2, "B", pdf(1))
    seat.box.meta[fid(2)]["matter"] = {"href": "/matters/99999999-2222-3333-4444-555555555555"}
    changed = {**seat.paper(3, "C", pdf(1)), "sha256": "0" * 64}
    assert _codes(seat.run(tmp_path, "attach", [good, moved, changed])) == [(fid(2), "cannot_go"), (fid(3), "changed")]


@pytest.mark.parametrize(
    ("pages", "code"),
    [("7-9", "cannot_go"), ("last", "bad_pages"), ("3-", "bad_pages"), ("1,", "bad_pages"), ("0", "bad_pages")],
)
def test_pages_the_file_does_not_have_or_nobody_can_read_are_refused(tmp_path, pages, code) -> None:
    seat = Seat()
    assert _codes(seat.run(tmp_path, "attach", [seat.paper(1, "A", pdf(3), pages)])) == [(fid(1), code)]


def test_another_kind_of_file_is_refused(tmp_path) -> None:
    seat = Seat()
    word = seat.paper(1, "A", b"PK", ext=".docx")
    assert _codes(seat.run(tmp_path, "attach", [word])) == [(fid(1), "cannot_go")]


@pytest.mark.parametrize("password", ["opens-it", ""], ids=["a password to open", "locked, opens without one"])
@pytest.mark.parametrize("pages", ["", "1"])
def test_a_locked_pdf_is_refused_in_plain_words(tmp_path, password, pages) -> None:
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.encrypt(password, "owner-word", algorithm="RC4-128")
    out = io.BytesIO()
    w.write(out)
    seat = Seat()
    got = seat.run(tmp_path, "attach", [seat.paper(1, "A", out.getvalue(), pages)])
    assert _codes(got) == [(fid(1), "cannot_go")]
    assert got["refused"][0]["say"] == "a file is locked (encrypted), so it cannot be sent"


class _Said(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status


@pytest.mark.parametrize("where", ["record", "download address", "file store"])
@pytest.mark.parametrize("status", [408, 429, 500, 503, 403, 410])
def test_a_busy_answer_is_asked_again_and_a_refusal_is_for_good(tmp_path, where, status) -> None:
    """FALSIFIER: ask again only on a 5xx and a rate limit tells the Worker the paper can never go."""
    seat = Seat()
    asks = [seat.paper(1, "A", pdf(1))]

    def says(*_a, **_k):
        raise _Said(status)

    @contextmanager
    def store(*_a):
        yield SimpleNamespace(status_code=status, iter_bytes=lambda: iter(()))

    if where == "record":
        seat.box.get = says  # type: ignore[method-assign]
    elif where == "download address":
        seat.box.request = says  # type: ignore[method-assign]
    else:
        seat.box._http = SimpleNamespace(stream=store)  # type: ignore[assignment]
    got = seat.deliver(tmp_path, asks)
    if status in (403, 410):
        assert _codes(got) == [(fid(1), "cannot_go")]
    else:
        assert got == {"ok": False, "error": handed_attach.LATER}
    assert seat.acts() == ["handed_row"]


def test_papers_past_the_count_are_refused_unfetched_with_every_other_reason_in_one_answer(tmp_path) -> None:
    """FALSIFIER: answer with the count alone and the paper that can never go is learned of after the one fix."""
    seat = Seat()
    five = [seat.paper(1, "Bill list", b"PK", ext=".xlsx"), *(seat.paper(n, f"P{n}", pdf(1)) for n in range(2, 6))]
    assert _codes(seat.run(tmp_path, "attach", five)) == [
        (fid(4), "too_many"),
        (fid(5), "too_many"),
        (fid(1), "cannot_go"),
    ]
    assert not {fid(4), fid(5)} & set(seat.box.downloads)
    assert seat.run(tmp_path, "attach", five[1:3])["ok"] is True  # what the answer left goes


def test_papers_too_large_together_are_named_beside_the_one_that_cannot_go(tmp_path) -> None:
    seat, half = Seat(), _heavy(13)
    asks = [seat.paper(1, "Bill list", b"PK", ext=".xlsx"), seat.paper(2, "A", half), seat.paper(3, "B", half)]
    assert _codes(seat.run(tmp_path, "attach", asks)) == [(fid(1), "cannot_go"), (fid(3), "too_many")]
    assert seat.run(tmp_path, "attach", asks[1:2])["ok"] is True


def test_page_ranges_count_as_papers(tmp_path) -> None:
    seat = Seat()
    assert _codes(seat.run(tmp_path, "attach", [seat.paper(1, "A", pdf(9), "1,3,5,7")])) == [(fid(1), "too_many")]


def _heavy(mb: int) -> bytes:
    w = PdfWriter()
    page = w.add_blank_page(width=200, height=200)
    ink = StreamObject()
    ink.set_data(b" " * (mb * 1024 * 1024))
    page[NameObject("/Contents")] = w._add_object(ink)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_papers_over_one_replys_size_are_refused(tmp_path) -> None:
    half = _heavy(13)
    seat = Seat()
    assert _codes(seat.run(tmp_path, "attach", [seat.paper(1, "A", half), seat.paper(2, "B", half)])) == [
        (fid(2), "too_many")
    ]
    over = b"%PDF-1.4\n" + b"\x00" * (26 * 1024 * 1024)
    assert _codes(seat.run(tmp_path, "attach", [seat.paper(3, "C", over)])) == [(fid(3), "cannot_go")]


@pytest.mark.parametrize("attach", [[], "x", [{"file_id": "../x", "sha256": "0" * 64}], [{"file_id": fid(1)}], ["x"]])
def test_a_set_that_names_no_fetched_paper_is_refused(tmp_path, attach) -> None:
    seat = Seat()
    assert seat.run(tmp_path, "attach", attach)["error"] == "attach_refused"


@pytest.mark.parametrize("verb", ["attach", "deliver"])
def test_a_row_another_email_was_added_to_carries_no_papers(tmp_path, verb) -> None:
    """The broker's own answer for the row. FALSIFIER: leave ``attach`` in it and the second person's paper goes to
    the first alone."""
    from workspace_broker import handed_settle

    def row(**envelope) -> dict:
        return handed_settle.row_answer(None, {**ROW["row"], "request_ref": "<one@firm.example>", "envelope": envelope})

    merged = Seat(
        handed_row=row(work_kind="drafting", also=[{"request_ref": "<two@firm.example>", "request_text": "x"}])
    )
    extra = {"form": "answer", "files": [], "answer": [], "message": "Here."} if verb == "deliver" else {}
    assert _codes(merged.run(tmp_path, verb, [merged.paper(1, "A", pdf(1))], **extra)) == [
        ("", "asker_may_not_receive")
    ]
    assert merged.acts() == ["handed_row"] and merged.box.downloads == []
    alone = Seat(handed_row=row(work_kind="drafting"))
    assert alone.run(tmp_path, verb, [alone.paper(1, "A", pdf(1))], **extra)["ok"] is True


def test_a_person_who_may_not_be_sent_papers_or_a_row_with_no_matter_is_said_plainly(tmp_path) -> None:
    ask = [Seat().paper(1, "A", pdf(1))]
    no = Seat(handed_row={**ROW, "supports": ["message"]})
    assert _codes(no.run(tmp_path, "attach", ask)) == [("", "asker_may_not_receive")]
    guess = Seat(handed_row={**ROW, "row": {"id": OWED, "matter_id": "", "inferred_matter_id": MATTER}})
    assert _codes(guess.run(tmp_path, "attach", ask)) == [(fid(1), "no_matter")] and guess.box.downloads == []


def test_a_refused_set_never_goes_out_as_words_alone(tmp_path) -> None:
    """FALSIFIER: go on to the delivery without the papers and the firm reads "attached" with nothing attached."""
    seat = Seat()
    asks = [seat.paper(1, "A", pdf(1)), {**seat.paper(2, "B", pdf(1)), "sha256": "0" * 64}]
    assert _codes(seat.deliver(tmp_path, asks)) == [(fid(2), "changed")]
    assert seat.acts() == ["handed_row"]


def test_a_blip_of_the_firms_system_is_later_and_leaves_the_row_open(tmp_path) -> None:
    seat = Seat()
    asks = [seat.paper(1, "A", pdf(1))]

    def down(*_a, **_k):
        raise TimeoutError("busy")

    seat.box.get = down  # type: ignore[method-assign]
    assert seat.deliver(tmp_path, asks) == {"ok": False, "error": handed_attach.LATER}
    assert seat.run(tmp_path, "attach", asks) == {"ok": False, "error": handed_attach.LATER}
    assert set(seat.acts()) == {"handed_row"}


def _spooled(intake, spool, data: bytes) -> str:
    """A paper whole in the broker's spool, put there by its own verb."""
    last = {"offset": 0, "final": True, "sha256": hashlib.sha256(data).hexdigest()}
    return intake.put(spool, {"chunk_b64": base64.b64encode(data).decode(), **last})["handle"]


@pytest.mark.parametrize("fails_at", [1, 2, 3], ids=["the first", "the second", "the second, half in"])
def test_a_later_paper_not_taken_leaves_the_brokers_spool_as_it_was(tmp_path, monkeypatch, fails_at) -> None:
    """The broker's own spool and delivery verb. FALSIFIER: return without the failing call and the papers spooled
    before it stay a day; leave the failing paper out of that call and a set short of one is delivered."""
    from workspace_broker import attachment_intake, handed_settle
    from workspace_broker.handed_return import Refused

    spool = tmp_path / "spool"
    monkeypatch.setenv("SMD_BROKER_ATTACHMENT_SPOOL", str(spool))
    monkeypatch.setattr(handed_attach, "CHUNK_BYTES", len(pdf(1)))  # one piece for the first paper, more after
    seat, puts, refusals = Seat(), [], []

    def request(payload: dict) -> dict:
        if payload["action"] == "attachment_put":
            puts.append(payload)
            if len(puts) == fails_at:
                return {"ok": False, "error": "IntakeRefused"}
            return {"ok": True, **attachment_intake.put(spool, payload["payload"])}
        if payload["action"] == "handed_deliver":

            def deliver() -> dict:
                try:
                    handed_settle.papers(payload["attach"])
                except Refused as exc:
                    refusals.append(exc.code)
                    return {"ok": False, "error": exc.code}
                return {"ok": True, "delivered": True}

            return handed_settle.or_discard(payload["attach"], deliver)
        return Seat.request(seat, payload)

    kept = _spooled(attachment_intake, spool, b"another reply's paper")
    before = sorted(p.name for p in spool.iterdir())
    path = tmp_path / "ask.json"
    asks = [seat.paper(1, "A", pdf(1)), seat.paper(2, "B", pdf(9))]
    path.write_text(json.dumps({"owed_id": OWED, "form": "answer", "message": "Here.", "attach": asks}))
    got = handed_seat.run(["deliver", str(path)], request, client_of=lambda: seat.box)
    assert got == {"ok": False, "error": handed_attach.NOT_SPOOLED} and refusals == ["bad_attach"]
    assert sorted(p.name for p in spool.iterdir()) == before and any(kept in name for name in before)
    assert "task_note_send" not in seat.acts()


def test_a_row_already_delivered_only_asks_for_its_reply_again(tmp_path) -> None:
    done = {"ok": True, "delivered": False, "code": "already_delivered"}
    seat = Seat(handed_row={"ok": False, "error": "already_delivered"}, handed_deliver=done)
    asks = [seat.paper(1, "A", pdf(1))]
    assert seat.deliver(tmp_path, asks) == {"ok": True, "delivered": False, "already": True, "reply": "sent"}
    assert seat.spool == {} and seat.box.downloads == []
    assert seat.run(tmp_path, "attach", asks) == {"ok": False, "error": "already_delivered"}


def test_the_roles_reply_needs_nothing_of_the_old_records_task() -> None:
    """In a fresh process, from its own import on. FALSIFIER: import any module of the deleted task in one of these."""
    code = (
        "import pathlib, sys; from tasks import handed_attach, handed_seat, records;"
        "from tasks.records import send_files, emails;"
        "print(sorted(p.stem for p in pathlib.Path(records.__file__).parent.glob('*.py')),"
        "sorted(m for m in sys.modules if m.startswith('tasks.records')))"
    )
    out = subprocess.run(  # noqa: S603 - this interpreter and the fixed words above
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    names, loaded = out.stdout.strip().split("] [")
    assert names == "['__init__', 'emails', 'send_files'"
    assert loaded == "'tasks.records', 'tasks.records.emails', 'tasks.records.send_files']"


def test_a_paper_goes_from_its_own_tasks_matter(tmp_path) -> None:
    """The email's first ask is on another matter. FALSIFIER: read the row's matter and the paper is not found."""
    tasks = [
        {"id": "T-1", "matter_id": "m-library"},
        {"id": "T-2", "matter_id": MATTER},
        {"id": "T-3", "matter_id": None},
    ]
    seat = Seat(
        handed_row={
            **ROW,
            "row": {"id": OWED, "matter_id": "m-library", "tasks": tasks, "envelope": {"tasks": tasks}},
        }
    )
    ask = seat.paper(1, "A", pdf(1))
    assert seat.deliver(tmp_path, [{**ask, "task": "T-2"}])["reply"] == "sent"
    assert next(c for c in seat.calls if c["action"] == "handed_deliver")["attach"][0]["task"] == "T-2"
    for task in ("T-3", "T-9", ""):
        assert _codes(seat.run(tmp_path, "attach", [{**ask, "task": task}])) == [(fid(1), "no_matter")]
