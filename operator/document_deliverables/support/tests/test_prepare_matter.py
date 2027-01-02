"""The prepared matter (prepare_matter.py): read once, kept, walled, priced inside its ceiling.

Every file, name, address and figure here is invented. No seat, workspace or model is reached: the seat is a
dict of answers, the model a client answering in the SDK's shape with nonzero usage, a "PDF" chron_fakes' JSON.
"""

from __future__ import annotations

import hashlib
import io
import json
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("document_deliverables.matter_file.stages.vision", reason="the task runner's page read")

from document_deliverables.support import prepare_layout as PL
from document_deliverables.support import prepare_matter as PM
from document_deliverables.support import prepare_ondemand as PO
from document_deliverables.support import prepare_reads as PR
from document_deliverables.support.tests.chron_fakes import FakeTools, fake_docx, fake_pdf

PAGE = "Invented Clinic. Patient Robin Example. Visit 03/04/2025, invented knee complaint, follow up advised."
SCAN = "Invented scanned page. Seen 03/04/2025."
B64 = "aGVsbG8="  # a page's picture, as the fake render gives it


def _message(text: str, model: str) -> Any:
    usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)  # fmt: skip
    return SimpleNamespace(id="msg_x", type="message", role="assistant", model=model, stop_reason="end_turn",
                           stop_sequence=None, content=[SimpleNamespace(type="text", text=text)], usage=usage)  # fmt: skip


def _answer(params: dict[str, Any]) -> str:
    blocks = params["messages"][0]["content"]
    said = next((b["text"] for b in blocks if b.get("type") == "text"), "")
    if not said.startswith("File: "):
        return SCAN
    name = said.split("\n", 1)[0][len("File: ") :]
    return f"Visit on 03/04/2025. ({name}, page 1)\nPaid $9,999 on 07/07/2027. ({name}, page 1)\n"


class FakeClient:
    """messages.create, messages.stream and messages.batches, each request counted in ``calls``."""

    def __init__(self, key: bool = True) -> None:
        self.calls: list[str] = []
        self.key = key
        #: Request ids answered with a refusal (billed, never an answer).
        self.refused: set[str] = set()
        client = self

        class Batches:
            held: dict[str, list[dict[str, Any]]] = {}

            def create(self, requests: list[dict[str, Any]]) -> Any:
                bid = f"b{len(self.held) + 1}"
                self.held[bid] = list(requests)
                client.calls += [f"batch:{r['custom_id']}" for r in requests]
                return SimpleNamespace(id=bid, processing_status="ended")

            def retrieve(self, bid: str) -> Any:
                return SimpleNamespace(id=bid, processing_status="ended")

            def results(self, bid: str) -> Any:
                for r in self.held[bid]:
                    msg = _message(_answer(r["params"]), r["params"]["model"])
                    if r["custom_id"] in client.refused:
                        msg.stop_reason = "refusal"
                    yield SimpleNamespace(
                        custom_id=r["custom_id"], result=SimpleNamespace(type="succeeded", message=msg)
                    )

            def cancel(self, bid: str) -> Any:
                return SimpleNamespace(id=bid, processing_status="canceling")

        class Messages:
            batches = Batches()

            def create(self, **params: Any) -> Any:
                client.calls.append("direct")
                return _message(_answer(params), params["model"])

            def stream(self, **params: Any) -> Any:
                return _Stream(self.create(**params))

        self.messages = Messages()

    def ready(self) -> bool:
        return self.key


class _Stream:
    def __init__(self, msg: Any) -> None:
        self.msg = msg

    def __enter__(self) -> _Stream:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def __iter__(self) -> Any:
        return iter(())

    def get_final_message(self) -> Any:
        return self.msg


class Seat:
    """The seat's answers: nothing in its page store, a matter record, the matter's parties, chron facts."""

    def __init__(self, record: dict[str, Any] | None = None, privilege: dict[str, Any] | None = None,
                 pages_left: int = 1000, errors: list[str] | None = None) -> None:  # fmt: skip
        self.record, self.privilege, self.pages_left, self.errors = record, privilege, pages_left, errors or []
        self.asked: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if op == "handover_row":  # the row still the workspace's (still_ours.Gate, before each paid call)
            return {"ok": True, "row": {"id": args["owed_id"]}}
        if op == "matter_record":
            if self.record is None:
                return {"ok": False, "error": "no_such_op"}
            return {"ok": True, "record": self.record, "privilege": self.privilege, "errors": self.errors}
        if op == "matter_parties":
            Path(args["dest"]).write_text(json.dumps({"parties": [{"name": "Robin Example", "side": "client"}]}))
            return {"ok": True}
        if op == "chron_facts":
            return {"ok": True, "limits": {"pages_left": self.pages_left, "overage": ""}, "covered": []}
        return {"ok": False, "error": "no_such_op"}


RECORD = {"matter_number": "INV-0001", "client_name": "Robin Example", "client_names": ["Robin Example"],
          "client_emails": ["robin@mail.example"], "insurer": "Invented Mutual", "date_of_loss": "2025-01-02",
          "claim_number": "CLM-777", "responsible_attorney": "A. Counsel", "defense_counsel": None}  # fmt: skip
PRIVILEGE = {"firm_domains": ["firm.example"], "consumer_domains": ["mail.example"]}


def _eml(sender: str, to: str, *attachments: tuple[str, bytes]) -> bytes:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Invented subject", sender, to
    msg.set_content("Invented body text.")
    for name, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return bytes(msg)


def _row(
    tmp: Path, files: dict[str, bytes], row_id: str = "row1", work_kind: str = "drafting", cap: float = 10.0
) -> Path:
    home = tmp / "workrunner" / row_id
    matter = home / "inputs" / "matter"
    matter.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (matter / name).parent.mkdir(parents=True, exist_ok=True)
        (matter / name).write_bytes(data)
    (home / "cap_usd").write_text(f"{cap:.2f}\n")
    return home


def _go(home: Path, client: FakeClient, seat: Any = None, work_kind: str = "drafting", cap: float = 10.0,
        deadline: float | None = None) -> dict[str, Any]:  # fmt: skip
    row = {"id": home.name, "matter_id": "m-1", "envelope": {"work_kind": work_kind}}
    return PM.prepare(home, home / "inputs" / "matter", seat if seat is not None else Seat(RECORD, PRIVILEGE),
                      row, cap, client=client, tools=FakeTools(), render=lambda _p, _n, _name: B64,
                      deadline=deadline)  # fmt: skip


def _allow(home: Path, usd: float, before: float = 0.0) -> None:
    (home / PR.ALLOWANCE).write_text(json.dumps({"allowance_usd": usd, "reads_before_usd": before}))


def _index(home: Path) -> dict[str, Any]:
    return json.loads((home / "prepared" / "index.json").read_text())


def _file(home: Path, name: str) -> dict[str, Any]:
    return next(f for f in _index(home)["files"] if f["name"] == name)


def _vision(client: FakeClient) -> list[str]:
    return [c for c in client.calls if c.startswith("batch:p")]


def test_a_two_page_scan_is_read_once_and_a_second_prepare_on_the_matter_makes_no_call(tmp_path: Path) -> None:
    files = {"f1 Scan.pdf": fake_pdf("", "")}
    first, client = _row(tmp_path, files), FakeClient()
    assert _go(first, client)["state"] == "ready"
    assert len(_vision(client)) == 2
    got = _file(first, "Scan.pdf")
    assert got["read"] == [1, 2] and got["no_text"] == [] and got["file_id"] == "f1"
    assert SCAN in (first / "prepared" / got["text"]).read_text()
    again = FakeClient()
    second = _row(tmp_path, files, "row2")  # a second row on the same matter
    assert _go(second, again)["state"] == "ready" and again.calls == []
    assert _file(second, "Scan.pdf")["read"] == [1, 2]


def test_the_spend_is_one_line_and_nothing_page_bearing_is_under_the_row(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", PAGE), "f2 Photo.png": b"\x89PNG invented" * 500})
    end = _go(home, FakeClient())
    runs = list((home / "worker-runs").glob("prepare-*.json"))
    assert len(runs) == 1
    lines = runs[0].read_text().splitlines()
    assert len(lines) == 1 and end["spent_usd"] > 0
    assert json.loads(lines[0])["total_cost_usd"] == pytest.approx(end["spent_usd"])
    split = json.loads(lines[0])["modelUsage"]  # by model, which delivery's cleanup would take with the ledger
    assert split and sum(m["costUSD"] for m in split.values()) == pytest.approx(end["spent_usd"], abs=1e-4)
    kept = {p.relative_to(home / "prepared").parts[0] for p in (home / "prepared").rglob("*") if p.is_file()}
    assert kept <= {"text", "summary", "word", "index.json", "record.json", "READY"}
    assert not [p for p in home.rglob("*") if p.suffix.lower() in (".png", ".jpg") and "inputs" not in p.parts]
    assert (tmp_path / "workrunner" / ".matter" / "row1" / "records" / "manifest.json").is_file()


def test_a_changed_file_alone_is_read_again(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf(""), "f2 Other.pdf": fake_pdf("")})
    _go(home, FakeClient())
    again = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", ""), "f2 Other.pdf": fake_pdf("")}, "row2")
    client = FakeClient()
    _go(again, client)
    sha = hashlib.sha256(fake_pdf("", "")).hexdigest()
    assert _vision(client) == [f"batch:p{sha[:20]}-p1", f"batch:p{sha[:20]}-p2"]


def test_over_the_ceiling_nothing_is_paid_and_every_unread_page_is_listed_for_the_worker(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf(*[""] * 40)})
    client = FakeClient()
    end = _go(home, client, cap=0.02)
    assert end["state"] == "ready" and client.calls == [] and end["spent_usd"] == 0
    assert _file(home, "Scan.pdf")["no_text"] == list(range(1, 41))
    assert not (home / "worker-runs").exists()


def test_a_chronology_over_its_ceiling_or_its_page_allowance_ends_before_any_spend(tmp_path: Path) -> None:
    over = _row(tmp_path, {"f1 Scan.pdf": fake_pdf(*[""] * 40)})
    client = FakeClient()
    assert _go(over, client, work_kind="medchron", cap=0.02)["code"] == PM.OVER and client.calls == []
    short = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}, "row2")
    end = _go(short, client, Seat(RECORD, PRIVILEGE, pages_left=1), work_kind="medchron")
    assert end == {"state": "failed", "marker": "needs_smd:waiting_allowance", "spent_usd": 0, "code": PM.WAITING}
    assert client.calls == [] and not (short / "prepared" / "READY").exists()


def test_no_key_fails_with_its_code(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    end = _go(home, FakeClient(key=False))
    assert end["state"] == "failed" and end["code"] == "no_client_key"


def test_a_locked_pdf_is_listed_not_read(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    doc.new_page()
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o-invented", user_pw="u-invented")
    home = _row(tmp_path, {"f1 Locked.pdf": locked})
    _go(home, FakeClient())
    got = _file(home, "Locked.pdf")
    assert got["not_read"] == PL.LOCKED and got["text"] is None


def test_an_email_attachment_and_duplicate_bytes(tmp_path: Path) -> None:
    scan = fake_pdf("")
    mail = _eml("clinic@clinic.example", "intake@firm.example", ("Bill.pdf", scan))
    home = _row(tmp_path, {"e1 Records.eml": mail, "f1 Copy.pdf": scan})
    client = FakeClient()
    _go(home, client)
    assert len(_vision(client)) == 1  # the same bytes are read once
    names = {f["name"]: f for f in _index(home)["files"]}
    attached = names["Records - Bill.pdf"]
    assert attached["file_id"] == "e1#1" and attached["read"] == [1]
    copy = names["Copy.pdf"]
    assert copy["duplicate_of"] == "Records - Bill.pdf" and copy["read"] == [1]
    assert names["Records.eml"]["read"] == [1] and not names["Records.eml"].get("walled")


def test_a_walled_email_has_no_text_and_a_read_of_it_is_refused(tmp_path: Path) -> None:
    mail = _eml("robin@mail.example", "lawyer@firm.example", ("Note.pdf", fake_pdf("")))
    home = _row(tmp_path, {"e1 Client Note.eml": mail})
    client = FakeClient()
    _go(home, client)
    names = {f["name"]: f for f in _index(home)["files"]}
    for name in ("Client Note.eml", "Client Note - Note.pdf"):
        assert names[name]["walled"] is True and names[name]["text"] is None and names[name]["summary"] is None
    assert client.calls == [] and not list((home / "prepared" / "text").iterdir())
    _allow(home, 5.0)
    assert PO.read_pages(home, "Client Note - Note.pdf", [1], client=FakeClient()) == {"ok": False, "error": "walled"}


def test_with_no_privilege_settings_every_saved_email_is_walled(tmp_path: Path) -> None:
    mail = _eml("clinic@clinic.example", "intake@firm.example")
    home = _row(tmp_path, {"e1 Records.eml": mail})
    _go(home, FakeClient(), Seat(None))
    assert _file(home, "Records.eml")["walled"] is True
    assert json.loads((home / "prepared" / "record.json").read_text())["claim_number"] is None


@pytest.mark.parametrize(
    ("error", "said_as"), [("DemandConfigError", ["unread"]), ("missing", ["missing"]), (None, [])]
)
def test_smd_is_told_when_the_privilege_settings_are_missing_or_do_not_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str | None, said_as: list[str]
) -> None:
    """Settings missing or unread hold out every saved email, so SMD is told which; settings that read say nothing."""

    class Answered(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            return {**got, "privilege_error": error} if op == "matter_record" else got

    said: list[str] = []
    monkeypatch.setattr(PM, "smd_page", said.append)
    home = _row(tmp_path, {"e1 Records.eml": _eml("clinic@clinic.example", "intake@firm.example")})
    _go(home, FakeClient(), Answered(RECORD, None if error else PRIVILEGE))
    assert bool(_file(home, "Records.eml").get("walled")) is bool(error)
    assert said == [f"monitor {home.name} privilege_settings_{word}" for word in said_as]


def test_record_json_carries_the_seats_record(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(PAGE)})
    _go(home, FakeClient())
    got = json.loads((home / "prepared" / "record.json").read_text())
    assert got["claim_number"] == "CLM-777" and got["insurer"] == "Invented Mutual"
    assert got["date_of_loss"] == "2025-01-02" and got["parties"][0]["side"] == "client"
    assert "_privilege" not in got


def test_a_renamed_word_file_in_a_subfolder_is_copied_byte_for_byte(tmp_path: Path) -> None:
    data = fake_docx("Invented draft words.")
    home = _row(tmp_path, {"Drafts/w9 Final Brief v3.docx": data})
    _go(home, FakeClient())
    got = _file(home, "Final Brief v3.docx")
    copied = home / "prepared" / got["word"]
    assert copied.parent.name == "word" and hashlib.sha256(copied.read_bytes()).hexdigest() == got["sha256"]
    assert got["sha256"] == hashlib.sha256(data).hexdigest() and got["modified"]


def test_a_word_file_named_as_an_old_one_is_read(tmp_path: Path) -> None:
    docx = pytest.importorskip("docx", reason="the Word reader's library is the tasks venv's")
    doc, out = docx.Document(), io.BytesIO()
    doc.add_paragraph("Invented draft words.")
    doc.save(out)
    home = _row(tmp_path, {"Drafts/w9 Final Brief.doc": out.getvalue()})
    _go(home, FakeClient())
    assert not _file(home, "Final Brief.doc").get("not_read")


@pytest.mark.parametrize("changed", [True, False])
def test_work_begun_before_the_matter_was_prepared_is_not_based_on_prepares_newer_copy(
    tmp_path: Path, changed: bool
) -> None:
    """Prepare runs beside the lead, and its Word copy stands in place of the one laid out with the request.
    FALSIFIER: leave the record out and work made from the older copy passes as made from the firm's edit."""
    from document_deliverables.support import result_check

    was, now = fake_docx("Invented draft words."), fake_docx("Invented draft words, the firm's edit.")
    home = _row(tmp_path, {"w9 Final Brief.docx": now if changed else was})
    row = {"id": home.name, "matter_id": "m-1", "delivered": [{"file_id": "w9", "name": "Final Brief.docx"}]}
    (home / "inputs" / "delivered").mkdir()
    (home / "inputs" / "delivered" / "Final Brief.docx").write_bytes(was)
    (home / "made.docx").write_bytes(fake_docx("Invented draft words, and ours."))
    result = {"form": "revision", "files": [{"path": str(home / "made.docx"), "file_id": "w9"}]}
    PM.prepare(home, home / "inputs" / "matter", Seat(RECORD, PRIVILEGE), row, 10.0, client=FakeClient(),
               tools=FakeTools(), render=lambda _p, _n, _name: B64)  # fmt: skip
    prep = result_check.prepared(home)
    assert prep is not None and [e["file_id"] for e in prep.word_files()] == ["w9"]
    _files, found = result_check.resolve(home, row, result, prep, home.name)
    assert [f["code"] for f in found] == (["base_not_live"] if changed else [])


def test_a_summary_keeps_only_lines_whose_figures_are_on_their_page(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(PL, "SUMMARY_MIN_CHARS", 300)
    home = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(" ".join([PAGE] * 3)), "f2 Short.pdf": fake_pdf(PAGE)})
    _go(home, FakeClient())
    got = _file(home, "Notes.pdf")
    text = (home / "prepared" / got["summary"]).read_text()
    assert "03/04/2025" in text and "9,999" not in text
    assert _file(home, "Short.pdf")["summary"] is None  # under the threshold: its text is enough


def test_the_read_cli_reads_just_the_named_pages_directly_within_the_allowance(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf(*[""] * 40)})
    _go(home, FakeClient(), cap=0.02)  # nothing read: every page no_text
    _allow(home, 5.0)
    client = FakeClient()
    got = PO.read_pages(home, "Scan.pdf", [3, 4, 9], client=client, render=lambda _p, _n, _name: B64)
    assert got["ok"] and got["read"] == [3, 4, 9] and client.calls == ["direct"] * 3
    entry = _file(home, "Scan.pdf")
    assert entry["read"] == [3, 4, 9] and 3 not in entry["no_text"]
    runs = home / "worker-runs"  # each page reserved (its .given) before its call and settled after it
    assert sorted(p.name for p in runs.glob("read-*")) == [
        f"read-{n}.{x}" for n in (1, 2, 3) for x in ("given", "json")
    ]
    assert PR.spent_on(home, "read-") == pytest.approx(got["spent_usd"]) and got["spent_usd"] > 0
    _allow(home, 0.0)
    assert PO.read_pages(home, "Scan.pdf", [5], client=client)["error"] == "read_allowance_spent"
    # A second worker after a send-back: its own fresh allowance, the first worker's reads already counted.
    _allow(home, 5.0, PR.spent_on(home, "read-"))
    assert PO.read_pages(home, "Scan.pdf", [5], client=client, render=lambda _p, _n, _name: B64)["read"] == [5]
    (home / PR.ALLOWANCE).unlink()
    assert PO.read_pages(home, "Scan.pdf", [6], client=client)["error"] == "no_read_allowance"


def test_parse_pages_and_purge_and_probe(tmp_path: Path) -> None:
    assert PO.parse_pages("3-5,9") == [3, 4, 5, 9]
    with pytest.raises(ValueError):
        PO.parse_pages("5-3")
    kept = tmp_path / PR.CACHE / "m-1" / "summary" / "x.md"
    kept.parent.mkdir(parents=True)
    kept.write_text("invented")
    assert PM.probe(tmp_path, "m-1") and PM.purge(tmp_path, "m-1") == 1 and PM.probe(tmp_path, "m-1") == []


def test_a_prepare_again_ends_on_one_line_row_tools_reads(tmp_path: Path, monkeypatch: Any) -> None:
    from document_deliverables.seat.calls import seat_calls

    home = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(PAGE)})
    inner = Seat(RECORD, PRIVILEGE)

    class FakeSeat:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_row":
                return {
                    "ok": True,
                    "row": {"id": args["owed_id"], "matter_id": "m-1", "envelope": {"work_kind": "drafting"}},
                }
            return inner(op, args)

    monkeypatch.setattr(seat_calls, "RealSeat", FakeSeat)
    monkeypatch.setattr(PM, "_client", lambda _c: FakeClient())
    monkeypatch.setattr(PM.CR, "Poppler", FakeTools)
    assert PM.again(home, "hermes-invented", tmp_path) == "ready"
    monkeypatch.setattr(PM, "_client", lambda _c: FakeClient(key=False))
    (home / "prepared" / "READY").unlink()
    assert PM.again(home, "hermes-invented", tmp_path) == "failed:no_client_key"


def test_the_seat_op_reads_the_record_and_the_privilege_settings_in_the_tasks_venv() -> None:
    from document_deliverables.seat.calls.seat_matter_record import MatterRecordOps

    class Ops(MatterRecordOps):
        layout = {"TASKS_PYTHON": "/invented/python"}
        argv: list[str] = []

        def _root(self, argv: list[str]) -> Any:
            self.argv = argv
            return SimpleNamespace(stdout=b'@@SEAT@@{"ok": true, "record": {}, "privilege": null}\n')

        @staticmethod
        def _payload(stdout: bytes) -> dict[str, Any]:
            return json.loads(stdout.decode().split("@@SEAT@@", 1)[1])

    ops = Ops()
    assert ops.op_matter_record("m-1") == {"ok": True, "record": {}, "privilege": None}
    assert ops.argv[0] == "/invented/python" and ops.argv[4] == "m-1" and "claim_number" in ops.argv[5]


def test_the_ceiling_counts_every_spend_on_the_row_and_a_worker_that_left_no_result(tmp_path: Path) -> None:
    runs = tmp_path / "worker-runs"
    runs.mkdir()
    (runs / "prepare-1.json").write_text('{"total_cost_usd": 1.0}\n')
    assert PR.prepare_ceiling(tmp_path, 10.0) == pytest.approx(4.0)  # half the cap, less prepare's own
    (runs / "worker-1.json").write_text('{"total_cost_usd": 2.0}\n')
    (runs / "worker-1.given").write_text("3.00\n")  # its run reported: counted as reported
    (runs / "worker-2.given").write_text("5.00\n")  # killed before it wrote anything: counted whole
    assert PR.row_spent(tmp_path) == pytest.approx(8.0)
    assert PR.prepare_ceiling(tmp_path, 10.0) == pytest.approx(2.0)
    (runs / "worker-3.given").write_text("4.00\n")
    assert PR.prepare_ceiling(tmp_path, 10.0) == 0.0


def test_a_row_with_no_matter_or_no_files_is_ready_with_an_empty_index(tmp_path: Path) -> None:
    empty = _row(tmp_path, {})
    assert _go(empty, FakeClient())["state"] == "ready"
    assert (empty / "prepared" / "READY").exists() and _index(empty)["files"] == []
    none = tmp_path / "workrunner" / "row2"
    end = PM.prepare(
        none, none / "inputs" / "matter", Seat(RECORD, PRIVILEGE), {"id": "row2"}, 10.0, client=FakeClient()
    )
    assert end["state"] == "ready" and (none / "prepared" / "READY").exists() and _index(none)["files"] == []


def test_a_twenty_dollar_row_reads_its_300_scanned_pages(tmp_path: Path) -> None:
    home = _row(tmp_path, {f"f{k} Scan {k}.pdf": fake_pdf(*[" " * k] * 30) for k in range(10)}, cap=20.0)
    client = FakeClient()
    assert _go(home, client, cap=20.0)["state"] == "ready"
    assert len(_vision(client)) == 300
    assert all(f["no_text"] == [] for f in _index(home)["files"])


def test_past_the_ceiling_the_named_file_then_the_newest_are_read_first(tmp_path: Path) -> None:
    import os

    files = {"f1 Old Notes.pdf": fake_pdf("", "", ""), "f2 New Notes.pdf": fake_pdf("", "", "", PAGE),
             "f3 Named Report.pdf": fake_pdf("", "", "", PAGE + " Named.")}  # fmt: skip
    home = _row(tmp_path, files)
    for name, when in (
        ("f1 Old Notes.pdf", 1_000_000),
        ("f2 New Notes.pdf", 3_000_000),
        ("f3 Named Report.pdf", 2_000),
    ):
        os.utime(home / "inputs" / "matter" / name, (when, when))
    (home / "inputs" / "request").mkdir()
    (home / "inputs" / "request" / "request.txt").write_text("Please use the named report for this.")
    client = FakeClient()
    _go(home, client, cap=0.1)  # half is $0.05: four pages at the projected page price
    assert _file(home, "Named Report.pdf")["no_text"] == []
    assert _file(home, "New Notes.pdf")["no_text"] == [2, 3]
    assert _file(home, "Old Notes.pdf")["no_text"] == [1, 2, 3] and len(_vision(client)) == 4


def test_a_chronology_the_size_of_the_largest_measured_one_fits_its_cap(tmp_path: Path) -> None:
    # 509 pages: the measured update in runners/tasks/tests/test_medchron_windows.py; the chronology kind's cap is
    # packs/law_ca/kinds/medical_chronology/kind.toml cap_micros.
    import tomllib

    cap = tomllib.loads((Path(PM.__file__).parents[2] / "packs/law_ca/kinds/medical_chronology/kind.toml").read_text())
    usd = int(cap["cost"]["cap_micros"]) / 1_000_000
    sizes = (96, 78, 131, 140, 64)
    home = _row(tmp_path, {f"f{k} Records {k}.pdf": fake_pdf(*[""] * n) for k, n in enumerate(sizes)}, cap=usd)
    client = FakeClient()
    end = _go(home, client, work_kind="medchron", cap=usd)
    assert end["state"] == "ready" and len(_vision(client)) == sum(sizes) == 509


def test_an_unreachable_seat_leaves_no_ready_and_no_walled_index(tmp_path: Path) -> None:
    def gone(op: str, _args: dict[str, Any]) -> dict[str, Any]:
        raise OSError("connection refused")

    home = _row(tmp_path, {"e1 Records.eml": _eml("clinic@clinic.example", "intake@firm.example")})
    end = _go(home, FakeClient(), gone)
    assert end["state"] == "continue" and end["marker"] == "prepare.unreachable.matter_record"
    assert not (home / "prepared" / "READY").exists() and not (home / "prepared" / "index.json").exists()

    class StoreDown(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "page_readings":
                return {"ok": False, "error": "seat_unreachable:no page readings from the seat"}
            return super().__call__(op, args)

    scan = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")}, "row2")
    client = FakeClient()
    assert _go(scan, client, StoreDown(RECORD, PRIVILEGE))["marker"] == "prepare.unreachable.page_store"
    assert client.calls == [] and not (scan / "prepared" / "READY").exists()


def test_a_cancelled_batchs_cost_is_on_the_row(tmp_path: Path, monkeypatch: Any) -> None:
    import time

    monkeypatch.setattr(PM, "MIN_WINDOW_S", 0.0)
    monkeypatch.setattr(PR.Reader, "poll_s", 0.05)
    client = FakeClient()
    type(client.messages.batches).retrieve = lambda self, bid: SimpleNamespace(id=bid, processing_status="in_progress")
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    end = _go(home, client, deadline=time.monotonic() + 0.3)
    assert end["state"] == "continue" and not (home / "prepared" / "READY").exists()  # the wall reached
    assert _file(home, "Scan.pdf")["no_text"] == [1] and not list((home.parent / "prepared-cache").rglob("batch-*"))
    assert end["spent_usd"] > 0
    assert PR.spent_on(home, "prepare-") == pytest.approx(end["spent_usd"])


PRINTED = ("From: Counsel <a@firm.example>\nSent: Monday\nTo: Robin <robin@mail.example>\n"
           "Subject: invented advice\n\nInvented privileged advice body.")  # fmt: skip


@pytest.mark.parametrize("seat", [Seat(None), Seat(RECORD, None), Seat(RECORD, PRIVILEGE)])
def test_a_printed_email_is_walled_with_or_without_privilege_settings(tmp_path: Path, seat: Seat) -> None:
    home = _row(tmp_path, {"f1 Printed.pdf": fake_pdf(PRINTED)})
    _go(home, FakeClient(), seat)
    got = _file(home, "Printed.pdf")
    assert got["walled"] and not got.get("text")


def test_a_failed_client_contact_read_walls_every_saved_email(tmp_path: Path) -> None:
    seat = Seat(RECORD, PRIVILEGE, errors=["client contact: HTTPError: invented"])
    home = _row(tmp_path, {"e1 Records.eml": _eml("clinic@clinic.example", "intake@firm.example")})
    _go(home, FakeClient(), seat)
    assert _file(home, "Records.eml")["walled"]
    ok = _row(tmp_path, {"e1 Records.eml": _eml("clinic@clinic.example", "intake@firm.example")}, "row2")
    _go(ok, FakeClient(), Seat(RECORD, PRIVILEGE))
    assert not _file(ok, "Records.eml").get("walled")  # the same email, the client set known: a record


def test_a_page_read_on_demand_that_is_a_printed_email_walls_its_file(tmp_path: Path, monkeypatch: Any) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")})
    _go(home, FakeClient(), cap=0.02)
    _allow(home, 5.0)
    monkeypatch.setitem(globals(), "_answer", lambda _params: PRINTED)
    got = PO.read_pages(home, "Scan.pdf", [1], client=FakeClient(), render=lambda _p, _n, _name: B64)
    assert got == {"ok": False, "error": "walled"}
    entry = _file(home, "Scan.pdf")
    assert entry["walled"] and not entry.get("text") and not list((home / "prepared" / "text").glob("*"))
    assert PR.spent_on(home, "read-") > 0  # the read that showed it is still paid for


def test_a_read_on_demand_reads_at_most_its_bound_and_says_what_is_left(tmp_path: Path) -> None:

    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf(*[""] * 30)})
    _go(home, FakeClient(), cap=0.02)
    _allow(home, 5.0)
    got = PO.read_pages(home, "Scan.pdf", list(range(1, 26)), client=FakeClient(), render=lambda _p, _n, _name: B64)
    assert got["read"] == list(range(1, PO.READ_MAX_PAGES + 1)) and got["left"] == list(range(21, 26))


def test_a_read_on_demand_holds_the_rows_read_lock(tmp_path: Path) -> None:
    import fcntl
    import os

    home = tmp_path / "row1"
    with PO.read_lock(home):
        fd = os.open(home / "worker-runs" / PO.LOCK, os.O_RDWR)
        with pytest.raises(BlockingIOError):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.close(fd)


def test_a_chronology_with_a_page_unread_is_asked_again_then_fails(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Records.pdf": fake_pdf("", "")}, work_kind="medchron")
    client = FakeClient()
    client.refused = {c for c in (f"{PR._rid({'sha256': hashlib.sha256(fake_pdf('', '')).hexdigest()})}-p2",)}
    first = _go(home, client, work_kind="medchron")
    assert first["state"] == "continue" and not (home / "prepared" / "READY").exists()
    second = _go(home, client, work_kind="medchron")
    assert second == {**second, "state": "failed", "code": "pages_unread"}
    assert not (home / "prepared" / "READY").exists()


def test_a_refused_page_is_still_billed(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    client = FakeClient()
    client.refused = {f"{PR._rid({'sha256': hashlib.sha256(fake_pdf('')).hexdigest()})}-p1"}
    end = _go(home, client)
    assert len(_vision(client)) == 2 and _file(home, "Scan.pdf")["no_text"] == [1]  # asked, then asked once again
    assert end["spent_usd"] > 0 and PR.spent_on(home, "prepare-") == pytest.approx(end["spent_usd"])


def test_every_group_is_submitted_before_one_wait(tmp_path: Path, monkeypatch: Any) -> None:
    import time

    monkeypatch.setattr(PM, "MIN_WINDOW_S", 0.0)
    monkeypatch.setattr(PR.Reader, "poll_s", 0.05)
    monkeypatch.setattr(PR.Reader, "group_bytes", 1)  # one page a batch
    client = FakeClient()
    asked: list[str] = []
    batches = type(client.messages.batches)
    batches.retrieve = lambda self, bid: (asked.append(bid), SimpleNamespace(id=bid, processing_status="in_progress"))[
        1
    ]
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "", "")})
    start = time.monotonic()
    end = _go(home, client, deadline=start + 0.5)
    assert len(client.messages.batches.held) == 3 and time.monotonic() - start < 2.0
    assert set(asked) == {"b1", "b2", "b3"}  # every group submitted, each looked at without a wait, then one wait
    assert end["spent_usd"] > 0 and _file(home, "Scan.pdf")["no_text"] == [1, 2, 3]  # cancelled, and charged


def test_the_same_page_twice_is_one_request(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    (home / "inputs" / "matter" / "f1 Scan.pdf").write_bytes(fake_pdf(""))
    purse, client = PR.Purse(5.0, lambda: None), FakeClient()
    reader = PR.Reader(tmp_path / "work", "m-1", client, purse, tmp_path / "store", lambda _p, _n, _name: B64)
    entry = {"sha256": "ab" * 32, "name": "Scan.pdf", "_path": str(home / "inputs" / "matter" / "f1 Scan.pdf")}
    got, waiting = reader.pages([(entry, 1), (dict(entry), 1)], 60.0, batched=True)
    assert len(_vision(client)) == 1 and list(got) == [("ab" * 32, 1)] and not waiting


def test_the_page_picture_is_named_by_the_rows_own_id_never_the_file(tmp_path: Path) -> None:
    names: list[str] = []
    home = _row(tmp_path, {"f1 Robin Example Records.pdf": fake_pdf("")})
    row = {"id": home.name, "matter_id": "m-1", "envelope": {"work_kind": "drafting"}}
    PM.prepare(home, home / "inputs" / "matter", Seat(RECORD, PRIVILEGE), row, 10.0, client=FakeClient(),
               tools=FakeTools(), render=lambda _p, _n, name: (names.append(name), B64)[1])  # fmt: skip
    assert names and all(n.startswith("p") and "Robin" not in n for n in names)


def test_a_second_row_on_the_matter_resumes_the_first_rows_batch_unpaid(tmp_path: Path, monkeypatch: Any) -> None:
    import time

    monkeypatch.setattr(PM, "MIN_WINDOW_S", 0.0)
    monkeypatch.setattr(PR.Reader, "poll_s", 0.05)
    client = FakeClient()
    batches = type(client.messages.batches)
    status = {"now": "in_progress"}
    batches.retrieve = lambda self, bid: SimpleNamespace(id=bid, processing_status=status["now"])
    first = _row(tmp_path, {"f1 Records.pdf": fake_pdf("", "")}, work_kind="medchron")
    assert _go(first, client, work_kind="medchron", deadline=time.monotonic() + 0.3)["state"] == "continue"
    status["now"] = "ended"
    second = _row(tmp_path, {"f1 Records.pdf": fake_pdf("", "")}, "row2", work_kind="medchron")
    assert _go(second, client, work_kind="medchron")["state"] == "ready"
    assert len(client.messages.batches.held) == 1 and _file(second, "Records.pdf")["no_text"] == []


def test_a_cite_whose_file_name_holds_parentheses_is_kept(tmp_path: Path) -> None:
    entry = {"name": "Records (copy 2).pdf", "_pages": {1: "Seen 03/04/2025."}}
    assert PL.checked("Visit on 03/04/2025. (Records (copy 2).pdf, page 1)", entry).strip()
    assert not PL.checked("Visit on 03/04/2025. (Other.pdf, page 1)", entry).strip()


def test_a_kept_summary_placed_for_a_renamed_copy_cites_the_new_name(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(PL, "SUMMARY_MIN_CHARS", 300)
    data = fake_pdf(" ".join([PAGE] * 3))
    _go(_row(tmp_path, {"f1 Notes.pdf": data}), FakeClient())
    home = _row(tmp_path, {"f9 Renamed Notes.pdf": data}, "row2")
    client = FakeClient()
    _go(home, client)
    text = (home / "prepared" / _file(home, "Renamed Notes.pdf")["summary"]).read_text()
    assert "(Renamed Notes.pdf, page 1)" in text and "(Notes.pdf" not in text and client.calls == []


def test_a_word_file_with_no_id_is_still_copied(tmp_path: Path) -> None:
    home = _row(tmp_path, {"Letter.docx": fake_docx("Invented letter words.")})
    _go(home, FakeClient())
    got = _file(home, "Letter.docx")
    assert got.get("word") and (home / "prepared" / got["word"]).is_file()


def test_a_killed_prepare_is_counted_at_its_whole_ceiling(tmp_path: Path, monkeypatch: Any) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    monkeypatch.setattr(PM, "settle", lambda *_a: None)  # killed before it settled
    _go(home, FakeClient())
    assert sorted(p.name for p in (home / "worker-runs").iterdir()) == ["prepare-1.given"]
    assert PR.prepare_ceiling(home, 10.0) == 0.0 and PR.row_spent(home) == pytest.approx(5.0)


def test_the_index_carries_the_firms_timezone_as_the_seat_gives_it(tmp_path: Path) -> None:
    class SeatWith(Seat):
        zone: Any = "America/Denver"

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            return {**got, "timezone": self.zone} if op == "matter_record" else got

    home = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(PAGE)})
    _go(home, FakeClient(), SeatWith(RECORD, PRIVILEGE))
    assert _index(home)["timezone"] == "America/Denver"
    assert "timezone" not in json.loads((home / "prepared" / "record.json").read_text())
    for zone in ("Not/AZone", None):  # never a guessed zone
        SeatWith.zone = zone
        other = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(PAGE)}, f"row-{zone}")
        _go(other, FakeClient(), SeatWith(RECORD, PRIVILEGE))
        assert _index(other)["timezone"] is None


def test_the_seat_reads_the_timezone_with_the_connectors_one_reader() -> None:
    from document_deliverables.seat.calls import seat_matter_record as SMR

    assert "authored_timezone()" in SMR.RECORD_SCRIPT and '"timezone": timezone' in SMR.RECORD_SCRIPT


@pytest.mark.parametrize(
    ("text", "privilege", "error"),
    [
        (None, None, "missing"),
        ("firm: [", None, "DemandConfigError"),
        ("firm: {slug: example, display_name: Example}\nattorneys: {}\n"
         "privilege: {firm_domains: [firm.example], consumer_domains: [mail.example]}\n",
         {"firm_domains": ["firm.example"], "consumer_domains": ["mail.example"]}, None),
    ],
)  # fmt: skip
def test_the_seat_tells_settings_that_fail_from_none_set_and_needs_no_papers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    text: str | None, privilege: Any, error: str | None,
) -> None:  # fmt: skip
    """The seat's own program, run here with its case system read replaced."""
    import sys

    from document_deliverables.seat.calls.seat_matter_record import RECORD_SCRIPT
    from tasks import hand_delivery
    from document_deliverables.seat.wire import seat
    from tasks.demand import facts

    if text is not None:
        (tmp_path / "demand-firm.yaml").write_text(text)
    monkeypatch.setenv("TASKS_DEMAND_INPUTS", str(tmp_path))
    monkeypatch.setattr(hand_delivery, "daemon_env", lambda _names: {})
    monkeypatch.setattr(seat, "open_seat", lambda _s: None)
    monkeypatch.setattr(facts, "read", lambda _s, _m: {})
    monkeypatch.setattr(sys, "argv", ["-c", "m-1", "matter_number"])
    exec(compile(RECORD_SCRIPT, "record_script", "exec"), {})  # noqa: S102 - runs the constant the seat runs, never outside text
    got = json.loads(capsys.readouterr().out.split("@@SEAT@@", 1)[1])
    assert (got["privilege"], got["privilege_error"]) == (privilege, error)


class RowSeat(Seat):
    """The row as the seat answers its refresh, turn by turn: ``open`` for its first ``open_for`` refreshes, then
    ``then`` (a seat refusal such as ``already_delivered``, or ``unreachable``)."""

    def __init__(self, open_for: int, then: str = "already_delivered") -> None:
        super().__init__(RECORD, PRIVILEGE)
        self.open_for, self.then, self.refreshes = open_for, then, 0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op != "handover_row":
            return super().__call__(op, args)
        self.asked.append(op)
        self.refreshes += 1
        if self.refreshes <= self.open_for:
            return {"ok": True, "row": {"id": args["owed_id"]}}
        if self.then == "unreachable":
            raise ConnectionError("invented: the seat did not answer")
        return {"ok": False, "error": self.then}


def _paid(client: FakeClient) -> list[str]:
    return [c for c in client.calls if c.startswith("batch:") or c == "direct"]


@pytest.mark.parametrize(("error", "ending"), [("already_delivered", "already_delivered"),
                                                ("not_the_workspaces", "handover_not_ours")])  # fmt: skip
def test_a_row_closed_before_its_first_paid_call_pays_nothing(tmp_path: Path, error: str, ending: str) -> None:
    """Delivered another way, or back with SMD, between prepare starting and its first batch: nothing is
    submitted and the run ends as a closed row ends. FALSIFIER: a purse whose gate never asks, and it pays."""
    home, client = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}), FakeClient()
    end = _go(home, client, RowSeat(open_for=0, then=error))
    assert (end["state"], end["code"]) == ("failed", ending) and _paid(client) == []
    assert not (home / "prepared" / "READY").exists()


def _two_batches(tmp_path: Path, monkeypatch: Any, name: str = "row1") -> tuple[Path, dict[str, bytes]]:
    monkeypatch.setattr(PL, "SUMMARY_MIN_CHARS", 300)
    monkeypatch.setattr(PM.still_ours, "EVERY_S", 0.0)
    files = {"f1 Scan.pdf": fake_pdf("", ""), "f2 Notes.pdf": fake_pdf(" ".join([PAGE] * 3))}
    return _row(tmp_path, files, name), files


def test_a_row_closed_mid_prepare_has_its_next_paid_call_refused(tmp_path: Path, monkeypatch: Any) -> None:
    """Open at the page batch, delivered another way before the summary batch: the pages were read, the summary
    is never asked for, nothing is marked ready. Left open, the same matter's summary batch IS submitted."""
    home, files = _two_batches(tmp_path, monkeypatch)
    client = FakeClient()
    end = _go(home, client, RowSeat(open_for=1))
    assert (end["state"], end["code"]) == ("failed", "already_delivered")
    assert len(_vision(client)) == 2 and [c for c in client.calls if c.startswith("batch:s")] == []
    assert not (home / "prepared" / "READY").exists()
    open_all = FakeClient()
    assert _go(_row(tmp_path / "open", files), open_all, RowSeat(open_for=99))["state"] == "ready"
    assert any(c.startswith("batch:s") for c in open_all.calls)


def test_an_unreadable_seat_at_the_paid_gate_waits_pays_nothing_and_closes_nothing(tmp_path: Path) -> None:
    """(a) The seat cannot say whether the row is still ours: nothing is paid, the run ends ``continue`` (offered
    again next tick), and nothing is asked of the seat that would close the row."""
    home, client = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}), FakeClient()
    seat = RowSeat(open_for=0, then="unreachable")
    end = _go(home, client, seat)
    assert end["state"] == "continue" and end["marker"] == "prepare.unreachable.still_ours" and _paid(client) == []
    assert not {"handover_end", "handover_deliver"} & set(seat.asked)


def _hold(home: Path, how: str) -> Path:
    """A person takes the row over, as bin/ops-supervisor ``held_by_person`` reads it: an ops-handoff task naming it,
    or a seat folder in the workspace's work tree. Returns what to remove to lift the hold."""
    ops = home.parent.parent
    if how == "task":
        task = ops / "inbox" / f"task-20261215T220000-{home.name}.md"
        task.parent.mkdir(parents=True, exist_ok=True)
        task.write_text(f"Invented hand work on {home.name}.\n")
        return task
    folder = ops / "work" / "invented-workspace" / "seat" / home.name
    folder.mkdir(parents=True)
    return folder


@pytest.mark.parametrize("how", ["task", "seat_folder"])
def test_a_row_held_then_released_waits_then_carries_on(tmp_path: Path, monkeypatch: Any, how: str) -> None:
    """(b) A person holds the row: no paid reading on the firm's key, the run ends ``continue`` and is not
    closed; with the hold lifted, the same row prepares in full. The Supervisor's own task is no hold."""
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "invented-workspace")
    home, client = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}), FakeClient()
    monitor = tmp_path / "inbox" / f"task-monitor-20261215T215900-{home.name}.md"
    monitor.parent.mkdir(parents=True, exist_ok=True)
    monitor.write_text(f"Invented monitor task for {home.name}.\n")
    lift = _hold(home, how)
    seat = Seat(RECORD, PRIVILEGE)
    end = _go(home, client, seat)
    assert (end["state"], end["marker"]) == ("continue", "prepare.held") and _paid(client) == []
    assert not {"handover_end", "handover_deliver"} & set(seat.asked)
    lift.unlink() if lift.is_file() else lift.rmdir()
    assert _go(home, client, seat)["state"] == "ready" and len(_vision(client)) == 2


def test_a_row_held_between_two_paid_calls_has_the_second_refused(tmp_path: Path, monkeypatch: Any) -> None:
    """Held after the page batch went: the summary batch is not submitted, and the run waits."""
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "invented-workspace")
    home, _files = _two_batches(tmp_path, monkeypatch)
    client = FakeClient()
    held: list[Path] = []

    class Holding(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_row" and not held:
                held.append(_hold(home, "task"))  # taken over by hand while the pages were read
            return super().__call__(op, args)

    end = _go(home, client, Holding(RECORD, PRIVILEGE))
    assert (end["state"], end["marker"]) == ("continue", "prepare.held")
    assert len(_vision(client)) == 2 and [c for c in client.calls if c.startswith("batch:s")] == []


def test_a_new_paid_call_site_is_refused_with_no_code_of_its_own(tmp_path: Path, monkeypatch: Any) -> None:
    """The class, not the instance: a paid call prepare never made, written here, through the reader prepare
    builds, is refused for a closed row without any check at its call site. FALSIFIER: Purse needs no gate."""
    home, client = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}), FakeClient()
    made: list[str] = []

    def new_step(reader: Any, *_a: Any, **_k: Any) -> Any:
        made.append("asked")
        reader.door(60.0, batched=False).call(PR.VISION, model=reader.vision_model, max_tokens=16,
                                              messages=[{"role": "user", "content": "invented"}])  # fmt: skip
        return PR._outcome("ready", "prepare.ready")

    monkeypatch.setattr(PM, "_prepare", new_step)
    end = _go(home, client, RowSeat(open_for=0))
    assert made == ["asked"] and (end["state"], end["code"]) == ("failed", "already_delivered")
    assert _paid(client) == []
    with pytest.raises(TypeError):
        PR.Purse(1.0)  # pyright: ignore[reportCallIssue] - no purse without the question
