"""Every call the work runner's seat driver makes to a client's seat, through one function.

    call = RealSeat(seat_app, repo)
    call("envelope", {"job": ...})    and the six other ops below.

Each op is a command SMD's hand work already runs, or the jobs runner's own
code, so no seat release is needed:

- ``envelope``: the queued job file, root on the seat (``cat`` of
  ``<run>/drafting-queue/<job>.json``; written by the broker,
  workspace_broker/drafting_ledger.py ``job_file``).
- ``library``: the firm's accepted library (``accepted.json`` and its kept
  ``files/<sha256>.docx`` under /var/lib/smd-config/specs/library, connector
  SDK library/ledger.py): the accepted base of the job's document class and its
  accepted examples, root on the seat.
- ``rules``: the firm's recorded wording and layout rules
  (``classes/work_product/wording.json`` and ``layout.json``), root, written
  as one plain numbered rules.txt of the rules that reach this kind
  (firm_rules.py).
- ``pull_matter``: the matter's files, listed and minted on the seat and
  fetched here over https: the jobs runner's own ssh seat (jobs/seat.py
  ``SshSeat``, through operator/bin/seat-probe.sh) and downloader
  (jobs/matter/pull.py ``fetch_all``).
- ``file``: the document onto the matter, the way SMD files by hand: the bytes
  are put on the seat for the hermes user, the Smokeball connector's own
  client (``create_folder``, ``add_file``) runs through seat-probe.sh, which
  names the writer (``SMD_DIRECT_WRITE_ACTOR``), and the file is read back by
  the jobs runner's own proof (jobs/filing.py ``prove_one``: in its folder at
  its size, downloaded, sha256 compared).
- ``pull_files``: the delivered documents a revision changes, by file id, as
  the firm has them now: the same listing and downloader as ``pull_matter``,
  each laid out under the name it was filed with.
- ``file_version``: a revision's document as a NEW VERSION of the delivered
  file, in place, by id, the way the old lane revises
  (jobs/drafting/revise/versions.py): the file's version and its current bytes
  are read first, and nothing is sent unless the bytes are still the ones the
  revision read (``base_sha256``); the connector's own compare-and-stop
  (``add_file_version`` handed the version read) refuses a change made between;
  then the file is downloaded by id and its sha256 compared. A file already
  holding our bytes is the same filing, done: a resume never versions twice.
- ``stop``: ``python -m jobs.stop drafting <job>``, root (jobs/stop.py): a
  queued job's envelope moves into its job dir and it ends stopped by SMD.
- ``deliver``: ``python -m jobs.drafting.deliver_by_smd <job> <record> --by
  workrunner --notify``, dry run, then ``--confirm <digest>``, root
  (docs/runbooks/operator/drafting-deliver-by-smd.md): the Operator's own
  mailbox sends the one bound reply.
- ``ask``: the kind's declared question, in the requester's own thread, as an
  SMD note (``python -m jobs.note_by_smd <graph id> --text-file F --approved-by
  WHO``, dry run, then ``--confirm <digest> --wait-min 0``, root;
  runners/jobs/jobs/note_by_smd.py, docs/runbooks/operator/smd-note.md). The
  request's Graph id is read from the seat's request index by the job's
  ``message_ref`` (its internetMessageId), read only.

Every op answers ``{"ok": bool, ...}`` with an ``error`` code when not ok, and
is logged as its op and that code only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters import firm_rules
from workrunner_adapters.names import fit_name

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
TIMEOUT_S = 900
SPECS = "/var/lib/smd-config/specs"
CONNECTOR_PYTHON = "/opt/connectors/smokeball/.venv/bin/python3"
SENTINEL = "@@SEAT@@"
BY = "workrunner"


def layout(repo: Path) -> dict[str, str]:
    """The seat's folder layout from this checkout's generated file (operator/contracts/seat-layout.yaml)."""
    out = {}
    for line in (repo / "operator" / "templates" / "_seat-layout.generated.sh").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.startswith("SMD_LAYOUT_"):
            out[key[len("SMD_LAYOUT_") :]] = value.strip("'")
    return out


LIBRARY_SCRIPT = """
import base64, json, sys
root = sys.argv[1] + "/library"
kind = sys.argv[2]
try:
    doc = json.load(open(root + "/accepted.json"))
except (OSError, ValueError):
    print("@@SEAT@@" + json.dumps({"ok": True, "base": [], "examples": []}))
    raise SystemExit
def blob(e):
    data = base64.b64encode(open(root + "/files/" + e["sha256"] + ".docx", "rb").read()).decode()
    return {"data": data, "attorney": e.get("attorney"), "set_type": e.get("set_type")}
mine = [e for e in doc.get("entries") or [] if isinstance(e, dict) and e.get("kind") == kind]
base = [e for e in mine if e.get("contract") != "example"]
examples = [e for e in mine if e.get("contract") == "example"]
print("@@SEAT@@" + json.dumps({"ok": True, "base": [blob(e) for e in base], "examples": [blob(e) for e in examples]}))
"""


def library_name(key: str, n: int, entry: dict[str, Any]) -> str:
    """A library file's name in a job's inputs: whose it is and, for an example, the kind of set.

    The firm keeps a base and examples for the firm and for each attorney whose papers differ (two formats
    were found on the first firm, 2026-12-06), and an example for each kind of set; the name is how the
    drafter tells them apart. Only letters, digits, spaces and dashes of the ledger's own words are kept.
    """

    def word(value: object, default: str) -> str:
        kept = "".join(c if c.isalnum() or c in " -" else " " for c in str(value or "")).split()
        return " ".join(kept) or default

    whose = word(entry.get("attorney"), "firm")
    if key == "base":
        return f"base - {whose} - {n}.docx"
    return f"example - {word(entry.get('set_type'), 'any set')} - {whose} - {n}.docx"


FILE_SCRIPT = """
import json, os, sys
from smokeball_connector.client import build_client_from_env
mid, folder_id, folder_name, path, name = sys.argv[1:6]
c = build_client_from_env()
if not folder_id:
    made = c.create_folder(mid, folder_name) or {}
    folder_id = str(made.get("id") or made.get("folderId") or "")
data = open(path, "rb").read()
os.remove(path)
if not folder_id:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_folder"}))
    raise SystemExit
c.add_file(mid, name, data, folder_id=folder_id)
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id}))
"""


#: One file's version id, folder, full name and whether it is deleted, read by id on the seat.
META_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, fid = sys.argv[1:3]
m = build_client_from_env().request("GET", "/matters/" + mid + "/documents/files/" + fid) or {}
print("@@SEAT@@" + json.dumps({"ok": True, "version": str(m.get("versionId") or ""),
    "folder_id": str((m.get("folder") or {}).get("id") or ""),
    "name": str(m.get("name") or "") + str(m.get("fileExtension") or ""), "deleted": m.get("isDeleted") is not False}))
"""

#: A new version of one file, in place, handed the version, folder and name just read (compare and stop).
VERSION_SCRIPT = """
import json, os, sys
from smokeball_connector.client import build_client_from_env
mid, fid, version, folder, name, path = sys.argv[1:7]
data = open(path, "rb").read()
os.remove(path)
build_client_from_env().add_file_version(
    mid, fid, data, expected_version=version, expected_folder=folder, expected_name=name)
print("@@SEAT@@" + json.dumps({"ok": True}))
"""


#: The request email's Graph id by its internetMessageId, read only. The index keeps the Graph id as
#: ``vendor_message_id``, the column note_by_smd's own ``--recent`` lists as the Graph id.
GRAPH_ID_SCRIPT = """
import json, sqlite3, sys
db, ref = sys.argv[1:3]
try:
    c = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=5.0)
    row = c.execute(
        "SELECT vendor_message_id FROM requests WHERE internet_message_id = ? AND internet_message_id != '' "
        "ORDER BY received_at DESC LIMIT 1", (ref,)).fetchone()
except sqlite3.Error:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "index_unreadable"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "graph_id": str(row[0] or "") if row else ""}))
"""


class RealSeat:
    """The seat, from a client workspace, as the ops user (its seat token in FLY_API_TOKEN)."""

    def __init__(self, seat_app: str, repo: Path, log: Callable[[str], None] = print) -> None:
        if not seat_app.startswith("hermes-"):
            raise ValueError("the seat app is hermes-<slug>")
        self.app, self.slug, self.repo, self.log = seat_app, seat_app[len("hermes-") :], repo, log
        self.layout = layout(repo)
        self.probe = repo / "operator" / "bin" / "seat-probe.sh"

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"op_{op}", None)
        if handler is None:
            return {"ok": False, "error": "no_such_op"}
        try:
            out = handler(**args)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            out = {"ok": False, "error": type(exc).__name__}
        self.log(f"seat {op}: {'ok' if out.get('ok') else out.get('error')}")
        return out

    # -- transport ------------------------------------------------------------------------------------

    def _root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        """One command as root on the seat, from an empty environment, as the hand-work runbooks run it."""
        command = "env -i PATH=/usr/bin:/bin " + shlex.join(argv)
        return subprocess.run(  # noqa: S603 - argv is fly and a fixed, quoted command line; no shell here
            ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", command],
            input=stdin,
            capture_output=True,
            timeout=TIMEOUT_S,
            check=False,
        )

    @staticmethod
    def _payload(stdout: bytes) -> dict[str, Any]:
        text = stdout.decode("utf-8", "replace")
        if SENTINEL not in text:
            return {"ok": False, "error": "no_payload"}
        value = json.loads(text.split(SENTINEL, 1)[1].strip().splitlines()[0])
        return value if isinstance(value, dict) else {"ok": False, "error": "no_payload"}

    # -- the ops --------------------------------------------------------------------------------------

    def op_envelope(self, job: str) -> dict[str, Any]:
        done = self._root(["cat", f"{self.layout['DRAFTING_QUEUE']}/{job}.json"])
        if done.returncode != 0:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "job": json.loads(done.stdout)}

    def op_library(self, kind: str, base_dir: str, examples_dir: str) -> dict[str, Any]:
        done = self._root(["python3", "-I", "-c", LIBRARY_SCRIPT, SPECS, kind])
        got = self._payload(done.stdout)
        for folder, key in ((base_dir, "base"), (examples_dir, "examples")):
            for i, entry in enumerate(got.get(key) or []):
                (Path(folder) / library_name(key, i + 1, entry)).write_bytes(base64.b64decode(entry["data"]))
        return {
            "ok": bool(got.get("ok")),
            "base": len(got.get("base") or []),
            "examples": len(got.get("examples") or []),
        }

    def op_rules(self, kind: str, dest: str) -> dict[str, Any]:
        """The firm's wording and layout rules for this kind, as one numbered rules.txt (firm_rules.py)."""
        stores = {}
        for name in ("wording", "layout"):
            done = self._root(["cat", f"{SPECS}/classes/work_product/{name}.json"])
            stores[name] = done.stdout if done.returncode == 0 else b""
        text, count = firm_rules.compose(kind, stores["wording"], stores["layout"])
        Path(dest).write_text(text, encoding="utf-8")
        return {"ok": True, "rules": count}

    def _ssh_seat(self) -> Any:
        from jobs.seat import SshSeat  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        return SshSeat(self.slug, probe=str(self.probe))

    def _pull(self, matter_id: str, dest: str, ids: frozenset[str] | None) -> list[dict[str, Any]]:
        """The matter's files (or only ``ids``) fetched over https; each row carries its local ``path``."""
        from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        seat = self._ssh_seat()
        listed = [f for f in seat.list_files(matter_id) if not f.get("deleted")]
        targets = [pull.target(f) for f in listed if ids is None or str(f["id"]) in ids]
        work = Path(dest).parent / (".pull" if ids is None else ".pull-delivered")
        return pull.fetch_all(seat, matter_id, targets, work, lambda _line: None)

    def op_pull_matter(self, matter_id: str, dest: str) -> dict[str, Any]:
        rows = self._pull(matter_id, dest, None)
        laid = 0
        for row in rows:
            if row.get("ok") and row.get("path"):
                name = Path(str(row.get("name") or row["id"])).name
                ext = str(row.get("ext") or "").lstrip(".")
                if ext and not name.lower().endswith("." + ext.lower()):
                    name = f"{name}.{ext}"
                shutil.copyfile(row["path"], fit_name(Path(dest), f"{row['id']} {name}"))
                laid += 1
        return {"ok": True, "files": laid, "failed": len(rows) - laid}

    def op_pull_files(self, matter_id: str, files: dict[str, str], dest: str) -> dict[str, Any]:
        """``files``: file id -> the name to lay it out under. Answers each file's sha256 as fetched now."""
        if len({Path(n).name.casefold() for n in files.values()}) != len(files):
            return {"ok": False, "error": "ambiguous_delivery"}  # two ids, one path: never one over the other
        fetched = self._pull(matter_id, dest, frozenset(files))
        rows = {str(r["id"]): r for r in fetched if r.get("ok") and r.get("path")}
        got = {}
        for file_id, name in files.items():
            row = rows.get(file_id)
            if row is None:
                return {"ok": False, "error": "delivered_file_missing"}
            data = Path(row["path"]).read_bytes()
            (Path(dest) / Path(name).name).write_bytes(data)
            got[file_id] = hashlib.sha256(data).hexdigest()
        return {"ok": True, "sha256": got}

    def op_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        data = Path(path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        spool = f"/tmp/smd-workrunner-{sha[:16]}"
        put = self._root(["sh", "-c", f"umask 077; cat > {spool}; chown hermes {spool}"], stdin=data)
        if put.returncode != 0:
            return {"ok": False, "error": "spool_failed"}
        env = {**os.environ, "SMD_ACTOR": BY}
        code = f"import sys;sys.argv=['seat',{','.join(json.dumps(a) for a in (matter_id, folder_id, folder_name, spool, name))}];exec({FILE_SCRIPT!r})"
        done = subprocess.run(  # noqa: S603 - argv is the checkout's seat-probe.sh, the slug and a fixed script; no shell
            [str(self.probe), self.slug, CONNECTOR_PYTHON, "-c", code],
            capture_output=True,
            timeout=TIMEOUT_S,
            env=env,
            check=False,
        )
        got = self._payload(done.stdout)
        if not got.get("ok"):
            return got
        return self._read_back(matter_id, str(got["folder_id"]), name, sha, len(data))

    def _read_back(self, matter_id: str, folder_id: str, name: str, sha: str, size: int) -> dict[str, Any]:
        from jobs import filing  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout
        from jobs.proof import readback  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        scratch = self.repo.parent / ".workrunner-readback"
        scratch.mkdir(exist_ok=True)
        try:
            row = filing.prove_one(
                self._ssh_seat(), matter_id, folder_id, name, sha, size, scratch,
                tries=readback.READBACK_TRIES, pause=readback.READBACK_PAUSE_SECONDS,
            )  # fmt: skip
        except readback.ReadbackMismatch:
            return {"ok": True, "folder_id": folder_id, "name": name, "bytes": size, "sha256": "mismatch"}
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if row is None:
            return {"ok": False, "error": "not_read_back", "folder_id": folder_id}
        return {
            "ok": True,
            "folder_id": folder_id,
            "file_id": str(row["id"]),
            "name": name,
            "bytes": size,
            "sha256": sha,
        }

    def _connector(self, script: str, *args: str) -> dict[str, Any]:
        """One connector script on the seat as the hermes user, through seat-probe.sh (it names the writer)."""
        code = f"import sys;sys.argv=['seat',{','.join(json.dumps(a) for a in args)}];exec({script!r})"
        done = subprocess.run(  # noqa: S603 - argv is the checkout's seat-probe.sh, the slug and a fixed script; no shell
            [str(self.probe), self.slug, CONNECTOR_PYTHON, "-c", code],
            capture_output=True,
            timeout=TIMEOUT_S,
            env={**os.environ, "SMD_ACTOR": BY},
            check=False,
        )
        return self._payload(done.stdout)

    def _remote_sha(self, matter_id: str, file_id: str) -> str | None:
        from jobs.proof.readback import remote_sha  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        scratch = self.repo.parent / ".workrunner-readback"
        try:
            return remote_sha(self._ssh_seat(), matter_id, file_id, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def op_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        """A new version of a delivered file, in place: ``ok`` with the read-back, else a code."""
        data = Path(path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        meta = self._connector(META_SCRIPT, matter_id, file_id)
        if not meta.get("ok") or not meta.get("version"):
            return {"ok": False, "error": "spool_failed"}  # nothing read, nothing sent: safe to try again
        if meta.get("deleted") or Path(str(meta["name"])).suffix.lower() != Path(path).suffix.lower():
            return {"ok": False, "error": "delivered_file_gone"}
        current = self._remote_sha(matter_id, file_id)
        done = {"ok": True, "folder_id": meta["folder_id"], "file_id": file_id, "name": meta["name"]}
        done["bytes"] = len(data)
        if current == sha:
            return {**done, "sha256": sha}  # already this revision: the same filing, never a second version
        if current != base_sha256:
            return {"ok": False, "error": "delivered_file_changed"}  # the firm changed it after the revision read it
        spool = f"/tmp/smd-workrunner-{sha[:16]}"
        put = self._root(["sh", "-c", f"umask 077; cat > {spool}; chown hermes {spool}"], stdin=data)
        if put.returncode != 0:
            return {"ok": False, "error": "spool_failed"}
        args = (matter_id, file_id, meta["version"], meta["folder_id"], meta["name"], spool)
        if not self._connector(VERSION_SCRIPT, *args).get("ok"):
            return {"ok": False, "error": "version_refused"}
        return {**done, "sha256": sha if self._version_landed(matter_id, file_id, sha) else "mismatch"}

    def _version_landed(self, matter_id: str, file_id: str, sha: str) -> bool:
        """Whether the file by id reads back at our bytes, with the same tries and pause a new file's
        read-back takes (``op_file``, jobs/proof/readback.py): the practice system materializes a new
        version some time after the upload, and one read at once found the old bytes (2026-12-06, the
        version there minutes later). Never a second upload: a read-back that never matches opens help."""
        from jobs.proof import readback  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        for attempt in range(readback.READBACK_TRIES):
            if attempt:
                time.sleep(readback.READBACK_PAUSE_SECONDS)
            if self._remote_sha(matter_id, file_id) == sha:
                return True
        return False

    def op_stop(self, job: str) -> dict[str, Any]:
        argv = [
            self.layout["JOBS_PYTHON"],
            "-m",
            "jobs.stop",
            "drafting",
            job,
            "--by",
            BY,
            "--why",
            "answered by the work runner",
        ]
        done = self._root(argv)
        return {"ok": done.returncode == 0, "error": None if done.returncode == 0 else f"stop_exit_{done.returncode}"}

    def op_deliver(self, job: str, record: dict[str, Any], confirm: str | None) -> dict[str, Any]:
        path = f"/tmp/workrunner-record-{job}.json"
        put = self._root(["sh", "-c", f"umask 077; cat > {path}"], stdin=json.dumps(record).encode())
        if put.returncode != 0:
            return {"ok": False, "error": "record_not_placed"}
        argv = [self.layout["JOBS_PYTHON"], "-m", "jobs.drafting.deliver_by_smd", job, path, "--by", BY, "--notify"]
        done = self._root(argv + (["--confirm", confirm] if confirm else ["--dry-run"]))
        if done.returncode != 0:
            already = b"already delivered" in done.stderr
            return {"ok": already, "error": "already_delivered" if already else f"deliver_exit_{done.returncode}"}
        try:
            plan = json.loads(
                done.stdout.decode("utf-8", "replace").split("\nEMAIL:")[0].split("\nNothing was written")[0]
            )
        except ValueError:
            plan = {}
        return {"ok": True, "digest": plan.get("digest")}

    def _graph_id(self, request_ref: str) -> dict[str, Any]:
        index = self.layout["REQUESTS_DB"]  # the seat's request index (seat_layout.REQUESTS_DB)
        got = self._payload(self._root(["python3", "-I", "-c", GRAPH_ID_SCRIPT, index, request_ref]).stdout)
        if got.get("ok") and not got.get("graph_id"):
            return {"ok": False, "error": "no_request_email"}
        return got

    def op_ask(self, job: str, request_ref: str, text: str, approved_by: str, confirm: str | None) -> dict[str, Any]:
        """The fixed question as an SMD note in the request's thread: the dry run's digest, or the record.

        The confirm run waits no minutes (``--wait-min 0``): the note is recorded and its wake queued
        before the command polls, the daemon's note lane sends it, and the reply watch pages SMD if it
        never goes (note_by_smd.py ``run``). So "recorded note job" is the ending this op waits for.
        note_by_smd reads no daemon environment, so the broker socket, the run dir and the slug are
        named here, under the jobs runner's own names for them, from the seat's layout.
        """
        found = self._graph_id(request_ref)
        if not found.get("ok"):
            return found
        from jobs import daemon, seat_config  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        path = f"/tmp/workrunner-ask-{job}.txt"
        put = self._root(["sh", "-c", f"umask 077; cat > {path}"], stdin=text.encode())
        if put.returncode != 0:
            return {"ok": False, "error": "text_not_placed"}
        argv = [
            "env", f"{daemon.SOCKET_ENV}={self.layout['BROKER_SOCKET']}",
            f"{daemon.RUN_DIR_ENV}={self.layout['JOBS_RUN']}", f"{seat_config.SLUG_VAR}={self.slug}",
            self.layout["JOBS_PYTHON"], "-m", "jobs.note_by_smd", str(found["graph_id"]), "--text-file", path,
            "--approved-by", approved_by, "--recorded-by", BY,
        ]  # fmt: skip
        if confirm is None:
            done = self._root(argv + ["--dry-run"])
            lines = done.stdout.decode("utf-8", "replace").splitlines()
            digest = next((ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("digest:")), "")
            if done.returncode != 0 or not digest:
                return {"ok": False, "error": f"note_refused_{done.returncode}"}
            return {"ok": True, "digest": digest}
        done = self._root(argv + ["--confirm", confirm, "--wait-min", "0"])
        if b"recorded note job " in done.stdout:
            return {"ok": True, "asked": "recorded"}
        if b"were already recorded on that email" in done.stderr:
            return {"ok": True, "asked": "already"}  # once per email and words: the note ledger's own rule
        return {"ok": False, "error": f"note_refused_{done.returncode}"}
