"""The prepared matter (prepare_matter.py): read once, kept, walled, priced inside its ceiling.

Every file, name, address and figure here is invented. No seat, workspace or model is reached: the seat is a
dict of answers, the model a client answering in the SDK's shape with nonzero usage, a "PDF" chron_fakes' JSON.
"""

from __future__ import annotations

import hashlib
import json
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("jobs.stages.vision", reason="the jobs runner's page read")

from workrunner_adapters import prepare_layout as PL
from workrunner_adapters import prepare_matter as PM
from workrunner_adapters import prepare_reads as PR
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_docx, fake_pdf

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
                 pages_left: int = 1000) -> None:  # fmt: skip
        self.record, self.privilege, self.pages_left = record, privilege, pages_left
        self.asked: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if op == "matter_record":
            if self.record is None:
                return {"ok": False, "error": "no_such_op"}
            return {"ok": True, "record": self.record, "privilege": self.privilege}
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


def _row(tmp: Path, files: dict[str, bytes], row_id: str = "row1", lane: str = "drafting", cap: float = 10.0) -> Path:
    home = tmp / "workrunner" / row_id
    matter = home / "inputs" / "matter"
    matter.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (matter / name).parent.mkdir(parents=True, exist_ok=True)
        (matter / name).write_bytes(data)
    (home / "cap_usd").write_text(f"{cap:.2f}\n")
    return home


def _go(home: Path, client: FakeClient, seat: Any = None, lane: str = "drafting", cap: float = 10.0) -> dict[str, Any]:
    row = {"id": home.name, "matter_id": "m-1", "envelope": {"lane": lane}}
    return PM.prepare(home, home / "inputs" / "matter", seat if seat is not None else Seat(RECORD, PRIVILEGE),
                      row, cap, client=client, tools=FakeTools(), render=lambda _p, _n, _name: B64)  # fmt: skip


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
    assert _go(over, client, lane="medchron", cap=0.02)["code"] == PM.OVER and client.calls == []
    short = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("", "")}, "row2")
    end = _go(short, client, Seat(RECORD, PRIVILEGE, pages_left=1), lane="medchron")
    assert end == {"state": "failed", "marker": "needs_smd:waiting_allowance", "spent_usd": 0, "code": PM.WAITING}
    assert client.calls == [] and not (short / "prepared" / "READY").exists()


def test_no_key_fails_with_its_code(tmp_path: Path) -> None:
    home = _row(tmp_path, {"f1 Scan.pdf": fake_pdf("")})
    end = _go(home, FakeClient(key=False))
    assert end["state"] == "failed" and end["code"] == "workrunner_no_client_key"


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
    assert PM.read_pages(home, "Client Note - Note.pdf", [1], client=FakeClient()) == {"ok": False, "error": "walled"}


def test_with_no_privilege_settings_every_saved_email_is_walled(tmp_path: Path) -> None:
    mail = _eml("clinic@clinic.example", "intake@firm.example")
    home = _row(tmp_path, {"e1 Records.eml": mail})
    _go(home, FakeClient(), Seat(None))
    assert _file(home, "Records.eml")["walled"] is True
    assert json.loads((home / "prepared" / "record.json").read_text())["claim_number"] is None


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
    got = PM.read_pages(home, "Scan.pdf", [3, 4, 9], client=client, render=lambda _p, _n, _name: B64)
    assert got["ok"] and got["read"] == [3, 4, 9] and client.calls == ["direct"] * 3
    entry = _file(home, "Scan.pdf")
    assert entry["read"] == [3, 4, 9] and 3 not in entry["no_text"]
    assert len(list((home / "worker-runs").glob("read-*.json"))) == 1
    _allow(home, 0.0)
    assert PM.read_pages(home, "Scan.pdf", [5], client=client)["error"] == "read_allowance_spent"
    # A second worker after a send-back: its own fresh allowance, the first worker's reads already counted.
    _allow(home, 5.0, PR.spent_on(home, "read-"))
    assert PM.read_pages(home, "Scan.pdf", [5], client=client, render=lambda _p, _n, _name: B64)["read"] == [5]
    (home / PR.ALLOWANCE).unlink()
    assert PM.read_pages(home, "Scan.pdf", [6], client=client)["error"] == "no_read_allowance"


def test_spend_files_are_created_exclusively(tmp_path: Path) -> None:
    paths = {PR.record_spend(tmp_path, 0.5, "read") for _ in range(3)}
    assert sorted(p.name for p in paths) == ["read-1.json", "read-2.json", "read-3.json"]
    assert PR.spent_on(tmp_path, "read-") == pytest.approx(1.5)


def test_parse_pages_and_purge_and_probe(tmp_path: Path) -> None:
    assert PR.parse_pages("3-5,9") == [3, 4, 5, 9]
    with pytest.raises(ValueError):
        PR.parse_pages("5-3")
    kept = tmp_path / PR.CACHE / "m-1" / "summary" / "x.md"
    kept.parent.mkdir(parents=True)
    kept.write_text("invented")
    assert PM.probe(tmp_path, "m-1") and PM.purge(tmp_path, "m-1") == 1 and PM.probe(tmp_path, "m-1") == []


def test_the_prepare_cli_ends_on_one_line_ops_monitor_reads(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    from workrunner_adapters import seat_calls

    home = _row(tmp_path, {"f1 Notes.pdf": fake_pdf(PAGE)})
    inner = Seat(RECORD, PRIVILEGE)

    class FakeSeat:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_row":
                return {
                    "ok": True,
                    "row": {"id": args["owed_id"], "matter_id": "m-1", "envelope": {"lane": "drafting"}},
                }
            return inner(op, args)

    monkeypatch.setattr(seat_calls, "RealSeat", FakeSeat)
    monkeypatch.setattr(PM, "_client", lambda _c: FakeClient())
    monkeypatch.setattr(PM.CR, "Poppler", FakeTools)
    argv = ["prepare", "row1", "--seat-app", "hermes-invented", "--repo", str(tmp_path), "--home", str(home.parent)]
    assert PM.main(argv) == 0 and capsys.readouterr().out.strip().splitlines()[-1] == "ready"
    monkeypatch.setattr(PM, "_client", lambda _c: FakeClient(key=False))
    (home / "prepared" / "READY").unlink()
    PM.main(argv)
    assert capsys.readouterr().out.strip().splitlines()[-1] == "failed:workrunner_no_client_key"


def test_the_seat_op_reads_the_record_and_the_privilege_settings_in_the_jobs_venv() -> None:
    from workrunner_adapters.seat_matter_record import MatterRecordOps

    class Ops(MatterRecordOps):
        layout = {"JOBS_PYTHON": "/invented/python"}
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
