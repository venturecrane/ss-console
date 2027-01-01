"""Stand-ins for a chronology's seat, its records tools and its agent: no seat, workspace or model is reached.

A "PDF" here is a JSON document ``{"pages": [<page text>, ...]}``; a page whose text is empty has no text
layer. FakeTools reads it the way chron_records.Poppler reads a real one.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.worker import WorkerReply, WorkTask

TASK = "01HZZZZZZZZZZZZZZZZZZZZCHR"
TEXT = "Saguaro Valley Orthopedics. Patient Dana Whitcombe DOB 03/17/1984. Visit 03/04/2025, knee pain."
CHRON_ID = "chron-1"


def fake_pdf(*pages: str) -> bytes:
    return json.dumps({"pages": list(pages)}).encode()


def fake_docx(text: str) -> bytes:
    """A Word file with one paragraph: its document part, which is all the records doorway reads."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
        )
    return out.getvalue()


def fake_eml(*attachments: tuple[str, bytes]) -> bytes:
    """A saved email carrying the given attachments."""
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Records", "records@clinic.example", "firm@firm.example"
    msg.set_content("Records attached.")
    for name, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return bytes(msg)


#: The matter's files as the seat lists them: id -> (name, bytes).
MATTER = {
    "f1": ("Ortho Notes.pdf", fake_pdf(TEXT, TEXT, "")),
    "f2": ("PT Records.pdf", fake_pdf(TEXT, TEXT)),
}

#: An update's earlier delivery on the matter: id -> (name, bytes, folder).
DELIVERED = {
    CHRON_ID: ("Dana Whitcombe - Medical Chronology 01-02-26.docx", fake_docx("the chronology"), "fo-delivered"),
    "x1": ("Exhibit 1.pdf", fake_pdf(TEXT), "fo-delivered"),
}


class FakeTools:
    def __init__(self) -> None:
        self.rendered: list[tuple[str, int]] = []

    def _pages(self, pdf: Path) -> list[str]:
        return list(json.loads(pdf.read_bytes())["pages"])

    def page_count(self, pdf: Path) -> int:
        return len(self._pages(pdf))

    def page_texts(self, pdf: Path, count: int, work: Path) -> list[str]:
        return self._pages(pdf)[:count]

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        self.rendered.append((pdf.name, page))
        dest.write_bytes(b"\x89PNG fake " + str(page).encode())

    def cut(self, pieces: Any, dest: Path) -> None:
        dest.write_bytes(fake_pdf(*(self._pages(pdf)[p - 1] for pdf, pages in pieces for p in pages)))

    def weighs(self, pdf: Path, pages: list[int]) -> int:
        """What the pages carry: their share of the file."""
        return pdf.stat().st_size * len(pages) // max(len(self._pages(pdf)), 1)


class FakeWorker:
    """Each run costs ``cost`` micros; ``limit_on`` lists the runs (1-based) that meet a usage limit, and
    ``late_on`` those that find no time left before the wall."""

    def __init__(self, cost: int = 2_000, limit_on: tuple[int, ...] = (), late_on: tuple[int, ...] = ()) -> None:
        self.cost, self.limit_on, self.late_on, self.runs = cost, limit_on, late_on, 0

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        self.runs += 1
        if self.runs in self.limit_on:
            return WorkerReply(ok=False, usage_micros=0, error_code="usage_limit")
        if self.runs in self.late_on:
            return WorkerReply(ok=False, usage_micros=0, error_code="no_time_left")
        out = Path(task["out_dir"]) / "result.json"
        out.write_text(json.dumps({"read": True}))
        files = [{"name": "result.json", "path": str(out)}]
        return WorkerReply(ok=True, files=files, result={"read": True}, usage_micros=self.cost)


class ChronSeat:
    """The seat as a chronology's driver calls it; records every op, answers as the seat would."""

    def __init__(
        self,
        *,
        pages_left: int = 100,
        approved: int = 0,
        cap_usd: float = 450.0,
        budget_usd: float = 1750.0,
        cents_used: int = 0,
        update: bool = False,
        covered: list[str] | None = None,
    ) -> None:
        self.ops: list[str] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.pages_left, self.approved, self.cap_usd = pages_left, approved, cap_usd
        self.budget_usd, self.cents_used = budget_usd, cents_used
        self.update, self.covered = update, covered or []
        self.delivered: dict[str, Any] | None = None
        self.chronology = b"PK delivered chronology"
        #: What was filed on the matter: name -> bytes.
        self.filed: dict[str, bytes] = {}
        #: Test knobs: the library's examples, the request's words, files filed since, a file not pulled.
        self.examples = 1
        self.other_names: list[str] = []
        #: The matter's other client contacts, and the envelope's clients (default: Dana alone).
        self.more_clients: list[dict[str, Any]] = []
        self.units: list[dict[str, Any]] | None = None
        #: The pages left every read after the first (a cycle that turns mid-job); None: unchanged.
        self.pages_left_later: int | None = None
        #: The seat's ``chronology.treatment_gap_days`` (customer.yaml medchron); None: unset.
        self.gap_days: int | None = 45
        self.facts_read = 0
        #: The seat's delivery record step refuses pages past what the seat now allows (``over_allowance_unapproved``).
        self.deliver_refuses = False
        #: The pull fails with this code (``no_space``, or a connection's).
        self.pull_error = ""
        self.request_text = "Please prepare a medical chronology for this matter."
        self.extra: dict[str, tuple[str, bytes]] = {}
        self.unpulled: list[dict[str, str]] = [{"name": "Old Bill.pdf", "why": "refused"}]
        #: The seat's limits setting as the chronology reads it (``limit_crossings``): "" or "proceed".
        self.overage = ""

    def envelope(self) -> dict[str, Any]:
        env: dict[str, Any] = {
            "matter": {"id": "m-1", "number": "FX-0412", "title": ""},
            "units": self.units
            or [{"unit": "whitcombe", "client_name": "Dana Whitcombe", "surname": "Whitcombe", "dob": "03/17/1984"}],
            "incident": {"date": "2025-02-20", "source": "intake_document"},
            "requested_by": "a@firm.example",
            "request_ref": "<req-1@firm.example>",
        }
        if self.update:
            env["update"] = {"into": "delivered_chronology", "chronology_file_id": CHRON_ID}
            env["selection"] = {"include_file_ids": ["f2"]}
        return env

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        sends = op == "chron_deliver"
        self.ops.append(f"{op}:{'confirm' if args.get('confirm') else 'dry'}" if sends else op)
        self.calls.append((op, args))
        handler = getattr(self, f"op_{op}", None)
        return handler(**args) if handler else {"ok": False, "error": "no_such_op"}

    def op_envelope(self, task: str) -> dict[str, Any]:
        return {"ok": False, "error": "not_queued"}

    def op_chron_envelope(self, task: str) -> dict[str, Any]:
        return {"ok": True, "task": self.envelope()}

    def op_chron_facts(self, task: str, matter_id: str, request_ref: str, cap_usd: Any) -> dict[str, Any]:
        limits = {"cap_usd": self.cap_usd, "monthly_budget_usd": self.budget_usd, "month_cents_used": self.cents_used}
        self.facts_read += 1
        left = self.pages_left if self.facts_read == 1 or self.pages_left_later is None else self.pages_left_later
        limits |= {"pages_left": left, "authored": True, "overage": self.overage, "treatment_gap_days": self.gap_days}
        names = {
            "folder": "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY}",
            "chronology": "{CLIENT} - Medical Chronology {MM-DD-YY}.docx",
        }
        return {"ok": True, "limits": limits, "covered": self.covered, "names": names,
                "request_text": self.request_text}  # fmt: skip

    def matter(self) -> dict[str, tuple[str, bytes]]:
        """The matter's files; an update's matter also holds its earlier delivery (DELIVERED)."""
        delivered = {k: (n, d) for k, (n, d, _f) in DELIVERED.items()} if self.update else {}
        return {**MATTER, **delivered, **self.extra}

    def op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        files = [
            {"id": k, "name": v[0], "ext": "", "size": len(v[1]), "folderId": "fo-records"}
            for k, v in {**MATTER, **self.extra}.items()
        ]
        if self.update:
            files += [
                {"id": k, "name": n, "ext": "", "size": len(d), "folderId": f} for k, (n, d, f) in DELIVERED.items()
            ]
        return {"ok": True, "files": files}

    def op_chron_take(self, task: str) -> dict[str, Any]:
        return {"ok": True}

    def op_chron_progress(self, task: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return {"ok": True, "marker": marker}

    def op_client_names(self, matter_id: str) -> dict[str, Any]:
        dana = {"name": "Dana Whitcombe", "birth_date": "1984-03-17", "other_names": list(self.other_names)}
        return {"ok": True, "clients": [dana, *self.more_clients]}

    def op_chron_approved(self, task: str) -> dict[str, Any]:
        return {"ok": True, "approved_pages": self.approved}

    def op_chron_release(self, task: str) -> dict[str, Any]:
        return {"ok": True}

    def op_chron_end(self, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return {"ok": True}

    def op_chron_hold_allowance(self, task: str, pages: int, left: int, over: int) -> dict[str, Any]:
        return {"ok": True}

    def op_chron_approve_standing(self, task: str, need: int, pages: int, left: int) -> dict[str, Any]:
        """As the seat: refused without the setting; else the approvals cover ``need`` (already so when they did)."""
        if self.overage != "proceed":
            return {"ok": False, "error": "approve_standing_refused"}
        already = self.approved >= need
        self.approved = max(self.approved, need)
        return {"ok": True, **({"already": True} if already else {"approved_pages": self.approved})}

    def op_measures(
        self, work_kind: str, task: str, limits: dict[str, Any], measures: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """A task's limits and measurements on its seat row (seat_calls ``op_measures``), as recorded."""
        return {"ok": True, "written": True}

    def op_pull_matter(self, matter_id: str, dest: str, cache: str = "") -> dict[str, Any]:
        if self.pull_error:
            return {"ok": False, "error": self.pull_error}
        for fid, (name, data) in self.matter().items():
            (Path(dest) / f"{fid} {name}").write_bytes(data)
        return {"ok": True, "files": len(self.matter()), "not_read": list(self.unpulled)}

    def op_library(self, kind: str, base_dir: str, examples_dir: str) -> dict[str, Any]:
        # A made-up base in the short form: the law pack's chronology reads it before anything else.
        from packs.law_ca.tests.chron_support import SHORT_FORM_BASE

        (Path(base_dir) / "base - firm - 1.docx").write_bytes(SHORT_FORM_BASE)
        for n in range(self.examples):
            (Path(examples_dir) / f"example - any set - firm - {n + 1}.docx").write_bytes(b"PK example")
        return {"ok": True, "base": 1, "examples": self.examples}

    def op_voice(self, kind: str, whose: dict[str, Any], dest: str) -> dict[str, Any]:
        from document_deliverables.support.tests import voice_fake

        return voice_fake.answer({"kind": kind, "whose": whose, "dest": dest}, code="attorney_has_no_finals")

    def op_matter_attorney(self, matter_id: str, request: str) -> dict[str, Any]:
        return {"ok": True, "whose": {"key": "pat asker", "name": "Pat Asker", "source": "matter"}}

    def op_rules(
        self, kind: str, dest: str, whose: dict[str, Any] | None = None, unread: bool = False
    ) -> dict[str, Any]:
        Path(dest).write_text("The firm has recorded no rules for this kind of document.\n")
        return {"ok": True, "rules": 0}

    def op_file(
        self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str, begun: str = ""
    ) -> dict[str, Any]:
        data = Path(path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        self.filed[name] = data
        return {"ok": True, "folder_id": folder_id or "fo-1", "file_id": f"new-{len(self.ops)}", "name": name,
                "bytes": len(data), "sha256": sha}  # fmt: skip

    def op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        return {"ok": True, "folders": [], "files": []}  # each folder named is made (matter_folders.py)

    def op_make_folder(self, matter_id: str, name: str, parent_id: str = "") -> dict[str, Any]:
        return {"ok": True, "folder_id": "fo-1"}

    def op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        sha = hashlib.sha256(self.chronology).hexdigest()
        return {
            "ok": True,
            "sha256": sha,
            "folder_id": "fo-delivered",
            "name": "Dana Whitcombe - Medical Chronology 01-02-26.docx",
        }

    def op_pull_files(self, matter_id: str, files: dict[str, str], dest: str) -> dict[str, Any]:
        for fid, name in files.items():
            (Path(dest) / name).write_bytes(self.chronology)
        return {"ok": True, "sha256": {fid: hashlib.sha256(self.chronology).hexdigest() for fid in files}}

    def op_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        if base_sha256 != hashlib.sha256(self.chronology).hexdigest():
            return {"ok": False, "error": "delivered_file_changed"}
        data = Path(path).read_bytes()
        self.chronology = data
        return {"ok": True, "folder_id": "fo-delivered", "file_id": file_id, "name": "Dana Whitcombe - Medical Chronology 01-02-26.docx",
                "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip

    def op_chron_deliver(self, task: str, record: dict[str, Any], update: bool, confirm: str | None) -> dict[str, Any]:
        if self.delivered is not None:
            return {"ok": True, "error": "already_delivered"}
        if self.deliver_refuses:
            return {"ok": False, "error": "over_allowance_unapproved"}
        if confirm is None:
            return {"ok": True, "digest": "dig-1"}
        self.delivered = {"record": record, "update": update}
        return {"ok": True}
