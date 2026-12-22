"""The seat reads and writes the library keeper needs (stock_keeper.py), each one bounded seat call (2026-12-21).

The keeper runs on the firm's ops workspace and keeps the firm's Document Library stocked with each roster
attorney's own finished papers. These are its calls, made through the workspace's own seat (``RealSeat``,
seat_calls.py, which this wraps and never extends):

* ``matters``: the ids and statuses of the firm's Open and Pending matters, and of its Closed ones closed
  within ``hunt.RECENT_YEARS``; and the Document Library's matter and folder ids (the connector's own
  ``load_library_config``, ``find_matter_id``, ``find_folder_id``). As the hermes user, the jobs python.
* ``listing``: the live Word files of at most :data:`CHUNK` matters, a row each (id, name, dates, version,
  owner, folder, size), and None for a matter whose listing failed. NAMES ARE CLIENT TEXT: the keeper keeps
  them in its own folder on the workspace volume and nowhere else.
* ``judge``: JUDGED ON THE SEAT. Each file is downloaded there, its marks read (``adopt.marks``), the
  Operator's-or-not verdict taken (``uploader.verdict``, from the write record and owner the workspace
  passes), and, for a candidate, the paper judged (``own_papers.judge``): only codes, ids and the pick's
  fields come back, never a file's bytes or name. This moves no document to the workspace (about 1,800
  candidates on the first firm); the bytes stay where the firm's files already are.
* ``record``: the seat's write record's document rows after a cursor, read only as root (ids, methods,
  digests and times only).
* ``ledger``: the library's examples and retired entries (``jobs.library_stock_seat ledger``), root.
* ``roster``: the firm's roster's attorneys, by name, or why it could not be read.
* ``submit``: one pick made into an example on the seat (``stock.example_made`` then ``stock.write`` into a
  folder of /tmp, as the hermes user), then stocked (``jobs.library_stock_seat submit``, root), the folder
  removed by the same root command. A folder a killed keeper left is removed by the next submit.

Arguments travel as base64 JSON of ids, versions, digests and the roster's names; never a file's name or words.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
from typing import Any

#: Matters per listing call.
CHUNK = 60
#: Files per judging call.
JUDGE_BATCH = 40
#: Write-record rows per call.
RECORD_PAGE = 5000
#: The made example's folder on the seat, and how old a left one is before the next submit removes it.
SPOOL_PREFIX = "/tmp/smd-stock-"
SPOOL_STALE_MIN = 60
#: How long the root submit waits for the intake (``library_stock_seat.WAIT_SECONDS``).
SUBMIT_WAIT_S = 240
_ID = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")
_SPOOL = re.compile(r"^/tmp/smd-stock-[0-9A-Za-z_]{1,40}$")

_HEAD = """
import base64, hashlib, json, sys
from smokeball_connector.client import build_client_from_env
q = json.loads(base64.b64decode(sys.argv[1]).decode())
c = build_client_from_env()
def say(v):
    print("@@SEAT@@" + json.dumps(v))
"""

MATTERS_SCRIPT = (
    _HEAD
    + """
from smokeball_connector import library as L
out = []
for status in ("Open", "Pending", "Closed"):
    offset = 0
    while True:
        r = c.get("/matters", Status=status, IsLead=False, Limit=500, Offset=offset) or {}
        page = r.get("value") if isinstance(r, dict) else None
        page = [m for m in page or [] if isinstance(m, dict)]
        for m in page:
            if status == "Closed" and str(m.get("closedDate") or "") < q["closed_since"]:
                continue
            out.append({"id": str(m.get("id") or ""), "status": status})
        if len(page) < 500:
            break
        offset += 500
lib_mid = lib_fid = ""
cfg = L.load_library_config()
if cfg.authored and cfg.matter_number:
    lib_mid = L.find_matter_id(c, cfg.matter_number) or ""
    if lib_mid and cfg.folder_name:
        lib_fid = L.find_folder_id(c, lib_mid, cfg.folder_name) or ""
say({"ok": True, "matters": [m for m in out if m["id"]], "library": {"matter_id": lib_mid, "folder_id": lib_fid}})
"""
)

LISTING_SCRIPT = (
    _HEAD
    + """
from smokeball_connector.library import ListingFailed, list_matter_files
KEEP = ("id", "name", "dateModified", "dateCreated", "versionId", "ownerId", "sizeBytes")
got = {}
for mid in q["matters"]:
    try:
        files = list_matter_files(c, mid)
    except ListingFailed:
        got[mid] = None
        continue
    rows = []
    for f in files:
        if f.get("isDeleted") or f.get("isCancelled") or str(f.get("fileExtension") or "").lower() != ".docx":
            continue
        row = {k: f.get(k) for k in KEEP}
        row["folder_id"] = str((f.get("folder") or {}).get("id") or f.get("folderId") or "")
        rows.append(row)
    got[mid] = rows
say({"ok": True, "listed": got})
"""
)

JUDGE_SCRIPT = (
    _HEAD
    + """
from jobs.firmbase import adopt, own_papers, uploader
from jobs.firmbase.hunt_rules import RULES
from smokeball_connector.form_letter_facts import responsible_attorney
firm = frozenset(q.get("firm_digests") or [])
resp = {}
def responsible(mid):
    if mid not in resp:
        try:
            resp[mid] = responsible_attorney(c, c.get("/matters/" + mid) or {})
        except Exception:
            resp[mid] = None
    return resp[mid]
def written(w):
    return uploader.Written(created=frozenset(w.get("created") or ()), content=frozenset(w.get("content") or ()),
        digests={k: frozenset(v) for k, v in (w.get("digests") or {}).items()}, read=bool(w.get("read")))
out = []
for it in q["items"]:
    fid, mid, kind = it["file_id"], it["matter_id"], it.get("kind")
    one = {"file_id": fid, "version": it.get("version") or "", "kind": kind}
    try:
        info, blob = c.download_file(mid, fid)
        marks = adopt.marks(blob)
    except Exception:
        out.append({**one, "code": "unreadable", "ours": None, "ours_code": "not_judged"})
        continue
    ours, ours_code = uploader.verdict(fid, it.get("owner") or None, written(it.get("written") or {}),
        q.get("own_owner") or None, marks, bool(it.get("library_copy")), firm)
    one.update(ours=ours, ours_code=ours_code, sha256=hashlib.sha256(blob).hexdigest())
    if kind:
        row = {"id": fid, "matter_id": mid, "versionId": it.get("version") or "", "dateModified": it.get("saved") or "",
               "name": str(info.get("name") or "")}
        who = None if RULES[kind].signed else responsible(mid)
        got = own_papers.judge(kind, row, blob, q["roster"], who, ours)
        if isinstance(got, own_papers.Skip):
            one["code"] = got.code
        else:
            one["code"], one["pick"] = "pick", {k: getattr(got, k) for k in got.__dataclass_fields__}
    out.append(one)
say({"ok": True, "judged": out})
"""
)

MAKE_SCRIPT = (
    _HEAD
    + """
import os, shutil, tempfile
from pathlib import Path
from jobs.library_setup import stock
d = tempfile.mkdtemp(prefix="smd-stock-", dir="/tmp")
done = False
try:
    info, blob = c.download_file(q["matter_id"], q["file_id"])
    if hashlib.sha256(blob).hexdigest() != q["sha256"]:
        say({"ok": False, "error": "changed"})
    else:
        made, answer = stock.example_made(q["kind"], blob, q["set_type"], ours=False)
        if made is None:
            say({"ok": False, "error": "refused", "code": str(answer.get("code") or "refused")})
        else:
            stock.write(Path(d), made, q["kind"], q["file_id"], q["version"], q["attorney"], stock.EXAMPLE,
                        source_matter_id=q["matter_id"])
            os.chmod(d, 0o755)
            done = True
            say({"ok": True, "dir": d})
finally:
    if not done:
        shutil.rmtree(d, ignore_errors=True)
"""
)

RECORD_SCRIPT = """
import json, re, sqlite3, sys
db, after_ts, after_id, limit = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
FILES = re.compile(r"(?:^|/)matters/[^/?#]+/documents/files(?:/[^/?#]+/content)?/?$")
try:
    c = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=5.0)
    first = c.execute("SELECT MIN(ts) FROM audit_log WHERE action_type = 'SMOKEBALL_WRITE'").fetchone()[0]
    got = c.execute(
        "SELECT id, ts, input_digest, metadata FROM audit_log WHERE action_type = 'SMOKEBALL_WRITE' "
        "AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT ?", (after_ts, after_ts, after_id, limit)).fetchall()
except sqlite3.Error:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "record_unreadable"}))
    raise SystemExit
rows = []
for rid, ts, digest, meta in got:
    try:
        m = json.loads(meta or "{}")
    except ValueError:
        m = {}
    path = str(m.get("path") or "").split("?", 1)[0]
    if not isinstance(m, dict) or not FILES.search(path):
        rows.append({"id": rid, "ts": ts})
        continue
    status = m.get("status")
    rows.append({"id": rid, "ts": ts, "phase": str(m.get("phase") or ""), "method": str(m.get("method") or ""),
                 "path": path, "returned_id": str(m.get("returned_id") or ""),
                 "status": status if isinstance(status, int) else None, "error": bool(m.get("error")),
                 "body_sha256": str(m.get("body_sha256") or digest or "")})
print("@@SEAT@@" + json.dumps({"ok": True, "first_ts": first or "", "rows": rows, "more": len(got) >= limit}))
"""


def _b64(value: Any) -> str:
    return base64.b64encode(json.dumps(value, sort_keys=True).encode()).decode()


def _last_json(stdout: bytes) -> dict[str, Any] | None:
    for line in reversed(stdout.decode("utf-8", "replace").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                got = json.loads(line)
            except ValueError:
                return None
            return got if isinstance(got, dict) else None
    return None


class StockSeat:
    """The keeper's seat: a workspace's ``RealSeat`` (``_root``, ``_read_file``, ``_payload``, ``layout``,
    ``probe``, ``slug``, ``mark``, ``broker_env``), and these calls on it."""

    def __init__(self, seat: Any) -> None:
        self.seat = seat

    # -- transport ---------------------------------------------------------------------------------

    def _hermes(self, script: str, payload: Any) -> dict[str, Any]:
        """One script in the seat's jobs python as the hermes user, through seat-probe.sh, bounded on the seat."""
        from workrunner_adapters.seat_calls import BY, TIMEOUT_S
        from workrunner_adapters.seat_errors import probe_env, run_call

        s = self.seat
        code = f"import sys;sys.argv=['seat',{json.dumps(_b64(payload))}];exec({script!r})"
        done = run_call(
            [str(s.probe), s.slug, s.layout["JOBS_PYTHON"], "-c", code],
            TIMEOUT_S,
            run=subprocess.run,
            sleep=time.sleep,
            clock=time.monotonic,
            capture_output=True,
            env={**os.environ, "SMD_ACTOR": BY, **probe_env(TIMEOUT_S, s.mark)},
        )
        got: dict[str, Any] = s._payload(done.stdout)
        return got

    # -- the calls ---------------------------------------------------------------------------------

    def matters(self, closed_since: str) -> dict[str, Any]:
        return self._hermes(MATTERS_SCRIPT, {"closed_since": closed_since})

    def listing(self, matter_ids: list[str]) -> dict[str, Any]:
        return self._hermes(LISTING_SCRIPT, {"matters": list(matter_ids)[:CHUNK]})

    def judge(
        self, items: list[dict[str, Any]], roster: list[str], own_owner: str | None, firm: list[str]
    ) -> dict[str, Any]:
        payload = {"items": items[:JUDGE_BATCH], "roster": roster, "own_owner": own_owner, "firm_digests": firm}
        return self._hermes(JUDGE_SCRIPT, payload)

    def record(self, after_ts: str, after_id: str) -> dict[str, Any]:
        from workrunner_adapters.seat_calls import SENTINEL

        db = self.seat.layout.get("AUDIT_VOLUME_DB")
        if not db:  # never guessed: a record read from the wrong place would speak for no file
            return {"ok": False, "error": "no_layout"}
        argv = [self.seat.layout["JOBS_PYTHON"], "-I", "-c", RECORD_SCRIPT, db, after_ts, after_id, str(RECORD_PAGE)]
        out = self.seat._root(argv).stdout
        if SENTINEL.encode() not in out:
            return {"ok": False, "error": "no_payload"}
        return dict(self.seat._payload(out))

    def ledger(self) -> dict[str, Any]:
        done = self.seat._root([self.seat.layout["JOBS_PYTHON"], "-m", "jobs.library_stock_seat", "ledger"])
        got = _last_json(done.stdout)
        if got is None or got.get("state") not in ("ok", "empty"):
            return {"ok": False, "error": "ledger_unreadable"}
        return {"ok": True, **got}

    def roster(self) -> dict[str, Any]:
        """The roster's attorneys by name; ``roster_unreadable`` when it is absent or cannot be read (never
        "nobody")."""
        from operator_connector_sdk.library import roster as roster_mod

        from workrunner_adapters import firm_rules

        data = self.seat._read_file(firm_rules.roster_path())
        found = roster_mod.parse(data.decode("utf-8", "replace")) if data and data.strip() else None
        if found is None or found.status != roster_mod.OK or not found.attorneys:
            return {"ok": False, "error": "roster_unreadable"}
        return {"ok": True, "names": [p.name for p in found.attorneys]}

    def submit(self, pick: dict[str, Any]) -> dict[str, Any]:
        """``{status, reasons}``: the library's answer (``library_stock_seat``), or ``made_<error>`` when the
        example could not be made on the seat (the file changed, or the stock refused it)."""
        if not (_ID.match(str(pick.get("matter_id") or "")) and _ID.match(str(pick.get("file_id") or ""))):
            return {"status": "unreadable", "reasons": ["bad_id"]}
        ask = {k: pick.get(k) for k in ("matter_id", "file_id", "sha256", "kind", "set_type", "version")}
        made = self._hermes(MAKE_SCRIPT, {**ask, "attorney": pick.get("attorney_key") or None})
        if not made.get("ok"):
            return {"status": f"made_{made.get('error') or 'failed'}", "reasons": [str(made.get("code") or "")]}
        spool = str(made.get("dir") or "")
        if not _SPOOL.match(spool):
            return {"status": "made_failed", "reasons": ["bad_spool"]}
        s, jobs_py = self.seat, self.seat.layout["JOBS_PYTHON"]
        line = (
            f"find /tmp -maxdepth 1 -name 'smd-stock-*' -mmin +{SPOOL_STALE_MIN} -exec rm -rf {{}} + ; "
            f"env {s.broker_env()} {jobs_py} -m jobs.library_stock_seat submit --dir {spool} "
            f"--source-matter-id {pick['matter_id']} --wait {SUBMIT_WAIT_S}; rc=$?; rm -rf {spool}; exit $rc"
        )
        try:
            got = _last_json(s._root(["sh", "-c", line]).stdout)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            got = None  # the submit may have reached the broker: waited for in the ledger, never sent again
        if got is None:
            return {"status": "timeout", "reasons": ["no answer read; the run may still complete"]}
        return {"status": str(got.get("status") or "error"), "reasons": [str(r) for r in got.get("reasons") or []]}


__all__ = ["CHUNK", "JUDGE_BATCH", "StockSeat"]
