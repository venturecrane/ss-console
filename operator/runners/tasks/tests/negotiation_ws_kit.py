"""A made-up seat for the negotiation watch's workspace commands (``tasks.negotiation.workspace_task``,
``plan_by_workspace``, ``enter_by_workspace``): the real kind and the real broker ledger (verbs,
notices, release edge) over sqlite, and a fake Smokeball holding made-up matters, files and tabs.

No client text: every name, address, amount and sentence here is invented.
"""

from __future__ import annotations

import io
import json
import sys
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tasks import workspace_take
from tasks.negotiation import (
    enter_by_workspace as ebw,
    doc_text,
    plan_by_workspace as pbw,
    scan as scan_mod,
    seat_view,
    view as view_mod,
    votes,
    workspace_task as wj,
)
from tasks.negotiation_work_kind import NegotiationBroker, NegotiationWorkKind

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from workspace_broker.negotiation_ledger import NegotiationLedger
from workspace_broker.negotiation_verbs import NegotiationVerbs

WR = "workrunner"
M1 = "11111111-1111-4111-8111-111111111111"
DOCX = "vnd.openxmlformats-officedocument.wordprocessingml.document"
ENV = {
    "trigger": "scheduled",
    "requester": "admin@firmlaw.example",
    "request_text": "scheduled weekday negotiation watch run",
    "matter_statuses": ["Open"],
    "negotiation_design": "",
    "firm_words": [],
    "firm_domains": ["firmlaw.example"],
    "firm_names": ["Example Law Group LLP"],
    "seed_saved_before": "",
    "per_job_cap_usd": 10.0,
    "monthly_budget_usd": 100.0,
}


def eml(sender: str, to: str, when: datetime, body: str) -> bytes:
    return (
        f"From: {sender}\r\nTo: {to}\r\nDate: {format_datetime(when)}\r\nSubject: Settlement, Dana Example\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n"
    ).encode()


def multi(sender: str, to: str, when: datetime, body: str, letter: str) -> bytes:
    """An email with one Word letter attached."""
    m = EmailMessage(policy=SMTP)
    m["From"], m["To"], m["Date"], m["Subject"] = sender, to, format_datetime(when), "Settlement, Dana Example"
    m.set_content(body)
    m.add_attachment(docx(letter), maintype="application", subtype=DOCX, filename="Letter.docx")
    return m.as_bytes()


def docx(text: str) -> bytes:
    import docx as docx_mod

    doc, out = docx_mod.Document(), io.BytesIO()
    for line in text.splitlines():
        doc.add_paragraph(line)
    # Padding past the size under which an attachment is taken for a signature's picture.
    doc.core_properties.comments = "".join(chr(33 + (n * n * 7) % 90) for n in range(250))
    doc.save(out)
    return out.getvalue()


def carrier_email(body: str, day: int = 5) -> bytes:
    when = datetime(2026, 10, day, 17, 0, tzinfo=timezone.utc)
    return eml(
        "Casey Adjuster <casey@carrier.example>",
        "Pat Lawyer <pat@firmlaw.example>",
        when,
        f"{body}\r\n\r\nSample Mutual",
    )


class Smokeball:
    """One firm's matters, files, tabs and file bytes; the layout tools' both calls."""

    def __init__(self) -> None:
        self.matters: dict[str, dict[str, Any]] = {}
        self.files: dict[str, list[dict[str, Any]]] = {}
        self.blobs: dict[str, bytes] = {}
        self.tabs: dict[str, dict[int, dict[str, Any]]] = {}
        self.writes: list[tuple[str, list[dict[str, Any]]]] = []
        #: Each matter's other-side contacts: (name, email).
        self.other: dict[str, list[tuple[str, str]]] = {}
        #: Each matter's client's own insurer, related to the client's role, and its claim numbers.
        self.own_insurer: dict[str, str] = {}
        self.claims: dict[str, list[str]] = {}
        #: Each matter's date of loss, on the same layout.
        self.losses: dict[str, str] = {}
        #: The firm's people, by first and last name.
        self.staff: list[tuple[str, str]] = [("Pat", "Lawyer")]
        #: Raise on this write call (1-based), once.
        self.crash_on: int | None = None
        self.client = self

    def matter(self, mid: str = M1, number: str = "915260", title: str = "Doe v. Example", rows=None, details=None):
        self.matters[mid] = {"id": mid, "number": number, "title": title, "status": "Open"}
        self.other[mid] = [("Sample Mutual", "casey@carrier.example")]
        self.files.setdefault(mid, [])
        self.tabs[mid] = {
            0: {"name": "Dana Example", "rows": {int(r["row"]): dict(r) for r in rows or []}, "details": details}
        }

    def add_file(self, fid: str, name: str, blob: bytes, created: str, mid: str = M1, ext: str = ".eml") -> None:
        self.files[mid].append({"id": fid, "name": name, "ext": ext, "created": created, "modified": created})
        self.blobs[fid] = blob

    # -- the seat --------------------------------------------------------------
    def list_files(self, mid: str) -> list[dict[str, Any]]:
        return [dict(f) for f in self.files[mid]]

    def get(self, path: str, **_params: Any) -> Any:
        """The matter's roles (its other side's contacts) and each contact."""
        parts = path.strip("/").split("/")
        if parts == ["staff"]:
            return {
                "value": [
                    {"id": f"s{n}", "firstName": first, "lastName": last} for n, (first, last) in enumerate(self.staff)
                ]
            }
        if parts[0] == "matters" and parts[-1] == "roles":
            people = self.other.get(parts[1], [])
            roles = [{"isOtherSide": True, "contactId": f"c{n}", "relationships": []} for n in range(len(people))]
            own = [{"id": "r1", "name": "Insurer", "contactId": "own"}] if parts[1] in self.own_insurer else []
            return {"roles": [*roles, {"isClient": True, "contactId": "client", "relationships": own}]}
        if parts[0] == "matters" and parts[-1] == "layouts":
            return {"value": [{"id": f"i{n}"} for n, _ in enumerate(self.claims.get(parts[1], []))]}
        if parts[0] == "matters" and parts[2] == "layouts":
            number = self.claims[parts[1]][int(parts[3][1:])]
            loss = {"key": "Matter/CaseDetails/AccidentDetails/AccidentDate", "value": self.losses.get(parts[1], "")}
            return {"values": [{"key": "Matter/Defendants/InsurancePolicy/Claims/Number", "value": number}, loss]}
        if parts == ["contacts", "own"]:
            return {"company": {"name": next(iter(self.own_insurer.values()))}}
        if parts[0] == "contacts":
            people = [p for ps in self.other.values() for p in ps]
            name, email = people[int(parts[1][1:])]
            return {"company": {"name": name, "email": email}}
        return {}

    # -- the layout tools ---------------------------------------------------------
    def view(self, mid: str, pidx: int = 0) -> dict[str, Any]:
        t = self.tabs[mid][pidx]
        return {"rows": [{"row": n, **r} for n, r in sorted(t["rows"].items())], "details": t["details"]}

    def get_matter_layouts(self, mid: str, section: str = "") -> dict[str, Any]:
        items = [
            {"parent_index": i, "description": t["name"], "negotiation": self.view(mid, i)}
            for i, t in self.tabs[mid].items()
        ]
        return {"status": "ok", "items": items}

    def add_negotiation_rows(self, mid: str, rows: list[dict[str, Any]], plaintiff_index=None, details: str = ""):
        self.writes.append((mid, rows))
        tab = self.tabs[mid][plaintiff_index or 0]
        entries = []
        for r in rows:
            row = tab["rows"].setdefault(int(r["row"]), {})
            for k, v in r.items():
                if k != "row" and row.get(k) in (None, ""):
                    row[k] = v
            entries.append({"status": "written", "row": r["row"]})
        if details and not tab["details"]:
            tab["details"] = details
        if self.crash_on is not None and len(self.writes) == self.crash_on:
            self.crash_on = None
            raise OSError("the vendor dropped the connection after the write")
        return {"status": "written", "entries": entries, "negotiation": self.view(mid, plaintiff_index or 0)}

    def refresh_operator_details(self, mid, details, expected, plaintiff_index=None):
        return {"status": "nothing_to_write"}


class Client:
    """The broker as the kind of work reaches it: the real negotiation verbs over a real ledger."""

    def __init__(self, ledger: NegotiationLedger, yaml_path: Path) -> None:
        self.audit: list[dict[str, Any]] = []
        self.verbs = NegotiationVerbs(ledger, customer_yaml=str(yaml_path), audit_append=self.audit.append)
        self.alerts: list[dict[str, Any]] = []

    def _request(self, req: dict[str, Any]) -> dict[str, Any]:
        a = req["action"]
        if a.startswith("delivery_proof_alert"):
            self.alerts.append(req)
            return {"ok": True}
        if a.startswith("delivery_"):
            return {"ok": True, "replies": []}
        out = self.verbs.handle(a, req, 0)
        if a == "negotiation_task_status" and req.get("task_id") and out.get("job"):
            out = {**out, "job": out["job"]["row"]}
        return out

    def audit_types(self) -> list[str]:
        return [r["action_type"] for r in self.audit]


class Seat:
    """The kind, the broker and Smokeball, wired as the seat runs them, with the commands' seams pointed here."""

    def __init__(self, tmp: Path, monkeypatch: Any) -> None:
        self.tmp = tmp
        run_dir = tmp / "run"
        self.queue = run_dir / "negotiation-queue"
        self.queue.mkdir(parents=True)
        yaml_path = tmp / "customer.yaml"
        yaml_path.write_text(
            "customer_name: 'Example Law Group LLP'\n"
            "scope:\n  admins:\n    - Admin@FirmLaw.example\n  inbound_allow_from:\n    - '@firmlaw.example'\n"
        )
        self.ledger = NegotiationLedger(str(tmp / "audit.db"), self.queue)
        self.client = Client(self.ledger, yaml_path)
        self.work_kind = NegotiationWorkKind(
            run_dir=run_dir,
            broker=NegotiationBroker(self.client),  # type: ignore[arg-type]
            runner_cmd=["true"],
            customer_slug="example",
            sticky_db=str(tmp / "sticky.db"),
            cgroup_root=tmp / "cg",
            child_uid=None,
            clock=lambda: 1_000_000.0,
            queue_dir=self.queue,
            state_dir=str(tmp / "state"),
        )
        self.sb = Smokeball()
        self.slot = 7
        monkeypatch.setattr(pbw, "open_seat", lambda work_kind: self.sb)
        monkeypatch.setattr(seat_view, "bind_layout", lambda seat, design: self.sb)
        monkeypatch.setattr(
            scan_mod.arrivals, "open_matters", lambda seat, statuses: [dict(m) for m in self.sb.matters.values()]
        )
        monkeypatch.setattr(doc_text, "fetch", self._fetch)
        monkeypatch.setattr(view_mod, "now", lambda: datetime(2026, 10, 20, 15, 0, tzinfo=timezone.utc))

    @property
    def state(self) -> Path:
        return self.tmp / "state"

    def _fetch(self, seat: Any, mid: str, f: dict[str, Any], scratch: Path) -> Path:
        p = scratch / "m" / mid / str(f["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.sb.blobs[str(f["id"])])
        return p

    # -- a run -----------------------------------------------------------------
    def submit(self) -> str:
        self.slot += 1
        return self.ledger.submit({**ENV, "message_ref": f"scheduled:2026-12-{self.slot:02d}T08"})

    def take(self, task: str) -> None:
        workspace_take.take(self.work_kind, task, by=WR, b=wj.BINDING)

    def plan(self, task: str, capsys: Any) -> dict[str, Any]:
        code = pbw.workspace_plan.run(self.work_kind, task, pbw.READER, by=WR)
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, out
        return out

    def record(self, task: str, plan: dict[str, Any], lists: Any, failed: tuple[str, ...] = ()) -> dict[str, Any]:
        """The record the workspace sends: every planned document read or failed, the plan's ``seen``, and each
        matter's lists. ``lists``: one matter's readers' lists (every matter with a document read gets them),
        or ``{matter id: its lists}``, a matter left out with empty ones."""
        docs = [
            {"file_id": d["file_id"], "failed": "fetch_failed"}
            if d["file_id"] in failed
            else {"file_id": d["file_id"], "sha256": d["sha256"]}
            for d in plan["documents"]
        ]
        mids = list(dict.fromkeys(d["matter_id"] for d in plan["documents"] if d["file_id"] not in failed))
        by = lists if isinstance(lists, dict) else {mid: lists for mid in mids}
        matters = [{"matter": mid, "reads": by.get(mid) or both()} for mid in mids]
        return {
            "job": task,
            "asks": plan["asks"],
            "seen": plan["seen"],
            "cents": 120,
            "documents": docs,
            "matters": matters,
        }

    def run(self, lists: Any, capsys: Any, failed: tuple[str, ...] = ()) -> tuple[str, dict[str, Any]]:
        """One slot from its queueing to its delivery: (the task, what the dry run said it would do)."""
        task = self.submit()
        self.take(task)
        rec = self.record(task, self.plan(task, capsys), lists, failed)
        dry = self.dry(task, rec, capsys)
        code, out = self.enter(task, rec, capsys, dry=dry)
        assert code == 0, out
        return task, dry

    def enter(self, task: str, rec: dict[str, Any], capsys: Any, *, dry: dict | None = None) -> tuple[int, dict]:
        if dry is None:
            code = ebw.workspace_write.run(self.work_kind, task, rec, ebw.WRITER, dry_run=True, confirm=None, by=WR)
            out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
            if code != 0:
                return code, out
            dry = out
        code = ebw.workspace_write.run(
            self.work_kind, task, rec, ebw.WRITER, dry_run=False, confirm=dry["digest"], by=WR, plan_seen=dry["plan"]
        )
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    def dry(self, task: str, rec: dict[str, Any], capsys: Any) -> dict:
        code = ebw.workspace_write.run(self.work_kind, task, rec, ebw.WRITER, dry_run=True, confirm=None, by=WR)
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, out
        return out

    # -- what the firm got ----------------------------------------------------------
    def notices(self, task: str) -> list[dict[str, Any]]:
        return self.ledger.notices_of(task)

    def row(self, task: str) -> dict[str, Any]:
        got = self.ledger.read_task(task)
        assert got is not None
        return got

    def wakes(self) -> list[str]:
        return self.work_kind._wakes_pending()


def _sources(at: Any) -> list[dict[str, Any]]:
    return [{"file": f, "message": n} for f, n in at]


def event(at: list[tuple[str, int]], sentence: str, kind: str, amount: float | None, date: str, **more: Any) -> dict:
    """One entry as a careful reader gives it on this kit's emails: ``at`` its sources, the first one stating
    it, its date the one in that email's header unless ``more`` quotes another."""
    ours = kind in ("demand", "998_offer_by_us") or more.get("side") == "ours"
    out: dict[str, Any] = {
        "sources": _sources(at),
        "sentence": sentence,
        "side": "ours" if ours else "theirs",
        "kind": kind,
        "amount": amount,
        "amount_words": sentence if amount is not None else "",
        "limits": False,
        "date": date,
        "date_words": date,
        "sent": {"by": "email", "file": at[0][0], "message": 0, "words": "carrier.example"} if ours else None,
        "payer": "Sample Mutual",
        "about_words": "Dana Example",
        "tab": 1,
        "row": None,
        "answers_row": None,
    }
    return out | more


def aside(
    at: list[tuple[str, int]], why: str, amount: float | None = None, firm: bool = False, row: Any = None
) -> dict:
    return {"sources": _sources(at), "why": why, "from_firm": firm, "amount": amount, "row": row}


def listed(*events: dict[str, Any], asides: Any = ()) -> dict[str, Any]:
    """One reader's list."""
    return {"events": list(events), "set_aside": list(asides)}


def both(*events: dict[str, Any], asides: Any = ()) -> list[dict[str, Any]]:
    """Every reader giving the same list."""
    return [listed(*events, asides=asides) for _ in range(votes.READERS)]


__all__ = ["M1", "Seat", "Smokeball", "aside", "carrier_email", "eml", "event", "docx", "listed", "multi", "both"]
