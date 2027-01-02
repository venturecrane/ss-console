"""An invented firm for the library keeper's tests (test_stock_keeper.py): 30 matters, 200 Word files, three
roster attorneys, and a seat that runs the keeper's OWN seat scripts (seat_stock.py) in this process against a
fake Smokeball client, a fake write record (sqlite, the audit_log's shape) and a fake library writer. Every
name, id and word here is invented."""

from __future__ import annotations

import base64
import contextlib
import datetime
import errno
import hashlib
import io
import json
import re
import shlex
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

#: A space, a hyphen and an apostrophe: the verb's attorney key must take each.
ATTORNEYS = ("Avery Quill-Feather", "Blair O'Thornbury", "Casey Morrowind")
STAFF = {f"S{i}": name for i, name in enumerate(ATTORNEYS, 1)}
SENTINEL = "@@SEAT@@"


def docx(paras: list[str], author: str = "Office Staff", style: str | None = None) -> bytes:
    from docx import Document

    d = Document()
    d.core_properties.author = author
    d.core_properties.last_modified_by = author
    if style:
        from docx.enum.style import WD_STYLE_TYPE

        d.styles.add_style(style, WD_STYLE_TYPE.PARAGRAPH)
    for p in paras:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def with_font(blob: bytes) -> bytes:
    """The paper as Word saves it with a font embedded: the library stores it with the font dropped, so the
    stored file's sha256 is not the source's."""
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            out.writestr(info, src.read(info.filename))
        out.writestr("word/fonts/font1.odttf", b"invented font bytes")
    return buf.getvalue()


def _words(token: str, n: int) -> list[str]:
    line = " ".join(f"word{token}{i % 17}" for i in range(40))
    return [line] * (n // 40)


def brief(attorney: str, token: str, **kw: Any) -> bytes:
    """A mediation brief the attorney signs: caption, court, about 1,600 words, signature."""
    paras = [f"{attorney} (SBN 100)", "SUPERIOR COURT OF THE STATE OF CALIFORNIA", "MEDIATION BRIEF"]
    return docx([*paras, *_words(token, 1600), "Respectfully submitted,", attorney, "Attorney for Plaintiff"], **kw)


def memo(token: str) -> bytes:
    """An unsigned case memo of about 600 words: whose it is is the matter's responsible attorney."""
    return docx(["MEMORANDUM", "Re: case evaluation", *_words(token, 600)])


WRITTEN = datetime.date(2026, 12, 22)  # the day the invented dates below were chosen against
_DAY = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")


def days_on() -> int:
    """Whole days passed since :data:`WRITTEN`."""
    return (datetime.datetime.now(datetime.timezone.utc).date() - WRITTEN).days


def today(text: str) -> str:
    """``text`` with each date in it moved as many whole days as have passed since :data:`WRITTEN`, so a paper
    saved "last July" is still last July to code that reads the real clock, however long after this was written."""
    moved = datetime.timedelta(days=days_on())

    def shift(m: re.Match[str]) -> str:
        return (datetime.date(int(m[1]), int(m[2]), int(m[3])) + moved).isoformat()

    return _DAY.sub(shift, text)


@dataclass
class World:
    """The firm, its seat and what the seat was asked."""

    root: Path
    matters: list[dict[str, Any]] = field(default_factory=list)
    files: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    blobs: dict[str, bytes] = field(default_factory=dict)
    examples: list[dict[str, Any]] = field(default_factory=list)
    superseded: list[dict[str, Any]] = field(default_factory=list)
    roster: bytes | None = None
    answer: Callable[[dict[str, Any]], dict[str, Any]] = lambda side: {"status": "installed", "reasons": []}
    fail_listing: set[str] = field(default_factory=set)
    fail_download: set[str] = field(default_factory=set)
    #: Files that download and are in no listing (a held example's file the listing does not show).
    unlisted: set[str] = field(default_factory=set)
    folder: str | None = "F-lib"
    calls: list[str] = field(default_factory=list)
    sweeps: list[str] = field(default_factory=list)
    answers: list[dict[str, Any]] = field(default_factory=list)
    modes: list[int] = field(default_factory=list)
    #: The codes the broker's verb refused a submission with.
    refused: list[str] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)
    submitted: list[str] = field(default_factory=list)
    kill: Callable[[str], None] = lambda op: None

    @property
    def db(self) -> Path:
        return self.root / "audit.db"

    def add(
        self,
        mid: str,
        fid: str,
        name: str,
        blob: bytes | None,
        saved: str,
        owner: str = "U-staff",
        folder: str = "F-root",
    ) -> None:
        saved = today(saved)
        row = {"id": fid, "name": name, "fileExtension": ".docx", "dateModified": saved, "dateCreated": saved,
               "versionId": f"v-{fid}", "ownerId": owner, "sizeBytes": len(blob or b"x"), "folder": {"id": folder}}  # fmt: skip
        self.files.setdefault(mid, []).append(row)
        if blob is not None:
            self.blobs[fid] = blob

    def record(self, rows: list[tuple[str, str, str, dict[str, Any]]], action: str = "SMOKEBALL_WRITE") -> None:
        """(id, ts, input digest, metadata) rows of the write record, of one action type."""
        c = sqlite3.connect(self.db)
        c.execute(
            "CREATE TABLE IF NOT EXISTS audit_log (id TEXT PRIMARY KEY, ts TEXT NOT NULL, action_type TEXT NOT NULL, "
            "actor TEXT NOT NULL, input_digest TEXT, metadata TEXT)"
        )
        for rid, ts, digest, meta in rows:
            c.execute(
                "INSERT INTO audit_log VALUES (?, ?, ?, 'operator', ?, ?)",
                (rid, today(ts), action, digest, today(json.dumps(meta))),
            )
        c.commit()
        c.close()


def firm(root: Path) -> World:
    """30 matters (20 Open, 5 Pending, 5 Closed lately), 200 Word files: per attorney four signed mediation briefs
    and one named a draft, and two case memos on that attorney's matters; the rest notes no rule reads."""
    w = World(root)
    for i in range(1, 31):
        status = "Open" if i <= 20 else "Pending" if i <= 25 else "Closed"
        w.matters.append(
            {"id": f"M{i:02d}", "status": status, "closedDate": today("2026-06-01"), "staff": f"S{(i - 1) % 3 + 1}"}
        )
    for a, name in enumerate(ATTORNEYS):
        mid = f"M{a + 1:02d}"
        for n in range(4):
            w.add(
                mid, f"B{a}{n}", f"Mediation Brief {a}{n}.docx", brief(name, f"b{a}{n}"), f"2026-0{n + 1}-10T00:00:00Z"
            )
        w.add(mid, f"D{a}", f"Mediation Brief {a} DRAFT.docx", brief(name, f"d{a}"), "2026-09-10T00:00:00Z")
        for n in range(2):
            mm = f"M{a + 4 + 3 * n:02d}"  # a matter this attorney is responsible for
            w.add(mm, f"E{a}{n}", f"Case Evaluation Memo {a}{n}.docx", memo(f"e{a}{n}"), f"2026-0{n + 2}-01T00:00:00Z")
    k = 0
    while sum(len(v) for v in w.files.values()) < 200:
        mid = w.matters[k % 30]["id"]
        w.add(mid, f"L{k:03d}", f"Intake notes {k}.docx", None, "2025-01-01T00:00:00Z")
        k += 1
    people = [{"name": n, "emails": [f"p{i}@firm.invalid"]} for i, n in enumerate(ATTORNEYS)]
    w.roster = json.dumps({"schema_version": 1, "attorneys": people}).encode()
    w.record([("r0", "2026-01-01T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M30/tasks"})])
    return w


EXPECTED = {f"B{a}{n}" for a in range(3) for n in (1, 2, 3)} | {f"E{a}{n}" for a in range(3) for n in range(2)}


class Client:
    """The firm's Smokeball as the connector's client reads it."""

    def __init__(self, world: World) -> None:
        self.w = world

    def get(self, path: str, **params: Any) -> Any:
        parts = path.strip("/").split("/")
        if parts == ["matters"]:
            ms = [m for m in self.w.matters if m["status"] == params.get("Status")]
            off = int(params.get("Offset") or 0)
            return {"value": ms[off : off + int(params.get("Limit") or 500)]}
        if len(parts) == 4 and parts[2:] == ["documents", "files"]:
            if parts[1] in self.w.fail_listing:
                raise RuntimeError("listing failed")
            self.w.listed.append(parts[1])
            return (
                {"value": [dict(r) for r in self.w.files.get(parts[1], [])]}
                if not params.get("Offset")
                else {"value": []}
            )
        if len(parts) == 2 and parts[0] == "matters":
            m = next(m for m in self.w.matters if m["id"] == parts[1])
            return {"id": m["id"], "personResponsibleStaffId": m["staff"]}
        if parts[0] == "staff":
            first, last = STAFF[parts[1]].split()
            return {"firstName": first, "lastName": last}
        raise AssertionError(path)

    def download_file(self, mid: str, fid: str) -> tuple[dict[str, Any], bytes]:
        if fid in self.w.fail_download:
            raise ConnectionError("download failed")
        row = next((r for r in self.w.files.get(mid, []) if r["id"] == fid), None)
        if row is None and fid not in self.w.unlisted:
            raise KeyError(fid)
        return {"name": row["name"] if row else "Unlisted.docx"}, self.w.blobs[fid]


class Inner:
    """The workspace's RealSeat, as seat_stock.StockSeat uses it: the root calls run here."""

    def __init__(self, world: World) -> None:
        self.w = world
        self.layout = {"TASKS_PYTHON": "jobs-python", "AUDIT_VOLUME_DB": str(world.db)}
        self.probe, self.slug, self.mark = "seat-probe.sh", "example-firm", "mark"

    def broker_env(self) -> str:
        return "SOCK=/x"

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """The RealSeat op a keep's check reads: a matter's responsible attorney."""
        self.w.calls.append(op)
        if op == "matter_attorney":
            m = next((m for m in self.w.matters if m["id"] == args["matter_id"]), None)
            return {"ok": True, "whose": {"name": STAFF.get(m["staff"]) if m else None}}
        raise AssertionError(op)

    @staticmethod
    def _payload(stdout: bytes) -> dict[str, Any]:
        text = stdout.decode()
        if SENTINEL not in text:
            return {"ok": False, "error": "no_payload"}
        got = json.loads(text.split(SENTINEL, 1)[1].strip().splitlines()[0])
        return got if isinstance(got, dict) else {"ok": False, "error": "no_payload"}

    def _read_file(self, path: str) -> bytes | None:
        self.w.calls.append("roster")
        return self.w.roster

    def _root(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        from document_deliverables.seat.calls.seat_stock import RECORD_SCRIPT

        if argv[1:3] == ["-I", "-c"] and argv[3] == RECORD_SCRIPT:
            self.w.calls.append("record")
            return _done(run_script(RECORD_SCRIPT, argv[4:]))
        if argv[1:] == ["-m", "tasks.library_stock_seat", "ledger"]:
            self.w.calls.append("ledger")
            return _done(
                json.dumps(
                    {"state": "ok", "why": "", "examples": self.w.examples, "superseded": self.w.superseded}
                ).encode()
            )
        if argv[0] == "sh" and "library_stock_seat submit" in argv[2]:
            line = next(part for part in argv[2].split(";") if "library_stock_seat submit" in part)
            return self._submit(shlex.split(line))
        if argv[0] == "sh" and "smd-stock-" in argv[2] and "-mmin" in argv[2]:
            self.w.calls.append("sweep")
            self.w.sweeps.append(argv[2])
            return _done(b"")
        raise AssertionError(argv)

    def _submit(self, words: list[str]) -> subprocess.CompletedProcess[bytes]:
        """The seat CLI's own submit (``tasks.library_stock_seat.submit``) speaking to the broker's REAL verb
        (``workspace_broker.library_stock_verbs.submit``, its field rules, the writer's kind registry) with a
        spool in the test's folder; the intake's answer is the world's."""
        import shutil

        from tasks import library_stock_seat as seat_cli

        from workspace_broker import library_stock_verbs as verb

        self.w.calls.append("submit")
        d = Path(words[words.index("--dir") + 1])
        self.w.modes.append(d.stat().st_mode & 0o777)
        store = _Store(self.w.root / "spool")
        got_side: dict[str, Any] = {}

        def request(body: dict[str, Any]) -> dict[str, Any]:
            if body["action"] == "library_stock_submit":
                got_side.update(body)
                saved, verb.ledger_path = verb.ledger_path, lambda: self.w.root / "no-ledger.json"
                try:
                    got = verb.submit(store, body)
                finally:
                    verb.ledger_path = saved
                if got.get("spooled"):
                    self.w.submitted.append(str(body["source_file_id"]))
                else:
                    self.w.refused.append(str(got.get("code")))
                return got
            self.w.kill("submit")
            answer = self.w.answer(got_side)
            if answer.get("state") == "unknown_run":
                return {"ok": True, "run_id": body["run_id"], "state": "unknown_run"}
            if answer["status"] == "installed":
                self.w.examples.append({"file_id": got_side["source_file_id"], "sha256": got_side["sha256"],
                    "kind": got_side["kind"], "attorney": got_side["attorney"], "set_type": got_side["set_type"],
                    "size": len(base64.b64decode(got_side["data_b64"])), "accepted_at": "now"})  # fmt: skip
            return {"ok": True, "run_id": body["run_id"], "state": "complete", **answer}

        sha = words[words.index("--sha256") + 1]
        matter = words[words.index("--source-matter-id") + 1]
        out = seat_cli.submit(request, d, sha, matter, seconds=0.0, clock=lambda: 0.0, sleep=lambda _s: None)
        shutil.rmtree(d)
        self.w.answers.append(out)
        return _done(json.dumps(out).encode())


class _Store:
    """The broker's establishment store, as the verb reads it: a runs folder."""

    def __init__(self, root: Path) -> None:
        self.runs_dir = root / "runs"
        self.results_dir = root / "results"
        self.runs_dir.mkdir(parents=True, exist_ok=True)


def _done(out: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess([], 0, out, b"")


def run_script(script: str, args: list[str]) -> bytes:
    buf = io.StringIO()
    saved = sys.argv
    sys.argv = ["seat", *args]
    try:
        with contextlib.redirect_stdout(buf):
            # The keeper's own seat script, under test: a constant of seat_stock.py, never outside input.
            exec(script, {"__name__": "__seat__"})  # noqa: S102 - the seat script under test, a constant  # nosemgrep: python.lang.security.audit.exec-detected.exec-detected
    except SystemExit:
        pass
    finally:
        sys.argv = saved
    return buf.getvalue().encode()


#: Linux's bound on one argument word (MAX_ARG_STRLEN, 32 pages): past it exec fails with E2BIG.
MAX_ARG_STRLEN = 131072


def seat(world: World, monkeypatch: Any) -> Any:
    """A StockSeat whose hermes scripts run here, on the fake client."""
    import smokeball_connector.client as client_mod
    from smokeball_connector import library as L

    from document_deliverables.seat.calls.seat_stock import StockSeat

    monkeypatch.setattr(client_mod, "build_client_from_env", lambda: Client(world))
    monkeypatch.setattr(
        L,
        "load_library_config",
        lambda: L.LibraryConfig(authored=True, matter_number="LIB-1", folder_name="Document Library"),
    )
    monkeypatch.setattr(L, "find_matter_id", lambda c, n: "M30")
    monkeypatch.setattr(L, "find_folder_id", lambda c, m, n: world.folder)

    class InProc(StockSeat):
        def _run(self, code: str) -> dict[str, Any]:
            from document_deliverables.seat.calls import seat_stock as SS

            ops = {SS.MATTERS_SCRIPT: "matters", SS.LISTING_SCRIPT: "listing", SS.JUDGE_SCRIPT: "judge",
                   SS.MAKE_SCRIPT: "make"}  # fmt: skip
            op = next(v for k, v in ops.items() if code.endswith(f"exec({k!r})"))
            world.calls.append(op)
            world.kill(op)
            if len(code.encode()) > MAX_ARG_STRLEN:  # as Linux refuses it, here and on the seat
                raise OSError(errno.E2BIG, "Argument list too long")
            return Inner._payload(run_script(code, []))  # the very word the seat's python runs

    return InProc(Inner(world))


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


__all__ = ["ATTORNEYS", "EXPECTED", "World", "brief", "docx", "firm", "memo", "seat", "sha", "with_font"]
