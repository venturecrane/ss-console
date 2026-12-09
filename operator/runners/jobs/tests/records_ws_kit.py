"""A made-up seat for the records kind's workspace commands (``jobs.records.workspace_job``,
``plan_by_workspace``, ``send_by_workspace``): the real records lane and the real broker ledger and verbs
(the release edge, the audit rows) over sqlite, a fake Smokeball holding made-up matters and PDF files, and
the review directory the gateway's sweeper would send from.

No client text: every name, number, address and sentence here is invented.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from jobs import arrivals
from jobs.records import plan_by_workspace as pbw, send_by_workspace as sbw, workspace_job as wj
from jobs.records_lane import RecordsBroker, RecordsLane
from records_contract import picks, review_row as rr
from records_testkit import FakeSmokeball, pdf

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from workspace_broker.records_store import RecordsLedger
from workspace_broker.records_verbs import RecordsVerbs

WR = "workrunner"
M1 = "11111111-2222-3333-4444-555555555555"
M2 = "99999999-2222-3333-4444-555555555555"
NUMBER = "24-0417"
ASKER = "pat.lane@example-firm.test"
CLIENT = "Dana Example"
MSG = "AAMkAGraphMessageIdRecords0001"


class Smokeball(FakeSmokeball):
    """One matter's files (``FakeSmokeball``), the firm's open matters and the matter's client."""

    def __init__(self) -> None:
        super().__init__()
        self.open = [{"id": M1, "number": NUMBER}, {"id": M2, "number": "24-0999"}]

    def get(self, path: str, **params: Any) -> Any:
        parts = path.strip("/").split("/")
        if parts == ["matters", M1]:
            return {"id": M1, "clientIds": ["c1"]}
        if parts[0] == "contacts":
            first, last = CLIENT.split()
            return {"person": {"firstName": first, "lastName": last}}
        return super().get(path, **params)

    def file(self, n: int, name: str, data: bytes, *, ext: str = ".pdf", matter: str = M1) -> str:
        fid = self.add(n, name, data)
        self.rows[-1]["fileExtension"] = ext
        self.meta[fid] = {**self.rows[-1], "matter": {"href": f"/matters/{matter}"}}
        return fid

    def change(self, fid: str, data: bytes) -> None:
        self.blobs[f"https://s3/{fid}"] = data


class Client:
    """The broker as the lane reaches it: the real records verbs over a real ledger, the spool, the alerts."""

    def __init__(self, ledger: RecordsLedger, yaml_path: Path) -> None:
        self.audit: list[dict[str, Any]] = []
        self.verbs = RecordsVerbs(ledger, customer_yaml=str(yaml_path), audit_append=self.audit.append)
        self.spool: dict[str, bytes] = {}
        self.puts = 0
        self.alerts: list[str] = []
        #: The next records_job_record calls raise this (a down socket).
        self.record_errors: list[str] = []

    def _request(self, req: dict[str, Any]) -> dict[str, Any]:
        from jobs.broker_client import BrokerError

        a = req["action"]
        if a == "attachment_put":
            p = req["payload"]
            handle = p.get("handle") or hashlib.md5(str(len(self.spool)).encode()).hexdigest()
            self.spool[handle] = self.spool.get(handle, b"") + base64.b64decode(p["chunk_b64"])
            out: dict[str, Any] = {"ok": True, "handle": handle}
            if p["final"]:
                self.puts += 1
                out["sha256"] = hashlib.sha256(self.spool[handle]).hexdigest()
            return out
        if a == "delivery_proof_alert":
            self.alerts.append(req["code"])
            return {"ok": True}
        if a.startswith("delivery_"):
            return {"ok": True}
        if a == "records_job_record" and self.record_errors:
            raise BrokerError(self.record_errors.pop(0))
        return self.verbs.handle(a, req, 0)

    def audit_types(self) -> list[str]:
        return [r["action_type"] for r in self.audit]


class Seat:
    """The lane, the broker and Smokeball, wired as the seat runs them, with the commands' seams pointed here."""

    def __init__(self, tmp: Path, monkeypatch: Any, *, review_first: int = 0) -> None:
        self.tmp = tmp
        run_dir = tmp / "run"
        self.queue = run_dir / "records-queue"
        self.queue.mkdir(parents=True)
        self.review, self.decisions = tmp / "review", tmp / "decisions"
        monkeypatch.setenv(rr.REVIEW_DIR_ENV, str(self.review))
        monkeypatch.setenv(rr.DECISIONS_DIR_ENV, str(self.decisions))
        self.yaml = tmp / "customer.yaml"
        self.write_yaml(review_first=review_first)
        monkeypatch.setenv("SMD_CUSTOMER_YAML", str(self.yaml))
        monkeypatch.setenv("SMD_RECORDS_FIRM_CONFIG", str(tmp / "inputs" / "records-firm.yaml"))
        inputs = tmp / "inputs"
        inputs.mkdir()
        (inputs / "records-firm.yaml").write_text(
            "per_job_cap_usd: 10.0\nmonthly_budget_usd: 100.0\nusd_per_page: 0.01\n"
        )
        self.ledger = RecordsLedger(str(tmp / "audit.db"), self.queue)
        self.client = Client(self.ledger, self.yaml)
        self.lane = RecordsLane(
            run_dir=run_dir, broker=RecordsBroker(self.client), runner_cmd=["true"], customer_slug="example",  # type: ignore[arg-type]
            sticky_db=str(tmp / "sticky.db"), cgroup_root=tmp / "cg", child_uid=None, clock=lambda: 1_800_000_000.0,
            queue_dir=self.queue, inputs_dir=str(inputs), state_dir=str(tmp / "state"),
            chown=lambda *_a: None, gateway_ids=lambda: (1000, 1001),
        )  # fmt: skip
        self.sb = Smokeball()
        monkeypatch.setattr(pbw, "open_seat", lambda lane: self.sb)
        monkeypatch.setattr(arrivals, "open_matters", lambda seat, statuses: [dict(m) for m in self.sb.open])

    def write_yaml(self, *, review_first: int = 0, staff: tuple[str, ...] = ("@example-firm.test",)) -> None:
        doc = {
            "matter_file_delivery": {"recipients": list(staff), "review_first": review_first},
            "scope": {"inbound_allow_from": list(staff)},
            "personas": [{"skills": [{"name": "matter-records", "initiation": ["request"]}]}],
        }
        self.yaml.write_text(yaml.safe_dump(doc))

    # -- a request ---------------------------------------------------------------------------------------
    def submit(self, text: str, *, subject: str = "", ref: str = MSG, asker: str = ASKER, **extra: Any) -> str:
        env = {"trigger": "request", "requester": asker, "message_ref": ref, "request_text": text, **extra}
        if subject:
            env["subject"] = subject
        return self.ledger.submit(env)

    def take(self, job: str) -> None:
        wj.take(self.lane, job, by=WR)

    def plan(self, job: str, capsys: Any) -> dict[str, Any]:
        code = pbw.workspace_plan.run(self.lane, job, pbw.READER, by=WR)
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, out
        return out

    def record(self, job: str, plan: dict[str, Any], items: list[str], runs: list[dict[int, list[str]]]) -> dict:
        """The record the workspace sends: ``items`` (the request's own words) settled by code
        (``picks.settle``) on two or three reads ``runs``, as the kind's ``stage`` step stages it."""
        index = [dict(r) for r in plan["index"]]
        for r in index:
            blob = self.sb.blobs[f"https://s3/{r['id']}"]
            r.update({"sha256": hashlib.sha256(blob).hexdigest(), "page_count": _pages(blob)})
        listed = [{"n": n, "asked": a} for n, a in enumerate(items, 1)]
        settled = picks.settle(plan["request"], listed, index, runs)
        rec: dict[str, Any] = {
            "job": job,
            "matter": plan["matter"]["number"],
            "items": [staged(i) for i in settled["items"]],
        }
        rec["attach"] = [
            {"id": f["id"], "sha256": f["sha256"], "pages": f.get("pages") or ""} for f in settled["attach"]
        ]
        return rec

    def send(self, job: str, rec: dict[str, Any], capsys: Any, *, dry: dict | None = None) -> tuple[int, dict]:
        """A dry run (unless given), then its confirm: the exit and the confirm's line."""
        if dry is None:
            code, dry = self.dry(job, rec, capsys)
            if code != 0:
                return code, dry
        code = sbw.workspace_write.run(
            self.lane, job, rec, sbw.WRITER, dry_run=False, confirm=dry["digest"], by=WR, plan_seen=dry["plan"]
        )
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    def dry(self, job: str, rec: dict[str, Any], capsys: Any) -> tuple[int, dict]:
        code = sbw.workspace_write.run(self.lane, job, rec, sbw.WRITER, dry_run=True, confirm=None, by=WR)
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    # -- what the firm got --------------------------------------------------------------------------------
    def rows(self) -> list[dict[str, Any]]:
        return rr.read_rows(self.review)

    def decisions_written(self) -> list[str]:
        return sorted(p.name for p in self.decisions.iterdir()) if self.decisions.is_dir() else []

    def row(self, job: str) -> dict[str, Any]:
        got = self.ledger.read(job)
        assert got is not None
        return got

    def swept(self, status: str = rr.STATUS_SENT) -> None:
        """The gateway's sweeper ends the one row (``sent``, ``failed``...), then the lane's review watch."""
        for r in self.rows():
            (self.review / f"{r['id']}.json").write_text(json.dumps({**r, "status": status}))
        self.lane.check_review_watches()


def _pages(blob: bytes) -> int:
    import io

    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(blob)).pages)


def staged(item: dict[str, Any]) -> dict[str, Any]:
    """An item as the kind stages it (``packs/law_ca/matter_documents/job.py`` ``_staged``)."""
    out = {k: item[k] for k in ("n", "asked", "outcome", "agree") if k in item}
    out["files"] = [{"id": f["id"], "sha256": f.get("sha256"), "pages": f.get("pages") or ""} for f in item["files"]]
    out["refused"] = [{"id": f["id"], "why": f["why"], "pages": f.get("pages") or ""} for f in item["refused"]]
    for key in ("candidates", "related", "also"):
        out[key] = [f["id"] for f in item.get(key) or []]
    out.update({k: item[k] for k in ("count", "over") if k in item})
    return out


def two(**picked: list[str]) -> list[dict[int, list[str]]]:
    """Two reads that name the same files per item (``n1=[...]``)."""
    run = {int(k[1:]): list(v) for k, v in picked.items()}
    return [run, dict(run)]


__all__ = ["ASKER", "CLIENT", "M1", "M2", "MSG", "NUMBER", "Seat", "Smokeball", "pdf", "staged", "two"]
