"""The seat side of a planned drafting job (packs/law_ca/documents/planned.py): the reads the request planner
takes, served on the firm's workspace through the seat's own calls, and what its ending and its reply carry.

Three read-only seat ops, mixed into RealSeat (seat_calls.py) and asked again on a dropped connection like
every read:

- ``order_listing`` ``{matter_id, dest}``: the matter's files as its listing shows them (id, name with its
  extension, the folder's path), through the jobs runner's own ssh seat (jobs/seat.py ``list_files`` and
  ``folder_tree``), written to ``dest``. Its own name, not ``matter_listing``: that name is TakeOps' read
  (seat_take.py, ``{matter_id}`` only), and two mixins of RealSeat defining one op name means one silently
  shadows the other (tests/test_seat_op_names.py).
- ``matter_parties`` ``{matter_id, dest}``: the matter's party records, the client's and the other side's
  (``{"parties": [{"name", "side": "client"|"other", "roles": [...]}]}``), read on the seat by the
  connector's own readers, written to ``dest``.
- ``page_readings`` ``{sha256, pages}``: what the seat's page store already holds for those pages of those
  bytes (jobs/matter/store ``any_reading``), read as root from the store's directory in the seat's layout.
  The store is on the seat's volume and nowhere else: a workspace has no page store setting (jobs/matter/store ``ENV``) and no copy
  of it, so a scanned pleading's transcription is read from the seat (``SeatPageStore``), never paid for
  here. A page the store does not hold, or a read the seat does not answer, is the blank layer it was.

The doorway (seat_doorway.py) serves ``listing`` (only the files the job laid out, so every id it names can
be read), ``matter_parties``, and ``file_text`` asked by a listing id. A held order ends the job
``needs_smd:<code>`` (``ending``), never a question to the firm; a delivered one carries the order's fixed
reply lines in its delivery record (``coverage``), which the seat checks and says in the one reply.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from records_contract import file_marks

from workrunner_adapters.seat_errors import SeatUnreachable, shown_name

#: The ops below that only read the seat.
ORDER_READS = frozenset({"order_listing", "matter_parties", "page_readings"})
#: The document classes whose kind plans its request first (their kind.toml declares the order steps).
PLANNED_CLASSES = ("discovery_set",)
LISTING, PARTIES = "listing.json", "parties.json"
_SHA = re.compile(r"[0-9a-f]{64}")
#: The most pages one read asks the seat for.
MAX_PAGES = 400

PARTIES_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
from smokeball_connector.form_letter_facts import contact_name
from smokeball_connector.parties import _contact_roles
c = build_client_from_env()
m = c.get("/matters/" + sys.argv[1]) or {}
out = []
for side, key in (("client", "clientIds"), ("other", "otherSideIds")):
    for cid in m.get(key) or []:
        contact = c.get("/contacts/" + str(cid)) if cid else None
        name = contact_name(contact) if isinstance(contact, dict) else None
        if name:
            out.append({"name": name, "side": side, "roles": _contact_roles(contact)})
print("@@SEAT@@" + json.dumps({"ok": bool(m), "parties": out}))
"""

#: A seat on an image whose store has no ``any_reading`` (before #4551) answers no_reader, never a silence that
#: would be read as a dropped connection and asked again.
PAGES_SCRIPT = """
import json, sys
from jobs.matter.store import PageStore
root, sha = sys.argv[1], sys.argv[2]
pages = [int(p) for p in sys.argv[3].split(",") if p]
held = PageStore(root, lane="drafting", read_only=True, log=lambda _m: None)
if not hasattr(held, "any_reading"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_reader"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "pages": {str(n): held.any_reading(sha, n) for n in pages}}))
"""


class OrderOps:
    """The planner's seat reads; mixed into RealSeat, which supplies ``_root``, ``_payload``, ``_connector``,
    ``_ssh_seat`` and ``layout``."""

    layout: dict[str, str]

    def op_order_listing(self, matter_id: str, dest: str) -> dict[str, Any]:
        seat = self._ssh_seat()  # type: ignore[attr-defined]
        folders = {str(f.get("id")): str(f.get("path") or "").strip("/") for f in seat.folder_tree(matter_id)}
        rows = [
            {"id": str(f["id"]), "name": shown_name(f), "folder": folders.get(str(f.get("folderId")), "")}
            for f in seat.list_files(matter_id)
            if not f.get("deleted")
        ]
        Path(dest).write_text(json.dumps(rows), encoding="utf-8")
        return {"ok": True, "files": len(rows)}

    def op_matter_parties(self, matter_id: str, dest: str) -> dict[str, Any]:
        got = self._connector(PARTIES_SCRIPT, matter_id)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no party records from the seat")
        if not got.get("ok"):
            return {"ok": False, "error": "parties_not_read"}
        Path(dest).write_text(json.dumps({"parties": got.get("parties") or []}), encoding="utf-8")
        return {"ok": True, "parties": len(got.get("parties") or [])}

    def op_page_readings(self, sha256: str, pages: list[int]) -> dict[str, Any]:
        if not _SHA.fullmatch(str(sha256)) or not pages or len(pages) > MAX_PAGES:
            return {"ok": False, "error": "bad_query"}
        wanted = ",".join(str(int(p)) for p in pages)
        argv = [self.layout["JOBS_PYTHON"], "-I", "-c", PAGES_SCRIPT, self.layout["JOBS_TEXTCACHE"], sha256, wanted]
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no page readings from the seat")
        return got


class SeatPageStore:
    """The seat's page store as doc_pages ``transcribed`` reads it, from the firm's workspace: read only, one
    seat call per file. A refused or failed read holds nothing, so the page stays its blank layer."""

    on = True

    def __init__(self, seat: Any) -> None:
        self.seat = seat

    def readings(self, sha: str, pages: list[int]) -> dict[int, str]:
        got = self.seat("page_readings", {"sha256": sha, "pages": [int(p) for p in pages]})
        if not got.get("ok") or not isinstance(got.get("pages"), dict):
            return {}
        return {int(n): str(t) for n, t in got["pages"].items() if isinstance(t, str) and t.strip()}

    def any_reading(self, sha: str, page: int) -> str | None:
        return self.readings(sha, [page]).get(int(page))


def lay_out(seat: Any, job: dict[str, Any], inputs: Path) -> bool:
    """The planner's two reads beside a planned class's fresh draft's inputs; True when both were read (or the
    job plans nothing: a revision, or a class that does not plan)."""
    if job.get("revise") or job.get("document_class") not in PLANNED_CLASSES:
        return True
    listed = seat("order_listing", {"matter_id": job["matter_id"], "dest": str(inputs / LISTING)})
    parties = seat("matter_parties", {"matter_id": job["matter_id"], "dest": str(inputs / PARTIES)})
    return bool(listed.get("ok") and parties.get("ok"))


def submitted(job: dict[str, Any]) -> dict[str, Any]:
    """The inputs a planned class's job takes beside the matter and the request: the request's reference."""
    if job.get("document_class") not in PLANNED_CLASSES or not job.get("message_ref"):
        return {}
    return {"request_ref": str(job["message_ref"])}


def _laid(folders: dict[str, Path]) -> dict[str, str]:
    """Each file id the job laid out -> the name it was laid out under (file_marks ``write_layout``)."""
    try:
        rows = json.loads(file_marks.layout_record(folders["matter_files"]).read_text(encoding="utf-8"))["laid"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {str(r["id"]): str(r["name"]) for r in rows if isinstance(r, dict) and "id" in r and "name" in r}


def serve(target: str, query: dict[str, Any], folders: dict[str, Path], dest: Path) -> dict[str, Any] | None:
    """The planner's reads from the job's own inputs; None for a read that is not one of them. ``file_text``
    asked by a listing id is answered as the file the id was laid out under (``translated``)."""
    inputs = folders["matter_files"].parent
    if target == "listing":
        laid = _laid(folders)
        rows = json.loads((inputs / LISTING).read_text(encoding="utf-8"))
        served = dest / LISTING
        dest.mkdir(parents=True, exist_ok=True)
        served.write_text(json.dumps([r for r in rows if str(r.get("id")) in laid]), encoding="utf-8")
        return {"path": str(served)}
    if target == "matter_parties":
        return json.loads((inputs / PARTIES).read_text(encoding="utf-8"))
    return None


def translated(query: dict[str, Any], folders: dict[str, Path]) -> dict[str, Any]:
    """A ``file_text`` query by listing id, as the laid-out name doc_pages finds; any other query as it is."""
    laid = _laid(folders).get(str(query.get("file") or ""))
    return {**query, "file": laid} if laid else query


def ending(stop_code: str) -> str | None:
    """``needs_smd:<code>`` for a planner's hold (packs/law_ca/documents/planned.py ``NEEDS_SMD``): the firm is
    told nothing. ``could_not:<code>`` for a stop that is SMD's hand work (documents/forms_step.py
    ``HAND_WORK``: the form alone, no served copy stocked): the firm is asked and told nothing, and the
    workspace leaves the job as a hand-work task (bin/ops-workrunner-run). None for any other stop."""
    from packs.law_ca.documents import forms_step, planned

    if stop_code in forms_step.HAND_WORK:
        return f"could_not:{stop_code}"
    return f"needs_smd:{stop_code}" if stop_code in planned.NEEDS_SMD else None


#: Beside a job's runner state, for a job ended as hand work: its matter and its order as codes, which
#: bin/ops-workrunner-run names in the hand-work task it leaves (the task file itself holds ids only).
HAND_WORK_ORDER = "hand-work.order.json"


def hand_work(conn: Any, job_id: int, home: Path, matter: str) -> None:
    """The job's matter (``matter``, the task's Matter line) and its order as codes: each party's id, name as
    printed on the complaint and kind, and each line's party, kind of set and source. Never the request's
    words. An order that cannot be read leaves the matter alone."""
    from packs.law_ca.documents import planned
    from workrunner_adapters.seat_home import write_whole

    write_whole(home / "matter", matter)
    row = conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY generation DESC LIMIT 1",
        (job_id, planned.ORDER),
    ).fetchone()
    try:
        made = json.loads(row[0]) if row is not None else {}
    except (TypeError, ValueError):
        made = {}
    parties = [{k: p.get(k) for k in ("id", "name_as_printed", "kind")} for p in made.get("parties") or []]
    lines = [{k: ln.get(k) for k in ("n", "to_party", "set_type", "source")} for ln in made.get("lines") or []]
    write_whole(home / HAND_WORK_ORDER, json.dumps({"matter": matter, "parties": parties, "lines": lines}))


def coverage(conn: Any, job_id: int) -> list[str]:
    """The order's fixed reply lines for a finished job (``planned.reply_lines``); [] when it planned nothing."""
    from packs.law_ca.documents import planned

    row = conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY generation DESC LIMIT 1",
        (job_id, planned.ORDER),
    ).fetchone()
    try:
        return planned.reply_lines(json.loads(row[0])) if row is not None else []
    except (TypeError, ValueError, KeyError):
        return []


__all__ = [
    "LISTING",
    "HAND_WORK_ORDER",
    "ORDER_READS",
    "PARTIES",
    "PLANNED_CLASSES",
    "OrderOps",
    "SeatPageStore",
    "coverage",
    "ending",
    "hand_work",
    "lay_out",
    "serve",
    "submitted",
    "translated",
]
