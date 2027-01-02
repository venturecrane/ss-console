"""The scripts the library keeper's seat calls run on the seat (seat_stock.py, 2026-12-21).

Each is a constant: the tasks python runs it with its arguments as base64 JSON (the hermes ones) or argv (the
root one), and it prints one line after ``@@SEAT@@``. Ids, codes, digests and times come back; a file's bytes
and words stay on the seat, and its name only in a listing.

* :data:`MATTERS_SCRIPT`: the matters and the Document Library's matter and folder; ``library.state`` is
  ``unreadable`` when the library is authored and its matter or folder could not be found, never a guess.
* :data:`LISTING_SCRIPT`: each matter's live Word files.
* :data:`JUDGE_SCRIPT`: each file downloaded and judged. A download that failed is ``download_failed`` (judged
  again next run); a file that downloaded and is not a readable Word file is ``unreadable``. A pick carries the
  sha256 of the example the library would store (``stock.example_made``, saved fonts dropped) as ``made_sha``,
  and the verdict that example's size (``made_size``).
* :data:`MAKE_SCRIPT`: one pick made into an example in a folder of /tmp (mode 0700, the hermes user's; root
  reads it), removed again on any failure; it answers the sha256 of the made bytes, computed in memory, which
  the root submit is given (``--sha256``) and refuses any other bytes under.
* :data:`RECORD_SCRIPT`: as root, the write record's rows that name a file the Operator filed: the connector's
  document writes (``SMOKEBALL_WRITE``), and the task runner's deliveries, which are exempt from those
  (``smokeball_connector/write_record.py``): ``DELIVERY_PROVEN`` (``files[]``: file id and sha256, every kind of work)
  and each kind's ``*_JOB_DELIVERED`` or ``*_TASK_DELIVERED`` row (``files[]``, a file id or sha256 where the kind keeps
  one). A ``*_JOB_ADDED`` row (files SMD added by hand) and a delivery's cited sources are not read. ``first_ts`` is
  when the record began: the later of the first connector write and the first delivery proof, so the record
  speaks only for files created after every writer was recorded. ``seat_since`` is the earliest row of any
  kind (``uploader`` module doc, THE SEAT'S START): the Operator did nothing on the firm before it. A database file that does not exist answers
  ``absent`` (a seat with no record yet); any other failure to read it (locked, corrupt, no table) answers
  ``record_unreadable``, which stops the keeper's run: nothing is judged without a record that exists.
"""

from __future__ import annotations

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
lib = {"matter_id": "", "folder_id": "", "state": "none"}
cfg = L.load_library_config()
if cfg.authored and cfg.matter_number:
    try:
        lib["matter_id"] = L.find_matter_id(c, cfg.matter_number) or ""
        if lib["matter_id"] and cfg.folder_name:
            lib["folder_id"] = L.find_folder_id(c, lib["matter_id"], cfg.folder_name) or ""
    except Exception:
        pass
    lib["state"] = "ok" if lib["matter_id"] and (lib["folder_id"] or not cfg.folder_name) else "unreadable"
say({"ok": True, "matters": [m for m in out if m["id"]], "library": lib})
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

#: A kind the keeper asks about that the seat's own tasks package does not know (its rule or its example slot came
#: in a release the seat has not taken): the file is not judged and nothing is kept (``stock_keeper``).
SEAT_BEHIND = "kind_not_on_seat"

JUDGE_SCRIPT = (
    _HEAD
    + f"\nSEAT_BEHIND = {SEAT_BEHIND!r}"
    + """
import inspect
from tasks.firmbase import adopt, own_papers, uploader
from tasks.firmbase.hunt_rules import RULES
from tasks.library_setup import stock
from smokeball_connector.form_letter_facts import responsible_attorney
firm = frozenset(q.get("firm_digests") or [])
# A seat whose jobs package predates a verdict input judges without it; the workspace settles those codes again.
TAKES = set(inspect.signature(uploader.verdict).parameters)
EXTRA = {k: v for k, v in (("exclusive", q.get("exclusive", True) is not False),
                           ("seat_since", q.get("seat_since") or None)) if k in TAKES}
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
        digests={k: frozenset(v) for k, v in (w.get("digests") or {}).items()}, read=bool(w.get("read")),
        since=str(w.get("since") or ""), first_write=dict(w.get("first_write") or {}),
        delivered=dict(w.get("delivered") or {}))
def made_of(kind, blob, set_type):
    made, _answer = stock.example_made(kind, blob, set_type, ours=False)
    return (None, 0) if made is None else (hashlib.sha256(made.data).hexdigest(), len(made.data))
def judge_one(it, one):
    fid, mid, kind = it["file_id"], it["matter_id"], it.get("kind")
    if kind and (kind not in RULES or kind not in stock.EXAMPLE_KINDS):
        return {**one, "code": SEAT_BEHIND}  # this seat's jobs package predates the kind: nothing downloaded
    try:
        info, blob = c.download_file(mid, fid)
    except Exception:
        return {**one, "code": "download_failed"}
    sha = hashlib.sha256(blob).hexdigest()
    try:
        marks = adopt.marks(blob)
    except Exception:
        return {**one, "code": "unreadable", "sha256": sha}
    ours, ours_code = uploader.verdict(fid, it.get("owner") or None, written(it.get("written") or {}),
        q.get("own_owner") or None, marks, bool(it.get("library_copy")), firm, sha, it.get("created") or None,
        **EXTRA)
    one.update(ours=ours, ours_code=ours_code, sha256=sha, marks=list(marks))
    if kind:
        row = {"id": fid, "matter_id": mid, "versionId": it.get("version") or "", "dateModified": it.get("saved") or "",
               "name": str(info.get("name") or "")}
        who = None if RULES[kind].signed else responsible(mid)
        got = own_papers.judge(kind, row, blob, q["roster"], who, ours)
        if isinstance(got, own_papers.Skip):
            one["code"] = got.code
        else:
            pick = {k: getattr(got, k) for k in got.__dataclass_fields__}
            made, size = made_of(kind, blob, got.set_type)
            if made is None:
                one["code"] = "not_an_example"
            else:
                pick["made_sha"] = made if made != sha else None
                one["code"], one["pick"], one["made_size"] = "pick", pick, size
    return one
out = []
for it in q["items"]:
    one = {"file_id": it["file_id"], "version": it.get("version") or "", "kind": it.get("kind"), "ours": None,
           "ours_code": "not_judged"}
    try:
        out.append(judge_one(it, one))
    except Exception as exc:  # one file never sinks its batch: it is a failure of that file alone
        out.append({**one, "code": "judge_failed", "error": type(exc).__name__})
say({"ok": True, "judged": out})
"""
)

MAKE_SCRIPT = (
    _HEAD
    + """
import shutil, tempfile
from pathlib import Path
from tasks.library_setup import stock
d = tempfile.mkdtemp(prefix="smd-stock-", dir="/tmp")  # 0700, the hermes user's: root reads it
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
            done = True
            say({"ok": True, "dir": d, "made_sha": hashlib.sha256(made.data).hexdigest()})
finally:
    if not done:
        shutil.rmtree(d, ignore_errors=True)
"""
)

RECORD_SCRIPT = """
import json, os, re, sqlite3, sys
db, after_ts, after_id, limit = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
FILES = re.compile(r"(?:^|/)matters/[^/?#]+/documents/files(?:/[^/?#]+/content)?/?$")
FID = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
TYPES = ("(action_type IN ('SMOKEBALL_WRITE', 'DELIVERY_PROVEN') OR action_type LIKE '%JOB%DELIVERED'"
         " OR action_type LIKE '%TASK%DELIVERED')")
if not os.path.exists(db):
    print("@@SEAT@@" + json.dumps({"ok": True, "absent": True, "first_ts": "", "seat_since": "", "rows": [],
                                   "more": False}))
    raise SystemExit
try:
    c = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=5.0)
    firsts = [c.execute("SELECT MIN(ts) FROM audit_log WHERE action_type = ?", (t,)).fetchone()[0]
              for t in ("SMOKEBALL_WRITE", "DELIVERY_PROVEN")]
    seat_since = c.execute("SELECT MIN(ts) FROM audit_log").fetchone()[0] or ""
    got = c.execute(
        "SELECT id, ts, action_type, input_digest, metadata FROM audit_log WHERE " + TYPES +
        " AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT ?", (after_ts, after_ts, after_id, limit)).fetchall()
except sqlite3.Error:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "record_unreadable"}))
    raise SystemExit
def write_row(rid, ts, digest, m):
    path = str(m.get("path") or "").split("?", 1)[0]
    if not FILES.search(path):
        return [{"id": rid, "ts": ts}]
    status = m.get("status")
    return [{"id": rid, "ts": ts, "phase": str(m.get("phase") or ""), "method": str(m.get("method") or ""),
             "path": path, "returned_id": str(m.get("returned_id") or ""),
             "status": status if isinstance(status, int) else None, "error": bool(m.get("error")),
             "body_sha256": str(m.get("body_sha256") or digest or "")}]
def delivered_rows(rid, ts, m):
    out = []
    for f in m.get("files") if isinstance(m.get("files"), list) else []:
        f = f if isinstance(f, dict) else {}
        fid, sha = str(f.get("file_id") or ""), str(f.get("sha256") or "")
        fid, sha = (fid if FID.match(fid) else ""), (sha if SHA.match(sha) else "")
        if fid or sha:
            out.append({"id": rid, "ts": ts, "phase": "delivered", "file_id": fid, "body_sha256": sha})
    return out or [{"id": rid, "ts": ts}]
rows = []
for rid, ts, kind, digest, meta in got:
    try:
        m = json.loads(meta or "{}")
    except ValueError:
        m = {}
    m = m if isinstance(m, dict) else {}
    if kind == "SMOKEBALL_WRITE":
        rows += write_row(rid, ts, digest, m)
    elif kind == "DELIVERY_PROVEN" or str(kind).endswith(("_JOB_DELIVERED", "_TASK_DELIVERED")):
        rows += delivered_rows(rid, ts, m)
    else:
        rows.append({"id": rid, "ts": ts})
first = max([t for t in firsts if t] or [""])
print("@@SEAT@@" + json.dumps({"ok": True, "first_ts": first, "seat_since": seat_since, "rows": rows,
                               "more": len(got) >= limit}))
"""

__all__ = ["JUDGE_SCRIPT", "LISTING_SCRIPT", "MAKE_SCRIPT", "MATTERS_SCRIPT", "RECORD_SCRIPT"]
