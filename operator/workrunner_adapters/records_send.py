"""A records job's one send: the kind's staged effect mapped to the seat send's record, and sent once.

The kind (packs/law_ca/records) ends with one effect, ``send_records``, whose payload holds values only:
each item asked for, its outcome, the files it attaches and the files it names instead, the candidates
of an ambiguous item (no sentence). The workspace never sends: the doorway stages that payload
(``stage``) and, once the runner job has finished, this module maps it to the record the seat's send
takes (``jobs.records.send_by_workspace``, runners/jobs/jobs/records/send_check.py ``parse_record``) and
sends it, dry run then ``--confirm <digest>``. The seat re-lists the matter, fetches each file by id,
checks it against the sha256 and size the workspace read, cuts, words the reply and writes the one
review row; the recipient and the thread are the envelope's, never a value from here.

THE MAPPING. An item the kind found (or one asked for someone else: ``other_recipient``, sent to the
requester only) names every file it chose that is not an internal paper, attached or not (too large,
too many, past the request's limits, not a PDF): the seat decides again what is attached and names the
rest. A combined file the kind left unsearched (``cannot_cut``, ``too_long_to_search``) rides in its
item's files as ``{file_id, unsearched}`` and is never fetched. An ambiguous item names its candidates' ids; not found, another matter and internal (every file it
chose an internal paper: the seat says so in its own words) name nothing (another matter keeps the words
the request used for it). Each file carries the sha256 and size of the source file as the workspace read
it (``inputs/read.json``): every file the seat may attach is pulled once for the job (``fetch``),
unless a page count already pulled it. A file the seat names without fetching it goes by its id (and
range) alone, never downloaded: every file of an item past the file count, a file that is not a PDF, and
one over ``MAX_SOURCE_BYTES`` (the seat measures it). The check agent's findings, when the kind lists
them (``held``: ``{n, code}``), are carried as they are: they can only add a hold.

ENDINGS. ``delivered`` once the seat's send is done or already done (``delivered.json`` in the home);
``continue:select_again`` when a selected file changed on the matter since it was read (the layout and
the staged send are thrown away; the next sitting selects again in a new runner job, at most
CHANGES_MOST times); ``needs_smd:send_refused`` when the seat refuses the record (nothing written there);
``continue:send_<code>`` when the seat could not be reached or a write was cut short (the same record
and digest are sent again next sitting).
``no_space`` (held) when the volume cannot hold a file the send names.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.sitting import as_marker

if TYPE_CHECKING:
    from workrunner_adapters.seat_records_job import Sitting

STAGED = "staged-send.json"
CHANGED = "changed.json"
DELIVERED = "delivered.json"
#: Free space kept on the volume beyond twice the files a pull brings.
DISK_SPARE = 1 << 30
#: How many times a changed file may send the selection back before the job is held for SMD.
CHANGES_MOST = 3
#: The kind's outcomes for an item that names files (every one the seat decides again).
NAMING = frozenset(
    {
        "cannot_cut",
        "too_long_to_search",
        "attached",
        "too_large",
        "too_many",
        "over_limit",
        "not_pdf",
        "cut_too_long",
        "too_large_source",
        "other_recipient",
    }
)


class Held(Exception):
    """A staged send that cannot be put in a record: held for SMD under ``code``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# -- the staged effect ----------------------------------------------------------------------------


def staged(home: Path) -> dict[str, Any]:
    path = home / STAGED
    return json.loads(path.read_text()) if path.is_file() else {}


def stage(home: Path, idem_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The kind's send kept for this module, under its key; its receipt is the payload itself."""
    held = staged(home)
    held[idem_key] = payload
    write_whole(home / STAGED, json.dumps(held, sort_keys=True))
    return payload


def changes(home: Path) -> int:
    path = home / CHANGED
    return int(json.loads(path.read_text()).get("count") or 0) if path.is_file() else 0


# -- the record -----------------------------------------------------------------------------------


def _file(entry: dict[str, Any], read: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """One file of the record: its id, the range asked for, and the source file's sha256 and size as read. A
    file past what the seat fetches was never read: its id (and range) alone, and the seat names it."""
    got = read.get(entry["file_id"])
    out: dict[str, Any] = {"file_id": entry["file_id"]}
    if got is not None:
        out |= {"sha256": got["sha256"], "size": int(got["size"])}
    return {**out, "pages": entry["pages"]} if entry.get("pages") else out


#: A combined file the kind did not search for the pages asked (packs/law_ca/records/narrow.py): never fetched,
#: never sent whole; the seat names it by id under its own reason.
UNSEARCHED = ("cannot_cut", "too_long_to_search")


def _unsearched(item: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in item.get("refused") or [] if f.get("why") in UNSEARCHED]


def _chosen(item: dict[str, Any]) -> list[dict[str, Any]]:
    """Every file an item chose to attach or name that is not an internal paper and not left unsearched, once
    per range (one file cut twice is two entries), attached then named."""
    out, seen = [], set()
    for f in [*(item.get("files") or []), *(r for r in item.get("refused") or [] if r.get("why") not in UNSEARCHED)]:
        key = (f["file_id"], f.get("pages") or "")
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def to_read(payload: dict[str, Any], listing: dict[str, dict[str, Any]]) -> list[str]:
    """The ids of the files the seat may attach, once each, in item order: what the workspace must read for
    their sha256 and size. Never a file the seat names without fetching it: every file of an item past the
    file count (``too_many``, refused before any fetch), a file that is not a PDF (refused on its type), or
    one past the fetch limit; those go in the record by id alone."""
    out: list[str] = []
    for item in payload["items"]:
        sending = item["outcome"] in NAMING or item.get("to_requester_only")
        if not sending or item["outcome"] == "too_many":
            continue
        for f in _chosen(item):
            row = listing.get(f["file_id"]) or {}
            if row.get("ext") == "pdf" and not past_fetch(row) and f["file_id"] not in out:
                out.append(f["file_id"])
    return out


# -- the files, pulled once each per job ----------------------------------------------------------


class NoRoom(ValueError):
    """The volume cannot hold the file twice over and the spare."""


def _facts(home: Path) -> dict[str, Any]:
    return json.loads((home / "inputs" / "read.json").read_text())


def remember(home: Path, file_id: str, got: dict[str, Any]) -> None:
    """One file's facts as read (sha256, size, its name in ``inputs/files``, its page count once counted)."""
    facts = _facts(home)
    facts["files"][file_id] = got
    write_whole(home / "inputs" / "read.json", json.dumps(facts, sort_keys=True))


def past_fetch(row: dict[str, Any]) -> bool:
    """A listed file past what the seat fetches (``records_contract.limits.MAX_SOURCE_BYTES``)."""
    from records_contract.limits import MAX_SOURCE_BYTES

    return int(row.get("size") or 0) > MAX_SOURCE_BYTES


def fetch(home: Path, seat: Any, ids: list[str], *, pdf_only: bool = False) -> dict[str, dict[str, Any]]:
    """Every listed file in ``ids`` pulled into ``inputs/files`` once for this job (one pulled before is not
    pulled again), with the sha256 and size of the copy read. Returns the read files by id. A file past what
    the seat fetches is never pulled (the seat names it from its own measure; with ``pdf_only``, neither is a
    file that is not a PDF); NoRoom for a full volume; ValueError(code) for a pull that failed."""

    facts = _facts(home)
    listing = {f["file_id"]: f for f in json.loads((home / "inputs" / "listing.json").read_text())["files"]}
    want = []
    for fid in ids:
        row = listing.get(fid)
        if row is None or fid in facts["files"] or fid in want:
            continue
        if past_fetch(row) or (pdf_only and row.get("ext") != "pdf"):
            continue
        want.append(fid)
    if want:
        need = 2 * sum(int(listing[f].get("size") or 0) for f in want) + DISK_SPARE
        if shutil.disk_usage(home).free < need:
            raise NoRoom("no_space")
        got = seat(
            "records_pull", {"matter_id": facts["matter_id"], "ids": want, "dest": str(home / "inputs" / "files")}
        )
        if got.get("error") == "no_space":
            raise NoRoom("no_space")
        if not got.get("ok"):
            raise ValueError(str(got.get("error") or "pull_failed"))
        for fid, row in (got.get("files") or {}).items():
            remember(home, fid, dict(row))
    return {k: v for k, v in _facts(home)["files"].items() if k in ids}


def record_of(job_id: str, matter_id: str, cents: int, payload: dict[str, Any], read: dict[str, Any]) -> dict[str, Any]:
    """The seat send's record: values only (send_check ``parse_record``)."""
    items = []
    for item in payload["items"]:
        out: dict[str, Any] = {"n": item["n"], "asked": item["asked"]}
        outcome = item["outcome"]
        # A combined file left unsearched rides beside the item's other files, by its id and why alone: the seat
        # never fetches it and names it after what is attached (send_check: ``{"file_id", "unsearched"}``).
        left = [{"file_id": f["file_id"], "unsearched": f["why"]} for f in _unsearched(item)]
        if item.get("to_requester_only"):
            out |= {"reason": "other_recipient", "files": [*(_file(f, read) for f in _chosen(item)), *left]}
        elif outcome in NAMING or left:
            out |= {"reason": "found", "files": [*(_file(f, read) for f in _chosen(item)), *left]}
        elif outcome == "ambiguous":
            out |= {"reason": "ambiguous", "candidates": [c["file_id"] for c in item["candidates"]]}
        elif outcome in ("not_found", "other_matter", "internal"):
            out["reason"] = outcome
            if outcome == "other_matter" and item.get("matter"):
                out["matter"] = item["matter"]
        else:
            raise Held(f"records_outcome_{outcome}")
        out["for_another_person"] = bool(item.get("for_another_person"))
        items.append(out)
    record = {"job_id": job_id, "matter_id": matter_id, "cents": int(cents), "items": items}
    held = [{"n": h.get("n"), "code": str(h["code"])} for h in payload.get("held") or []]  # n None: the whole job
    return record | ({"held": held} if held else {})  # the check's findings: they can only add a hold


def build(s: Sitting) -> dict[str, Any]:
    """The record for the one staged send, every file it names pulled and read; Held, NoRoom, or ValueError
    for a pull that failed (its code)."""
    sends = list(staged(s.home).values())
    if len(sends) != 1:
        raise Held("records_not_one_send")
    listing = {f["file_id"]: f for f in json.loads((s.home / "inputs" / "listing.json").read_text())["files"]}
    ids = to_read(sends[0], listing)
    read = fetch(s.home, s.seat, ids)
    if set(ids) - set(read):
        raise ValueError("file_not_fetched")  # one the seat may attach must be read: the seat refuses it bare
    return record_of(s.job_id, str(_facts(s.home)["matter_id"]), s.cents(), sends[0], read)


# -- the send -------------------------------------------------------------------------------------


def send(s: Sitting) -> str:
    """The staged send, mapped and sent by the seat once: dry run, then confirm with its digest."""
    try:
        record = build(s)
    except Held as held:
        return f"needs_smd:{held.code}"
    except NoRoom:
        return "no_space"  # held: SMD frees the volume; the next sitting sends the same record
    except ValueError as exc:
        return f"continue:{as_marker(f'send_pull_{exc}', 40)}"
    write_whole(s.home / "record.json", json.dumps(record, indent=1, sort_keys=True))
    dry = s.seat("records_send_dry", {"job": s.job_id, "record": record})
    if dry.get("ok") and dry.get("already"):
        return delivered(s, dry)
    if not dry.get("ok"):
        return ended(s, dry)
    write_whole(s.home / "send-dry-run.json", json.dumps(dry, indent=1, sort_keys=True))
    sure = {"confirm": str(dry.get("digest") or ""), "plan": str(dry.get("plan") or "")}
    done = s.seat("records_send", {"job": s.job_id, "record": record, **sure})
    return delivered(s, {**dry, **done}) if done.get("ok") else ended(s, done)


def delivered(s: Sitting, answer: dict[str, Any]) -> str:
    keep = {k: answer.get(k) for k in ("digest", "plan", "verdict", "smd_reviews_first", "already") if k in answer}
    write_whole(s.home / DELIVERED, json.dumps(keep, sort_keys=True))
    return "delivered"


def ended(s: Sitting, answer: dict[str, Any]) -> str:
    """A send that did not go: select again, held for SMD, or the same send next sitting."""
    error = str(answer.get("error") or "send_failed")
    if error == "changed":
        return select_again(s)
    if error == "send_refused":
        return "needs_smd:send_refused"  # nothing written on the seat; the record is kept in the home for SMD
    return f"continue:{as_marker(error, 40)}"


def select_again(s: Sitting) -> str:
    """A selected file changed on the matter: the layout and the staged send thrown away, and the next sitting
    selects again in a new runner job."""
    count = changes(s.home) + 1
    write_whole(s.home / CHANGED, json.dumps({"count": count}))
    shutil.rmtree(s.home / "inputs", ignore_errors=True)
    (s.home / STAGED).unlink(missing_ok=True)
    if count > CHANGES_MOST:
        return "needs_smd:files_keep_changing"
    return "continue:select_again"
