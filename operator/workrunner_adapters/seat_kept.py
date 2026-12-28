"""Every job the seat still keeps, per queue: ids and codes only, read only (mixed into seat_calls ``RealSeat``).

``kept_jobs`` lists, for each queue it is given (``specs``: a tag, the queue folder, the folder of job dirs),
every waiting envelope (``<queue>/<job>.json``) and every envelope a job dir still keeps
(``<jobs>/<job>/envelope.json``, until the seat wipes it), the queued copy first. Of each envelope it returns
the job id, where it was read, and the three fields that say its kind (``document_class``, whether it is a
revision, whether it updates a delivered chronology): never the matter, the request or a name. One root
python on the seat, reading files, writing nothing.

The readiness sweep (readiness_sweep.py) builds the specs from the seat's layout and reads each kind from the
answer, so the sweep finds the replayable requests itself.

The queue and job dirs are wiped once a job is delivered; the seat's own record of every job it ran is its
lanes' ledgers in the audit db. ``ledger_jobs`` lists them (ids and codes only), so a kind the seat ran by its
own route, with no workspace home, is found all the same; ``ledger_row`` reads one job's row and
``revise_parts`` a delivered drafting job's revise-block parts, both for a replay on the workspace alone.
"""

from __future__ import annotations

import json
import re
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

KEPT_READS = frozenset({"kept_jobs"})
#: A job id as the seat names one (a ULID): anything else in a queue folder is not a job.
JOB_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,79}$")

KEPT_SCRIPT = r"""
import json, os, sys
out = []
for tag, queue, jobs in json.loads(sys.argv[1]):
    seen = set()
    for where, base in (("queue", queue), ("job_dir", jobs)):
        try:
            entries = sorted(os.listdir(base))
        except OSError:
            continue
        for e in entries:
            if where == "queue":
                if not e.endswith(".json"):
                    continue
                job, path = e[:-5], os.path.join(base, e)
            else:
                job, path = e, os.path.join(base, e, "envelope.json")
            if job in seen or not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    env = json.load(fh)
            except (OSError, ValueError):
                continue
            if not isinstance(env, dict):
                continue
            seen.add(job)
            out.append({"tag": tag, "job": job, "from": where, "document_class": str(env.get("document_class") or ""),
                        "revise": bool(env.get("revise")), "update": bool(env.get("update"))})
print("@@SEAT@@" + json.dumps({"ok": True, "jobs": out}))
"""


#: A lane job's row in the seat's audit db (the broker's ``<lane>_jobs`` ledger, read only), by job id; else by
#: the request's reference (and class, where the table has one); else the newest of the matter's number (and
#: class). ``cols``: the columns asked for, each returned only where the table has it. ``submitted``: a drafting
#: job's submitted audit type, whose row names the job a revision revises (``revise_of``). The answer reaches the
#: replay on the workspace and nothing else: never a log line or the sweep's report.
ROW_SCRIPT = r"""
import json, sqlite3, sys
q = json.loads(sys.argv[1])
got = None
for path in q["paths"]:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        have = [r[1] for r in conn.execute("PRAGMA table_info(" + q["table"] + ")")]
        if not have:
            continue
        cols = [c for c in q["cols"] if c in have]
        sel = "SELECT " + ", ".join([q["id"]] + cols) + " FROM " + q["table"]
        by_class = " AND document_class = ?" if q.get("klass") and "document_class" in have else ""
        kargs = (q["klass"],) if by_class else ()
        order = " ORDER BY created_at DESC" if "created_at" in have else ""
        row = None
        if q.get("job"):
            row = conn.execute(sel + " WHERE " + q["id"] + " = ?", (q["job"],)).fetchone()
        else:
            if q.get("ref") and "request_ref" in have:
                row = conn.execute(sel + " WHERE request_ref = ?" + by_class + order, (q["ref"],) + kargs).fetchone()
            if row is None and q.get("number") and "matter_number" in have:
                row = conn.execute(sel + " WHERE matter_number = ?" + by_class + order,
                                   (q["number"],) + kargs).fetchone()
    except sqlite3.Error:
        continue
    if row is None:
        continue
    got = dict(zip(["job_id"] + cols, row))
    if q.get("submitted"):
        try:
            m = conn.execute("SELECT json_extract(metadata,'$.revise_of') FROM audit_log WHERE action_type IN ("
                             + ",".join("?" * len(q["submitted"])) + ") "
                             "AND json_extract(metadata,'$.job_id') = ? ORDER BY rowid DESC LIMIT 1",
                             (*q["submitted"], got["job_id"])).fetchone()
        except sqlite3.Error:
            m = None
        got["revise_of"] = str((m[0] if m else "") or "")
    break
print("@@SEAT@@" + json.dumps({"ok": True, **got} if got else {"ok": False, "error": "no_record"}))
"""

#: Every job each lane's ledger holds (``specs``: a tag, its ``<lane>_jobs`` table, its id column, its class
#: column or "", and for drafting every name of the submitted audit type that marks a revision): the job id, its state, its
#: class and whether it revises. Ids and codes only, never a request, a matter or a name. A seat whose audit db
#: holds none of the tables answers ``no_ledger``.
LEDGER_SCRIPT = r"""
import json, sqlite3, sys
paths, specs = json.loads(sys.argv[1]), json.loads(sys.argv[2])
out, read, seen = [], False, set()
for path in paths:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
    except sqlite3.Error:
        continue
    for tag, table, idc, klass, submitted in specs:
        try:
            rows = conn.execute("SELECT " + idc + ", state" + (", " + klass if klass else "") + " FROM " + table).fetchall()
        except sqlite3.Error:
            continue
        read = True
        revising = set()
        if submitted:
            try:
                revising = {r[0] for r in conn.execute(
                    "SELECT json_extract(metadata,'$.job_id') FROM audit_log WHERE action_type IN ("
                    + ",".join("?" * len(submitted)) + ") AND json_extract(metadata,'$.mode') = 'revise'", submitted)}
            except sqlite3.Error:
                pass
        for r in rows:
            if (tag, r[0]) in seen:
                continue
            seen.add((tag, r[0]))
            out.append({"tag": tag, "job": str(r[0]), "state": str(r[1] or ""),
                        "document_class": str(r[2] or "") if klass else "", "revise": r[0] in revising})
print("@@SEAT@@" + json.dumps({"ok": True, "jobs": out} if read else {"ok": False, "error": "no_ledger"}))
"""

#: The parts of a revision's ``revise`` block a delivered drafting job's row keeps: its state, class and folder,
#: its delivery report's files and their newest read-back by id (``proven``, drafting_ledger ``PROVEN_SQL``). The
#: workspace pairs them (drafting_ledger ``pair_proven``) as the broker's own route does.
REVISE_SCRIPT = r"""
import json, sqlite3, sys
q = json.loads(sys.argv[1])
got = None
for path in q["paths"]:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        row = conn.execute("SELECT state, document_class, folder_id, delivery_json FROM " + q["table"]
                           + " WHERE id = ?", (q["job"],)).fetchone()
        if row is None:
            continue
        proof = conn.execute(q["proven_sql"], (q["job"],)).fetchone()
    except sqlite3.Error:
        continue
    try:
        files = (json.loads(row[3] or "{}") or {}).get("files") or []
        proven = (json.loads(proof[0]) or {}).get("files") if proof else None
    except ValueError:
        files, proven = [], None
    got = {"state": str(row[0] or ""), "document_class": str(row[1] or ""), "folder_id": str(row[2] or ""),
           "files": files, "proven": proven}
    break
print("@@SEAT@@" + json.dumps({"ok": True, **got} if got else {"ok": False, "error": "no_record"}))
"""
#: A request's whole words from the seat's request index (``REQUESTS_DB``), by its internet message id or its
#: vendor message id (a records row names the request by either), read only,
#: as seat_chron reads a chronology's: they reach the replay's memory on the workspace and nothing else.
REQUEST_SCRIPT = r"""
import json, sqlite3, sys
path, ref = sys.argv[1], sys.argv[2]
text, subject = None, ""
try:
    c = sqlite3.connect("file:" + path + "?mode=ro", uri=True, timeout=5.0)
    have = [r[1] for r in c.execute("PRAGMA table_info(requests)")]
    cols = "request_text" + (", subject" if "subject" in have else "")
    row = c.execute("SELECT " + cols + " FROM requests WHERE ? != '' AND (internet_message_id = ? "
                    "OR vendor_message_id = ?) ORDER BY received_at DESC LIMIT 1", (ref, ref, ref)).fetchone()
    text = str(row[0] or "") if row else None
    subject = str(row[1] or "") if row and len(row) > 1 else ""
except sqlite3.Error:
    text = None
print("@@SEAT@@" + json.dumps({"ok": True, "text": text, "subject": subject} if text else {"ok": False, "error": "no_request"}))
"""
#: What a set revision's route read when it was submitted (readiness_revise_set.py), read only: the matter's drafting
#: rows and their delivery proofs written before the revision's submitted audit row, each request's conversation id
#: from the request index (``thread_ref``), and the seat's lane files. For the replay on the workspace alone.
SNAPSHOT_SCRIPT = r"""
import json, os, sqlite3, sys
q = json.loads(sys.argv[1])
got = None
for path in q["paths"]:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        rev = conn.execute("SELECT rowid, matter_id FROM " + q["table"] + " WHERE id = ?", (q["job"],)).fetchone()
        if rev is None:
            continue
        sub = conn.execute("SELECT min(rowid) FROM audit_log WHERE action_type IN (" + ",".join("?" * len(q["submitted"]))
                           + ") AND json_extract(metadata,'$.job_id') = ?", (*q["submitted"], q["job"])).fetchone()
        cut = sub[0] if sub and sub[0] is not None else 1 << 62
        rows = [dict(r) for r in conn.execute("SELECT * FROM " + q["table"] + " WHERE matter_id = ? AND rowid < ? "
                                              "ORDER BY rowid", (rev["matter_id"], rev["rowid"]))]
        # Each row as it stood at the cut: its last state audit row before it, never its state now. A delivery is
        # the one that audit row recorded (its folder, its files' names, sizes and roles); the row's report is
        # kept only where its files are those, else rebuilt from the audit row alone.
        states = {t: s for s, names in q["states"].items() for t in names}
        now_only = []
        for r in rows:
            last = conn.execute(
                "SELECT action_type, metadata FROM audit_log WHERE action_type IN (" + ",".join("?" * len(states))
                + ") AND json_extract(metadata,'$.job_id') = ? AND rowid < ? ORDER BY rowid DESC LIMIT 1",
                (*states, r["id"], cut)).fetchone()
            if last is None:
                now_only.append(r["id"])
                continue
            meta = json.loads(last["metadata"] or "{}")
            r["state"] = states[last["action_type"]]
            if r["state"] != "delivered":
                r["delivery_json"], r["folder_id"] = None, r.get("folder_id") if r["state"] == "held" else None
                continue
            r["folder_id"] = meta.get("folder_id") or r.get("folder_id")
            then = [{"name": f.get("name"), "size": f.get("size"), "role": f.get("role")} for f in meta.get("files") or []]
            try:
                kept = json.loads(r.get("delivery_json") or "{}") or {}
            except ValueError:
                kept = {}
            same = [{"name": f.get("name"), "size": f.get("size"), "role": f.get("role")} for f in kept.get("files") or []]
            if not then or same != then:
                r["delivery_json"] = json.dumps({"files": then}) if then else None
        proofs = []
        for r in rows:
            proofs += [dict(p) for p in conn.execute(
                "SELECT rowid AS _order, * FROM audit_log WHERE action_type = ? AND json_extract(metadata,'$.job_id') = ? AND rowid < ? "
                "ORDER BY rowid", (q["proven"], r["id"], cut))]
    except sqlite3.Error:
        continue
    got = {"rows": rows, "proofs": sorted(proofs, key=lambda p: p["_order"]), "state_as_of_now": now_only}
    break
if got is not None:
    refs = sorted({str(r.get("request_ref") or "") for r in got["rows"]} | {q["ref"]} - {""})
    threads = {}
    try:
        c = sqlite3.connect("file:" + q["requests"] + "?mode=ro", uri=True, timeout=5.0)
        for ref in refs:
            row = c.execute("SELECT thread_ref FROM requests WHERE internet_message_id = ? AND internet_message_id != '' "
                            "ORDER BY received_at DESC LIMIT 1", (ref,)).fetchone()
            if row and row[0]:
                threads[ref] = str(row[0])
    except sqlite3.Error:
        pass
    lane = {}
    for name in q["lane_names"]:
        try:
            with open(os.path.join(q["lane_dir"], name), encoding="utf-8") as fh:
                lane[name] = fh.read()
        except OSError:
            pass
    got |= {"threads": threads, "lane_files": lane}
print("@@SEAT@@" + json.dumps({"ok": True, **got} if got else {"ok": False, "error": "no_record"}, default=str))
"""
#: The jobs of the requests an SMD request card names (readiness_requests.py), read only: each indexed request
#: whose vendor message id hashes (sha256) to one of ``hashes``, and every ledger row whose request_ref is that
#: request's internet message id or vendor id. Ids, states and dates only.
REQUEST_JOBS_SCRIPT = r"""
import hashlib, json, sqlite3, sys
q = json.loads(sys.argv[1])
want = set(q["hashes"])
refs = {}
try:
    c = sqlite3.connect("file:" + q["requests"] + "?mode=ro", uri=True, timeout=5.0)
    for vendor, imid in c.execute("SELECT vendor_message_id, internet_message_id FROM requests"):
        h = hashlib.sha256(str(vendor or "").encode("utf-8")).hexdigest()
        if h in want:
            refs.setdefault(h, set()).update(r for r in (imid, vendor) if r)
except sqlite3.Error:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_request_index"}))
    raise SystemExit(0)
out = {h: {"jobs": []} for h in refs}
for path in q["paths"]:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
    except sqlite3.Error:
        continue
    for table, idc in q["specs"]:
        for h, mine in refs.items():
            for ref in sorted(mine):
                try:
                    rows = conn.execute("SELECT rowid, " + idc + ", state, created_at FROM " + table
                                        + " WHERE request_ref = ?", (ref,)).fetchall()
                except sqlite3.Error:
                    break
                seen = {j["job"] for j in out[h]["jobs"]}
                out[h]["jobs"] += [{"tag": table, "job": str(r[1]), "state": str(r[2] or ""),
                                    "created_at": str(r[3] or ""), "order": int(r[0])}
                                   for r in rows if str(r[1]) not in seen]
print("@@SEAT@@" + json.dumps({"ok": True, "requests": out}))
"""
RECORD_READS = frozenset(
    {
        "drafting_record",
        "ledger_row",
        "ledger_jobs",
        "revise_parts",
        "request_text",
        "request_mail",
        "revise_snapshot",
        "request_jobs",
    }
)
#: Every read whose answer carries a request's words, whole or beside other fields: the request index's copy and
#: the request email itself, every lane's queued envelope and the job dir's kept copy (``request_text``), the
#: chronology's facts beside its limits (``chron_facts``), the drafting ledger's own copy (``drafting_record``
#: ``request_words``) and a set revision's ledger rows
#: (``revise_snapshot``, whole rows). A readiness snapshot never records or serves them: each replay reads them
#: fresh and they stay in its memory (readiness_snapshot ``Door``). The rule: the readiness check keeps no request
#: words on disk at all, whatever the seat keeps (review of #4637, 2026-12-14). Every lane's envelope read is here
#: (test_readiness_snapshot_words holds it against dry_sitting ``ENVELOPE_OPS``).
REQUEST_WORD_READS = frozenset(
    {
        "request_text",
        "request_mail",
        "envelope",
        "chron_envelope",
        "chron_facts",
        "demand_envelope",
        "negotiation_envelope",
        "litigation_envelope",
        "kept_envelope",
        "drafting_record",
        "revise_snapshot",
    }
)
#: A state or a class as a ledger names one: anything else is dropped from the listing, never shown.
CODE = re.compile(r"^[a-z0-9_:.-]{0,60}$")
#: What a drafting job's record answers: the fields an envelope names, and the request's words (``request_words``,
#: the broker's own copy, drafting_new_ask ``record``), which stay in the replay's memory on the workspace.
DRAFTING_COLS = ("matter_id", "matter_number", "file_to_matter_id", "document_class", "requester", "request_ref",
                 "state", "request_words")  # fmt: skip


def _names(action: str) -> list[str]:
    """Every name the seat's Record may hold for ``action``, the older one and today's; [] for none."""
    from workspace_broker.job_lanes import both_actions

    return list(both_actions(action)) if action else []


class KeptOps:
    """Mixed into RealSeat: uses its ``_root``, ``_payload`` and ``layout``."""

    def _audit_paths(self) -> list[str]:
        layout: dict[str, str] = self.layout  # type: ignore[attr-defined]
        return [layout[k] for k in ("AUDIT_DB", "AUDIT_VOLUME_DB") if layout.get(k)]

    def _script(self, script: str, *args: str, what: str) -> dict[str, Any]:
        got = self._payload(self._root(["python3", "-I", "-c", script, *args]).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable(f"no {what} from the seat")
        return got

    def op_kept_jobs(self, specs: list[list[str]]) -> dict[str, Any]:
        got = self._script(KEPT_SCRIPT, json.dumps(specs), what="listing")
        jobs = [j for j in got.get("jobs") or [] if isinstance(j, dict) and JOB_ID.match(str(j.get("job") or ""))]
        return {"ok": bool(got.get("ok")), "jobs": jobs}

    def op_ledger_jobs(self, specs: list[list[str]]) -> dict[str, Any]:
        """Every job each lane's ledger holds: see ``LEDGER_SCRIPT``. Ids and codes only."""
        named = [[*spec[:4], _names(spec[4])] for spec in specs]
        got = self._script(LEDGER_SCRIPT, json.dumps(self._audit_paths()), json.dumps(named), what="ledger")
        if not got.get("ok"):
            return {"ok": False, "error": str(got.get("error") or "no_ledger")}
        jobs = [
            {"tag": str(j.get("tag")), "job": str(j["job"]), "state": str(j.get("state") or ""),
             "document_class": str(j.get("document_class") or ""), "revise": bool(j.get("revise"))}
            for j in got.get("jobs") or []
            if isinstance(j, dict) and JOB_ID.match(str(j.get("job") or ""))
            and CODE.match(str(j.get("state") or "")) and CODE.match(str(j.get("document_class") or ""))
        ]  # fmt: skip
        return {"ok": True, "jobs": jobs}

    def op_ledger_row(
        self, table: str, id_col: str, cols: list[str], job: str = "", request_ref: str = "",
        matter_number: str = "", document_class: str = "", submitted: str = "",
    ) -> dict[str, Any]:  # fmt: skip
        """A lane job's ledger row (read only): see ``ROW_SCRIPT``."""
        q = {"paths": self._audit_paths(), "table": table, "id": id_col, "cols": list(cols), "job": job,
             "ref": request_ref, "number": matter_number, "klass": document_class,
             "submitted": _names(submitted)}  # fmt: skip
        return self._script(ROW_SCRIPT, json.dumps(q), what="ledger row")

    def op_drafting_record(
        self, job: str = "", request_ref: str = "", matter_number: str = "", document_class: str = ""
    ) -> dict[str, Any]:
        """A drafting job's request record from the seat's audit db (read only), the job a revision revises with it."""
        from workspace_broker.drafting_ledger import DraftingLedger
        from workspace_broker.drafting_verbs import AUDIT_TYPES

        return self.op_ledger_row(
            DraftingLedger.JOBS, DraftingLedger.ID, list(DRAFTING_COLS), job=job, request_ref=request_ref,
            matter_number=matter_number, document_class=document_class, submitted=AUDIT_TYPES["submitted"],
        )  # fmt: skip

    def op_request_text(self, ref: str) -> dict[str, Any]:
        """A request's whole words from the seat's request index (read only): see ``REQUEST_SCRIPT``."""
        layout: dict[str, str] = self.layout  # type: ignore[attr-defined]
        return self._script(REQUEST_SCRIPT, layout["REQUESTS_DB"], ref, what="request")

    def op_revise_snapshot(self, job: str, ref: str = "") -> dict[str, Any]:
        """What a set revision's route read when it was submitted (read only): see ``SNAPSHOT_SCRIPT``."""
        from workspace_broker import lane_takers
        from workspace_broker.delivery_proof import PROVEN_TYPE
        from workspace_broker.drafting_ledger import DraftingLedger
        from workspace_broker.drafting_verbs import AUDIT_TYPES

        layout: dict[str, str] = self.layout  # type: ignore[attr-defined]
        q = {"paths": self._audit_paths(), "table": DraftingLedger.JOBS, "job": job, "ref": ref,
             "submitted": _names(AUDIT_TYPES["submitted"]), "proven": PROVEN_TYPE, "requests": layout["REQUESTS_DB"],
             "states": {state: _names(name) for state, name in AUDIT_TYPES.items()},
             "lane_dir": layout["JOBS_RUN"], "lane_names": [lane_takers.AUTHORED_NAME, lane_takers.RUNTIME_NAME]}  # fmt: skip
        return self._script(SNAPSHOT_SCRIPT, json.dumps(q), what="revise snapshot")

    def op_request_jobs(self, hashes: list[str], specs: list[list[str]]) -> dict[str, Any]:
        """The jobs of the requests the given card hashes name (read only): see ``REQUEST_JOBS_SCRIPT``."""
        layout: dict[str, str] = self.layout  # type: ignore[attr-defined]
        q = {"paths": self._audit_paths(), "requests": layout["REQUESTS_DB"], "hashes": list(hashes),
             "specs": [[str(t), str(i)] for t, i in specs]}  # fmt: skip
        got = self._script(REQUEST_JOBS_SCRIPT, json.dumps(q), what="request jobs")
        if not got.get("ok"):
            return got
        clean: dict[str, Any] = {}
        for h, mine in (got.get("requests") or {}).items():
            rows = [r for r in mine.get("jobs") or [] if JOB_ID.match(str(r.get("job") or ""))
                    and CODE.match(str(r.get("state") or ""))]  # fmt: skip
            clean[str(h)] = {"jobs": rows}
        return {"ok": True, "requests": clean}

    def op_revise_parts(self, job: str) -> dict[str, Any]:
        """A delivered drafting job's revise-block parts (read only): see ``REVISE_SCRIPT``."""
        from workspace_broker.drafting_ledger import PROVEN_SQL, DraftingLedger

        q = {"paths": self._audit_paths(), "table": DraftingLedger.JOBS, "job": job, "proven_sql": PROVEN_SQL}
        return self._script(REVISE_SCRIPT, json.dumps(q), what="revise parts")


__all__ = ["JOB_ID", "KEPT_READS", "KEPT_SCRIPT", "LEDGER_SCRIPT", "RECORD_READS", "REQUEST_JOBS_SCRIPT", "REQUEST_WORD_READS","REQUEST_SCRIPT",
           "REVISE_SCRIPT", "ROW_SCRIPT", "SNAPSHOT_SCRIPT", "KeptOps"]  # fmt: skip
