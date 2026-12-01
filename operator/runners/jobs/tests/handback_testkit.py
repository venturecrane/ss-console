"""The shared world of the finisher's hand-back tests
(``test_finisher_hands_back.py``, examples 1 to 8, and
``test_finisher_hands_back_more.py``): the real broker, lane, resume and
finisher verbs, with only the outside faked (Smokeball's files by id, the model
vendor's client, the finisher's reader). Every name, matter, date and figure is
invented (Example / Exampletown)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import docx
import pytest
from demand_testkit import MATTER
from drafting_testkit import make_inputs
from jobs import child as child_mod
from jobs import proof_mode, resume
from jobs.drafting.finisher import finish, serve
from jobs.drafting.revise import versions
from jobs.drafting_lane import DraftingBroker, DraftingLane
from jobs_testkit import PRICING
from test_drafting_deliver_by_smd import AGENT_UID, GATEWAY_PID, _Client
from test_drafting_revise import BRIEF, RunClient, RunSeat, scripted_edit, scripted_read

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

ADMIN = "admin@firm.example"
FOLDER = "folder-0001"
PRIOR = "01JAAAAAAAAAAAAAAAAAAAAAAA"
#: The attorney's email: two lines, each an ask the session must serve.
REQUEST = (
    'In the conclusion change "recognize the strength of her case" to "value her case fairly".\n'
    "The conclusion should ask for a fair resolution.\n"
)
#: The revise lane's checklist for REQUEST (the model's answer, scripted).
KEY = {
    "items": [
        {
            "id": "c1",
            "quote": 'change "recognize the strength of her case" to "value her case fairly"',
            "kind": "replace_text",
            "target": "Conclusion",
            "params": {"old": "recognize the strength of her case", "new": "value her case fairly"},
        },
        {
            "id": "c2",
            "quote": "The conclusion should ask for a fair resolution",
            "kind": "other",
            "target": "Conclusion",
            "params": {"must_include": ["fair resolution"]},
        },
    ]
}
#: The lane's own edit of the conclusion that its checks accept (example 8).
GOOD_CONCLUSION = (
    "# XI. CONCLUSION\n\nPlaintiff asks the mediator to value her case fairly and to reach a fair resolution.\n"
)
#: The lane's own edit that its checks refuse twice: a figure the brief never carries.
BAD_CONCLUSION = (
    "# XI. CONCLUSION\n\nPlaintiff asks the mediator to value her case fairly and to reach a fair resolution "
    "of $250,000.\n"
)
#: What the conclusion reads after the finisher's accepted rows (the asks, made by the workspace).
ADDED = "Plaintiff asks the mediator for a fair resolution."
OPEN = "{{ATTORNEY: confirm the bracket with the client before the session}}"

#: The finisher's reader, faked as the finisher's own tests fake it: every ask read as met.
MET = json.dumps(
    {
        "asks": [{"i": i, "met": True, "why": "done"} for i in range(1, 9)],
        "residue_instruction": False,
        "residue_why": "",
    }
)


def _reader(answer: str = MET) -> Callable[[Any, str], Any]:
    return lambda _d, _j: lambda stage, system, user, max_tokens: answer


# ---- the matter: the filed brief and its notes, by id --------------------------------------
class Matter(RunSeat):
    """Smokeball's files by id: each id serves its newest version (with the
    date the finisher reads), a new version keeps the id, and the firm can
    save a file by hand. ``swallow``: an upload accepted that never lands (a
    read-back that never matches)."""

    def __init__(self, files: dict[str, bytes]) -> None:
        super().__init__(files)
        self.swallow = False
        self.uploads = 0

    def file_meta(self, matter_id: str, fid: str) -> dict:
        meta = super().file_meta(matter_id, fid)
        meta["dateModified"] = f"2026-11-{10 + len(self.files[fid]):02d}T10:00:00Z"
        return meta

    def add_file_version(self, matter_id, fid, data, **kw):
        self.uploads += 1
        if self.swallow:
            self.sent.append(fid)
            return {"fileId": fid}
        return super().add_file_version(matter_id, fid, data, **kw)

    def save_by_hand(self, fid: str, blob: bytes) -> None:
        self.files[fid].append(blob)

    def texts(self, fid: str) -> list[str]:
        return [p.text for p in docx.Document(io.BytesIO(self.files[fid][-1])).paragraphs]


# ---- the seat ---------------------------------------------------------------------------
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'mediation_brief, discovery_set, discovery_response, memo, depo_outline'
"""


@dataclass
class World:
    broker: Broker
    client: _Client
    lane: DraftingLane
    db: str
    matter: Matter
    inputs: Path
    pricing: Path
    #: The model vendor's client the lane's child calls (None: any model call fails the test).
    model: Any = None
    #: Every verdict the lane's child returned, in order.
    verdicts: list[Any] = field(default_factory=list)
    #: Called with the job id while the lane's child runs it (the ledger says running).
    during: Callable[[str], None] | None = None

    # -- the lane's child, inline: what ``jobs draft <job dir>`` does --------------------
    def child(self, lane: Any, job_id: str, argv: list[str], *, cwd: Path, **_kw: Any) -> tuple[int, str]:
        from jobs import verdict as verdict_mod
        from jobs.drafting import job as job_mod
        from jobs.drafting.revise.propounded_run import runner_for

        job = job_mod.load(Path(cwd))
        run = runner_for(job.revise, job.document_class)(
            Path(cwd),
            inputs_dir=str(self.inputs),
            pricing=str(self.pricing),
            seat_factory=lambda: self.matter,
            client=self.model if self.model is not None else NoModel(),
            log=lambda _m: None,
        )
        if "--redo" in argv:
            for stage in (x.strip() for x in argv[argv.index("--redo") + 1].split(",") if x.strip()):
                if run._state().pop(stage, None) is not None:
                    run._put(stage, {"status": "reopened"})
        if self.during is not None:
            self.during(job_id)
        v = run.run()
        self.verdicts.append(v)
        payload = json.dumps(v.to_list())
        verdict_mod.write(Path(cwd), payload)
        return {"delivered": 0, "held": 3, "failed": 1}.get(v.outcome, 1), payload

    # -- reads --------------------------------------------------------------------------
    def row(self, jid: str) -> dict[str, Any]:
        return self.broker.drafting.ledger.read(jid)

    def audits(self, kind: str, jid: str) -> list[dict[str, Any]]:
        conn = sqlite3.connect(self.db)
        try:
            rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (kind,)).fetchall()
        finally:
            conn.close()
        metas = [json.loads(m or "{}") for (m,) in rows]
        return [m for m in metas if m.get("job_id") == jid]

    def wakes(self) -> list[str]:
        return self.lane._wakes_pending()

    def data(self, jid: str) -> Path:
        return self.lane.job_dir(jid) / "data"

    def marker(self, jid: str) -> Path:
        return self.lane.queue / f"{resume.MARKER_PREFIX}{jid}.json"


class NoModel:
    """The vendor client for a run that must make no model call."""

    @property
    def messages(self) -> Any:
        raise AssertionError("a model call: the resumed revision re-ran a paid stage")


def _docx_bytes(md: str, inputs: Path, out: Path) -> bytes:
    from jobs.drafting import firm as firm_mod
    from jobs.drafting import render

    fmt = firm_mod.load(str(inputs)).data["format"]
    return render.render(md, "mediation_brief", out, fmt)[0].read_bytes()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("HERMES_TIMEZONE", "America/Phoenix")
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "no-requests.db"))
    monkeypatch.delenv(proof_mode.PROOF_ENV, raising=False)
    monkeypatch.setattr(versions, "PAUSE_SECONDS", 0)
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML)
    run_dir = tmp_path / "run"
    queue = run_dir / "drafting-queue"
    queue.mkdir(parents=True)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, queue), customer_yaml=str(tmp_path / "customer.yaml"), audit_append=writer.append
    )
    client = _Client(broker)
    inputs = make_inputs(tmp_path / "inputs")
    pricing = tmp_path / "pricing.json"
    pricing.write_text(json.dumps(PRICING))
    from jobs.budget import PRICING_ENV

    monkeypatch.setenv(PRICING_ENV, str(pricing))
    lane = DraftingLane(
        run_dir=run_dir,
        broker=DraftingBroker(client),
        runner_cmd=[os.environ.get("PYTHON", "python3"), "-c", "raise SystemExit(9)"],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=time.time,  # flight.lane_holds compares the envelope's mtime with the job's end
        queue_dir=queue,
        inputs_dir=str(inputs),
    )
    from jobs.demand import deliver

    filed = _docx_bytes(BRIEF, inputs, tmp_path / "filed.docx")
    notes = deliver.render_plain("# Attorney notes\n\nThe filed draft's notes.\n", tmp_path, "n.docx", "Example")
    matter = Matter({"draft-0001": filed, "notes-0001": notes.read_bytes()})
    w = World(broker, client, lane, db, matter, inputs, pricing)
    monkeypatch.setattr(child_mod, "run_child", w.child)
    real = versions.file_versions
    monkeypatch.setattr(versions, "file_versions", lambda *a, **k: real(*a, **{**k, "tries": 2, "pause": 0}))
    return w


def _revise_block(w: World) -> dict[str, Any]:
    out = []
    for role, fid, name in (
        ("draft", "draft-0001", "Brief.docx"),
        ("attorney_notes", "notes-0001", "Brief - attorney notes.docx"),
    ):
        blob = w.matter.files[fid][-1]
        out.append(
            {"role": role, "file_id": fid, "name": name, "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        )
    return {"prior_job_id": PRIOR, "folder_id": FOLDER, "files": out}


def submit(w: World, ref: str = "<revise-1@mail.firm.example>") -> str:
    """A revision request submitted the way the gateway submits one, with the
    ``revise`` block the broker resolves for a reply to a delivered draft."""
    env = {
        "matter": {"id": MATTER, "number": "100001"},
        "file_to": None,
        "requested_by": ADMIN,
        "request_ref": ref,
        "request_text": REQUEST,
        "document_class": "mediation_brief",
    }
    out = w.broker.handle({"action": "drafting_job_submit", "envelope": env}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID)
    assert out.get("accepted"), out
    jid = out["job_id"]
    q = w.lane.queue / f"{jid}.json"
    rec = json.loads(q.read_text())
    q.write_text(json.dumps({**rec, "revise": _revise_block(w)}))
    return jid


def stuck(w: World) -> str:
    """A revision the lane stopped on its own check: its edit carried a figure
    the brief never states, twice (``revise_unchecked``, failed, SMD's to finish)."""
    jid = submit(w)
    w.model = RunClient(scripted_edit({"XI. CONCLUSION": BAD_CONCLUSION}), scripted_read(), KEY)
    assert w.lane.tick() == "failed"
    assert w.row(jid)["state"] == "failed" and w.row(jid)["reason"].startswith("revise_unchecked: ")
    assert finish.eligible_code("revise_unchecked")
    replied(w, jid)
    w.model = None  # from here no model call is allowed: the lane's paid stages are done
    return jid


def replied(w: World, jid: str) -> None:
    """The stopped job's own reply went out (the gateway's DELIVER turn ran):
    its wake is spent, as on a seat by the time a workspace picks the job up."""
    wake = w.lane._daemon_state(jid).get("wake") or {}
    w.lane._write_state(jid, wake={**wake, "pending": False, "sent_at": time.time()})
    assert w.wakes() == []


def _asks() -> list[dict[str, Any]]:
    from jobs.drafting.finisher import asks

    return [{"i": a["i"], "quote": a["text"]} for a in asks.listed_lines(REQUEST)]


def _block(w: World, words: str) -> int:
    blocks = finish.blocks_of(w.matter.files["draft-0001"][-1])
    return next(b["n"] for b in blocks if words in b["text"])


def rows(w: World, *, added: str = ADDED) -> list[dict[str, Any]]:
    """The workspace's edit rows for REQUEST: ask 1 in the conclusion's own
    words, ask 2 as a sentence after it."""
    n = _block(w, "recognize the strength of her case")
    return [
        {"ask": 1, "region": f"block:{n}", "old": "recognize the strength of her case", "new": "value her case fairly"},
        {"ask": 2, "op": "insert", "after": f"block:{n}", "new": added},
    ]


def _kw(w: World, reader: str = MET) -> dict[str, Any]:
    return {"seat_factory": lambda: w.matter, "firm_name": lambda: "Example Firm", "ask_factory": _reader(reader)}


def hand_back(w: World, jid: str, edits: Any = None, **kw: Any) -> dict[str, Any]:
    """The session's two calls through the markers' answerer: inputs, then its rows."""
    got = serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **{**_kw(w), **kw})
    assert got.get("ok"), got
    req = {"op": "finish", "job_id": jid, "edits": rows(w) if edits is None else edits, "asks": _asks()}
    return serve.answer(w.lane, req, **{**_kw(w), **kw})


def assert_handed_back(w: World, jid: str, got: dict[str, Any]) -> None:
    """The finisher's half: accepted, handed back, nothing filed, nothing sent."""
    assert got.get("ok") is True and got.get("accepted") is True, got
    assert got.get("outcome") == "handed_back", got
    assert got.get("filed") is not True, got  # the finisher never files
    assert w.matter.uploads == 0 and w.matter.sent == []
    assert w.audits("DELIVERY_PROVEN", jid) == []
    assert w.row(jid)["state"] == "failed" and w.wakes() == []  # nobody is told anything yet
    assert w.marker(jid).is_file()  # the lane's own resume marker, the lane's to take
    revised = (w.data(jid) / "revised.md").read_text(encoding="utf-8")
    assert "value her case fairly" in revised and "recognize the strength of her case" not in revised
    assert json.loads((w.data(jid) / "revision.json").read_text(encoding="utf-8"))["statuses"]
    assert not (w.lane.job_dir(jid) / "finisher" / "flight.json").exists()  # no filing record: no filing


def lane_runs(w: World, jid: str) -> str:
    """The lane takes its marker and runs the job: the ledger state it ends in."""
    assert resume.take_requests(w.lane) == [jid]
    assert not w.marker(jid).exists()
    return w.lane.tick()
