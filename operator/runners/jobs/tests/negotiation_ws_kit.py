"""A made-up seat for the negotiation watch's workspace commands (``jobs.negotiation.workspace_job``,
``plan_by_workspace``, ``enter_by_workspace``): the real lane and the real broker ledger (verbs,
notices, release edge) over sqlite, and a fake Smokeball holding made-up matters, files and tabs.

No client text: every name, address, amount and sentence here is invented.
"""

from __future__ import annotations

import json
import re
import sys
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jobs.negotiation import (
    enter_by_workspace as ebw,
    doc_text,
    messages as msgs,
    plan_by_workspace as pbw,
    scan as scan_mod,
    seat_view,
    text as text_mod,
    workspace_job as wj,
)
from jobs.negotiation_lane import NegotiationBroker, NegotiationLane

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from workspace_broker.negotiation_ledger import NegotiationLedger
from workspace_broker.negotiation_verbs import NegotiationVerbs

WR = "workrunner"
M1 = "11111111-1111-4111-8111-111111111111"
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


def carrier_email(body: str, day: int = 5) -> bytes:
    when = datetime(2026, 10, day, 17, 0, tzinfo=timezone.utc)
    return eml(
        "Casey Adjuster <casey@carrier.example>",
        "Pat Lawyer <pat@firmlaw.example>",
        when,
        f"{body}\r\n\r\nSample Mutual",
    )


class Smokeball:
    """One firm's matters, files, tabs and file bytes; the layout tools' three calls."""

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
    """The broker as the lane reaches it: the real negotiation verbs over a real ledger."""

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
        if a == "negotiation_job_status" and req.get("job_id") and out.get("job"):
            out = {**out, "job": out["job"]["row"]}
        return out

    def audit_types(self) -> list[str]:
        return [r["action_type"] for r in self.audit]


class Seat:
    """The lane, the broker and Smokeball, wired as the seat runs them, with the commands' seams pointed here."""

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
        self.lane = NegotiationLane(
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
        monkeypatch.setattr(pbw, "open_seat", lambda lane: self.sb)
        monkeypatch.setattr(seat_view, "bind_layout", lambda seat, design: self.sb)
        monkeypatch.setattr(
            scan_mod.arrivals, "open_matters", lambda seat, statuses: [dict(m) for m in self.sb.matters.values()]
        )
        monkeypatch.setattr(doc_text, "fetch", self._fetch)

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

    def take(self, job: str) -> None:
        wj.take(self.lane, job, by=WR)

    def plan(self, job: str, capsys: Any) -> dict[str, Any]:
        code = pbw.workspace_plan.run(self.lane, job, pbw.READER, by=WR)
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, out
        return out

    def text_of(self, fid: str, ext: str = ".eml") -> str:
        p = self.tmp / "ws" / fid
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.sb.blobs[fid])
        return text_mod.text_of(p, ext, None)[0]

    def record(self, job: str, plan: dict[str, Any], reads: dict[str, list[list[dict[str, Any]]]], failed=()) -> dict:
        """The record the workspace sends: every planned document read (``reads`` by file id: three
        reads, each a list of events) or failed, and the plan's ``seen``."""
        docs = []
        for d in plan["documents"]:
            fid = d["file_id"]
            ms = msgs.split(self.text_of(fid, d["ext"]), d["ext"]) if reads.get(fid) and fid not in failed else []
            for e in (e for one in reads.get(fid, []) for e in one):  # a careful reader's quote of the message's date
                if isinstance(e, dict) and 0 <= int(e.get("message") or 0) < len(ms):
                    m = ms[int(e.get("message") or 0)]
                    printed = re.search(r"[A-Z][a-z]+ \d{1,2}, \d{4}", m.body)
                    e.setdefault("dated", m.sent or (printed.group(0) if printed else ""))
            if fid in failed:
                docs.append({"file_id": fid, "failed": "fetch_failed"})
            else:
                docs.append({"file_id": fid, "sha256": d["sha256"], "reads": reads.get(fid, [[], [], []])})
        return {"job": job, "asks": plan["asks"], "seen": plan["seen"], "cents": 120, "documents": docs}

    def enter(self, job: str, rec: dict[str, Any], capsys: Any, *, dry: dict | None = None) -> tuple[int, dict]:
        if dry is None:
            code = ebw.workspace_write.run(self.lane, job, rec, ebw.WRITER, dry_run=True, confirm=None, by=WR)
            out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
            if code != 0:
                return code, out
            dry = out
        code = ebw.workspace_write.run(
            self.lane, job, rec, ebw.WRITER, dry_run=False, confirm=dry["digest"], by=WR, plan_seen=dry["plan"]
        )
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    def dry(self, job: str, rec: dict[str, Any], capsys: Any) -> dict:
        code = ebw.workspace_write.run(self.lane, job, rec, ebw.WRITER, dry_run=True, confirm=None, by=WR)
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, out
        return out

    # -- what the firm got ----------------------------------------------------------
    def notices(self, job: str) -> list[dict[str, Any]]:
        return self.ledger.notices_of(job)

    def row(self, job: str) -> dict[str, Any]:
        got = self.ledger.read_job(job)
        assert got is not None
        return got

    def wakes(self) -> list[str]:
        return self.lane._wakes_pending()


def said(who: str, words: str) -> dict[str, str]:
    return {"who": who, "words": words}


CARRIER, FIRM = said("paying_side", "carrier.example"), said("our_firm", "pat@firmlaw.example")


def read(
    message: int, sentence: str, kind: str, amount: float | None, by: str = "Sample Mutual", **answers: Any
) -> dict[str, Any]:
    """One event as a read answers it, with a careful reader's answers for its kind on this kit's emails;
    ``answers`` changes any of them (``sender`` stands for ``from``)."""
    ours = kind in ("demand", "998_offer_by_us")
    out: dict[str, Any] = {
        "message": message,
        "sentence": sentence,
        "kind": kind,
        "amount": amount,
        "amount_words": sentence if amount is not None else "",
        "by": by,
        "from": answers.pop("sender", FIRM if ours else CARRIER),
        "to": CARRIER if ours else FIRM,
        "about": {"matter": "this_matter", "words": "Dana Example"},
        "draft": False,
    }
    if kind == "acceptance":
        out["accepts"] = True
    else:
        out["figure"] = "policy_limits" if amount is None else "stated"
    if ours:
        out["sent"] = {"by": "email", "message": 0, "words": "carrier.example"}
    return out | answers


def three(*events: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Three reads that each name the same events."""
    return [list(events), list(events), list(events)]


__all__ = ["M1", "Seat", "Smokeball", "carrier_email", "eml", "read", "said", "three"]
