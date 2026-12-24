"""Carry one hand-over row from a client's seat to the workspace's lead, and keep what the lead reads.

    python -m workrunner_adapters.handover_job <owed id> --seat-app hermes-<slug> --repo <checkout> --home <dir>
    python -m workrunner_adapters.handover_job refresh <owed id> --seat-app ... --repo ... --home ...

Run on the client's ops workspace by bin/ops-workrunner-run (the claim's kind ``as_asked``), under ops-job
(docs/plans/job-runner/workspace-handoff.md). Every hand-over row takes the four-step route since 2026-12-15:
prepared, the job runner's agent, code's check, the finish. This driver is the first step. It:

1. reads the open row from the seat (seat_handover ``handover_row``); a row closed meanwhile ends
   ``already_delivered`` (another route delivered it), one back with SMD ends ``handover_not_ours``
   (still_ours.py), and a row whose result is already staged for the finish ends ``staged_for_check``;
2. lays out what the lead starts from under ``<home>/<id>/inputs`` (:func:`to_monitor`): the request email and
   its thread, read by id from the Operator's mailbox up to the claim, the hold, the firm's base and examples for
   the row's document class, its rules and the documents already delivered. The matter is not pulled: the lead
   lists, fetches and reads what it needs (row_tools). Every seat call here is a read, made through the staged
   seat (handover_staged ``hold``), so nothing is filed from the claim;
3. writes the row's runaway stop and conversation, and ends ``to_monitor``: bin/ops-workrunner-run leaves its one
   task for the conversation's lead (bin/ops-monitor).

Prints one line, ``WORKRUNNER_END <id> <code>``, with the codes the tick already knows. ``refresh`` reads the row
again before a worker starts (:func:`refresh`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from packs.general.handover import flow
from records_contract import first_copy
from workrunner_adapters import handed
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_errors import set_call_deadline
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_revise import lay_out_delivered
from workrunner_adapters.sitting_end import unreached

#: How long a claim may take: its seat calls wait no later than this, less the margin (seat_errors
#: ``set_call_deadline``). The as_asked kind's own wall (kind.toml ``[limits] wall_s``) is the claim's.
WALL_S = 3600
DELIVER_MARGIN_S = 300

#: The runaway stop on one request's lead session, everything in it (the Captain, 2026-12-15: "no one cares about
#: spend limits. we need a working product first."). A kind's own cap below it is raised to it; above it (the
#: chronology's) is kept.
DEFAULT_CAP_USD = 200.0
#: In ``inputs/delivered``: the earlier drafts a request naming no listed document could not be given.
UNREAD = "UNREAD.txt"
#: In ``inputs/request``: the kinds this email asked for that the firm has not switched on.
NOT_ON = "NOT_SWITCHED_ON.txt"


def not_switched_on(row: dict[str, Any]) -> str:
    """The lead's one line naming the listed kinds this email was refused as not switched on for the firm (the
    broker's ``not_switched_on``, job_intake ``hand``), or "" when none."""
    from workspace_broker.drafting_ledger import CLASS_LABEL

    kinds = [CLASS_LABEL[k] for k in (row.get("envelope") or {}).get("not_switched_on") or [] if k in CLASS_LABEL]
    if not kinds:
        return ""
    return f"Not switched on for this firm, and not to be drafted on this row: {', '.join(kinds)}."


STARTED = time.monotonic()


def lay_out(seat: SeatCall, row: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """What the lead starts from, once. ``{"folders", "ok", "delivered", "error"?}``. The matter is not pulled: the
    lead lists and fetches what it needs into ``inputs/matter`` (row_tools)."""
    folders = {
        "request": inputs / "request",
        "matter_files": inputs / "matter",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
    }
    delivered = None
    if row.get("delivered"):
        folders["delivered"] = inputs / "delivered"
        job = {"matter_id": row["matter_id"], "revise": {"files": row["delivered"], "folder_id": ""}}
        classless = not row.get("document_class") and (row.get("envelope") or {}).get("lane") == "drafting"
        delivered = lay_out_delivered(seat, job, inputs, partial=classless)
        if delivered.get("unread"):  # named in what the lead is given, never the firm
            names = "\n".join(sorted(delivered["unread"].values()))
            write_whole(folders["delivered"] / UNREAD, f"These earlier drafts could not be read:\n{names}\n")
        if "error" in delivered:
            return {"folders": folders, "ok": False, "delivered": None, "error": "inputs_unreadable"}
    if (inputs / ".ready").exists():
        write_also(row, inputs / "request")
        return {"folders": folders, "ok": True, "delivered": delivered}
    for key in ("request", "matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    request, thread = read_request(seat, row)
    asked, threaded, held = flow.REQUEST_FILES
    write_whole(folders["request"] / asked, request + "\n")
    write_whole(folders["request"] / threaded, thread + "\n")
    hold = f"reason: {row.get('reason')}\nstop: {row.get('refusal_code')}\nkind: {row.get('kind')}\n"
    write_whole(folders["request"] / held, hold)
    write_also(row, folders["request"])
    if off := not_switched_on(row):
        write_whole(folders["request"] / NOT_ON, off + "\n")
    klass = str(row.get("document_class") or "")
    slots = library_slots(row)
    library = {"ok": True}
    # Every attorney's files, as the lead's first look; the rules and the voice the matter's attorney's, read once.
    signer = handed.of_matter(seat, str(row.get("matter_id") or ""), request)
    for slot, sub in slots:
        base, examples = folders["firm_base"] / sub, folders["examples"] / sub
        base.mkdir(parents=True, exist_ok=True)
        examples.mkdir(parents=True, exist_ok=True)
        got = handed.lay(seat, slot, base, examples, signer)
        # A voice the seat answered but could not give (preferences_unusable) is the lead's to meet at ``library``,
        # never a stop here; one the seat never answered waits like the library.
        got = got if not got["voice"].get("ok") and unreached(got["voice"]) else got["library"]
        library = library if not library.get("ok") else got
    lane = str((row.get("envelope") or {}).get("lane") or "")
    rules_kind = klass or LANE_KINDS.get(lane, "") or ("" if lane == "drafting" else "memo")
    # A drafting request naming none of the listed documents: no kind's rules are picked for it. The firm's rules,
    # each with the kinds it is recorded for (firm_rules ``for_lead``); the lead reads the request and names the
    # kind itself (``row_tools library <row> <kind>``).
    every = {} if rules_kind else {"every": True}
    rules = seat("rules", {"kind": rules_kind, "dest": str(folders["rules"]), **signer.rules, **every})
    ok = bool(request) and all(x.get("ok") for x in (library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    out = {"folders": folders, "ok": ok, "delivered": delivered}
    return out | ({} if ok else {"error": "inputs_unreadable"})


def library_slots(row: dict[str, Any]) -> list[tuple[str, str]]:
    """The firm's library slots a row lays out, each with the folder under base/ and examples/ it goes in ("" the
    folder itself): the row's document class; with none, its lane's own, as that lane's recipe finds them (a
    chronology's ``medical_chronology``, chron_layout.py ``LIBRARY_KIND``; a demand's ``demand_letter.<variant>``,
    each variant). A row of neither names none."""
    klass = str(row.get("document_class") or "")
    if klass:
        return [(klass, "")]
    from workrunner_adapters.chron_layout import LIBRARY_KIND
    from workrunner_adapters.demand_sitting import SLOT

    kind = LANE_KINDS.get(str((row.get("envelope") or {}).get("lane") or ""), "")
    if kind == LIBRARY_KIND:
        return [(LIBRARY_KIND, "")]
    if kind and SLOT.startswith(f"{kind}."):
        from packs.law_ca.demand.steps import VARIANTS  # which variant a letter takes is the work's: each laid out

        return [(SLOT.format(variant=v), v) for v in VARIANTS]
    return []


def row_kind(row: dict[str, Any]) -> str:
    """The pack's kind (packs/law_ca/kinds/<kind>) of a row's document: its document class's, else its lane's, ""
    for neither. What its format check (result_check) reads, and its runaway stop after the lane's own
    (:func:`kind_cap_usd`)."""
    from workrunner_adapters.seat_job import KIND_OF

    klass = str(row.get("document_class") or "")
    lane = str((row.get("envelope") or {}).get("lane") or "")
    return KIND_OF.get(klass, klass) if klass else LANE_KINDS.get(lane, "")


def named_slots(name: str) -> tuple[list[tuple[str, str]], bool]:
    """The library slots a name the lead gives stands for, by the maps a row's own slots come from
    (:func:`library_slots`): a lane's name or its kind every slot of it, one of those slots itself, a document class
    or its kind that class's; any other name as it is. And whether the name is one code knows."""
    from workrunner_adapters.seat_job import KIND_OF

    wanted = "_".join(name.replace("-", " ").lower().split())
    for lane, kind in LANE_KINDS.items():
        slots = library_slots({"envelope": {"lane": lane}})
        if wanted in (lane, kind):
            return slots, True
        if hit := [s for s in slots if s[0] == wanted]:
            return hit, True
    klass = next((c for c, k in KIND_OF.items() if wanted == k), wanted)
    return [(klass, "")], klass in KIND_OF


def same_slot(a: str, b: str) -> bool:
    """Whether two names (a row's slot kind, a library folder's name, a name the lead asked by) stand for one library
    slot: the same name, or names :func:`named_slots` reads as sharing a slot, by the folder each slot is laid in (a
    row's ``discovery_responses`` and the lead's ``discovery_response``; a demand's variant by its slot or its
    folder)."""

    def folders(name: str) -> set[str]:
        return {sub or kind for kind, sub in named_slots(name)[0]}

    return a == b or bool(folders(a) & folders(b))


#: The later emails asking for the same work, added to this row at intake (workspace_broker/job_intake.py
#: ``attach``): their ids and words, beside the request, rewritten at every lay-out so one added since is read.
ALSO_FILE = "also.txt"


def write_also(row: dict[str, Any], request: Path) -> None:
    also = [a for a in (row.get("envelope") or {}).get("also") or [] if isinstance(a, dict)]
    if not also:
        return
    request.mkdir(parents=True, exist_ok=True)
    text = "\n\n---\n\n".join(
        f"Email: {a.get('request_ref')}\n\n{str(a.get('request_text') or '').strip()}" for a in also
    )
    write_whole(request / ALSO_FILE, text + "\n")


#: The seat's own turn's note on an email the workspace has (``workspace_broker/seat_note.py``), laid beside the
#: request: what the Operator did or found on the file for that email, its word, unverified.
SEAT_NOTE_FILE = "seat-note.txt"
SEAT_NOTES = "seat_notes"
#: ``row_tools thread``'s line while the seat's own turn on the row's email still runs (broker ``seat_note.py``).
SEAT_TURN_OPEN = (
    "SEAT TURN OPEN the Operator is still working on this email on the seat and its note may not be here yet:"
    " end as you would; code files and replies once its turn ends, and resumes you to read its note if it arrives later"
)


def _seat_notes_text(row: dict[str, Any]) -> str:
    notes = [n for n in (row.get("envelope") or {}).get(SEAT_NOTES) or [] if isinstance(n, dict)]
    return "\n\n---\n\n".join(f"Email: {n.get('request_ref')}\n\n{str(n.get('text') or '').strip()}" for n in notes)


def write_seat_notes(row: dict[str, Any], request: Path) -> Path | None:
    """The row's seat notes, one per email, written beside the request; the path, or None when the row has none
    (nothing is written, as before)."""
    text = _seat_notes_text(row)
    if not text:
        return None
    request.mkdir(parents=True, exist_ok=True)
    write_whole(request / SEAT_NOTE_FILE, text + "\n")
    return request / SEAT_NOTE_FILE


def seat_turn(row: dict[str, Any], home: Path) -> str:
    """Before code files the lead's READY TO FILE (``ops-monitor`` ``act``, ``row_tools seat``): ``open`` while the
    seat's own turn on one of the row's emails still runs (code waits: the lead is not resumed, nothing is paid);
    ``new <digest>`` while the row holds seat notes the lead has not read (the lead is resumed to read them; the
    digest names that set of notes); else ``ok`` (code files). Read means laid out by the lead's own ``row_tools
    thread`` after the notes arrived (it lays them out before it reads the mail, so a mail the seat cannot give
    still counts): the ``seat-note.txt`` it writes is the evidence, never the monitor's decision to resume. The
    monitor resumes once per digest (``ops-monitor`` ``seat-resumed``): a second ``new`` for the same notes files
    the lead's reply as it stands, so a lead that never reads them costs one resume, not one per tick."""
    if row.get("seat_turn_open") is True:
        return "open"
    text = _seat_notes_text(row)
    if not text:
        return "ok"
    try:
        laid_out = (home / "inputs" / "request" / SEAT_NOTE_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        laid_out = ""
    return "ok" if laid_out == text.strip() else f"new {hashlib.sha256(text.strip().encode()).hexdigest()[:16]}"


def refresh_delivered(seat: SeatCall, home: Path, matter_id: str) -> list[str]:
    """Before each worker start: every delivered document laid out for the row read again by id (``read_sha``);
    one the firm changed since is pulled again, so a worker sent back starts from the live version, never the one
    first laid out. The changed file ids; a file that cannot be read is left as it was (the finish refuses a new
    version of a file no longer at its base sha256)."""
    from workrunner_adapters.seat_revise import KEPT

    inputs = home / "inputs"
    kept_path = inputs / KEPT
    if not kept_path.exists() or not matter_id:
        return []
    kept = json.loads(kept_path.read_text(encoding="utf-8"))
    folder, changed = inputs / "delivered", []
    for fid, f in (kept.get("files") or {}).items():
        live = seat("read_sha", {"matter_id": matter_id, "file_id": fid})
        if not live.get("ok") or live.get("sha256") == f.get("base_sha256"):
            continue
        first_copy.laid_over(home, fid, f["base_sha256"])  # before the pull: work begun from it is never based on this
        got = seat("pull_files", {"matter_id": matter_id, "files": {fid: f["name"]}, "dest": str(folder)})
        sha = (got.get("sha256") or {}).get(fid) if got.get("ok") else None
        if sha:
            f["base_sha256"], f["bytes"] = sha, (folder / f["name"]).stat().st_size
            changed.append(fid)
    if changed:
        write_whole(kept_path, json.dumps(kept, indent=1))
    return changed


def refresh(seat: SeatCall, home: Path, row: dict[str, Any]) -> list[str]:
    """The row read again as the seat gives it now: its delivered files (:func:`refresh_delivered`), its later
    asks, and its conversation, so a row whose conversation the seat could not name at the claim joins that
    conversation's lead once it can. The changed file ids."""
    changed = refresh_delivered(seat, home, str(row.get("matter_id") or ""))
    write_also(row, home / "inputs" / "request")
    if row.get("conversation_id") and (home / CONVERSATION).is_file():
        write_whole(home / CONVERSATION, conversation_key(row) + "\n")
    return changed


def _message(m: dict[str, Any]) -> str:
    head = f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}"
    return f"{head}\n\n{str(m.get('text') or '').strip()}"


def lay_out_request_again(
    seat: SeatCall, row: dict[str, Any], request_dir: Path, got: dict[str, Any] | None = None
) -> bool:
    """The request and its thread laid out again from the mailbox, up to the row's claim as it is now (the finish,
    after a reply went out in the thread meanwhile: handover_finish ``answered_since``). False, writing nothing,
    when the mailbox cannot give them. ``got``: the seat's ``handover_mail`` answer, when the caller read it."""
    got = seat("handover_mail", {"owed_id": str(row["id"])}) if got is None else got
    if not (got.get("ok") and isinstance(got.get("request"), dict)):
        return False
    asked, threaded, _held = flow.REQUEST_FILES
    request_dir.mkdir(parents=True, exist_ok=True)
    thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
    write_whole(request_dir / asked, _message(got["request"]) + "\n")
    write_whole(request_dir / threaded, "\n\n---\n\n".join(_message(m) for m in thread) + "\n")
    return True


def read_request(seat: SeatCall, row: dict[str, Any]) -> tuple[str, str]:
    """(the request email, its thread up to the claim), read by id from the Operator's mailbox on the seat
    (seat_handover ``handover_mail``); text kept in this job's home only. When the mailbox cannot give it,
    the words the seat recorded with the row (a refused drafting request's envelope), and no thread."""
    got = seat("handover_mail", {"owed_id": str(row["id"])})
    if got.get("ok") and isinstance(got.get("request"), dict):
        thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
        return _message(got["request"]), "\n\n---\n\n".join(_message(m) for m in thread)
    env = row.get("envelope") or {}
    return str(env.get("request_text") or "").strip(), ""


#: The lane's kind a row of a lane and no document class is (its library slots and runaway stop).
LANE_KINDS = {"medchron": "medical_chronology", "demand": "demand_letter"}


def kind_cap_usd(row: dict[str, Any], pack: Path) -> float:
    """The row's runaway stop: its kind's own cap (kind.toml ``[cost] cap_micros``) when above
    :data:`DEFAULT_CAP_USD`, else that."""
    import tomllib

    lane = str((row.get("envelope") or {}).get("lane") or "")
    kind = LANE_KINDS.get(lane) or row_kind(row)
    if not kind:
        return DEFAULT_CAP_USD
    try:
        cost = tomllib.loads((pack / "kinds" / kind / "kind.toml").read_text(encoding="utf-8")).get("cost") or {}
        return max(int(cost["cap_micros"]) / 1_000_000, DEFAULT_CAP_USD)
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_CAP_USD


#: The row's conversation, as the lead for it is keyed (bin/ops-monitor): a safe name for the email conversation
#: the row's request is in, or for the row itself when the seat has not bound one.
CONVERSATION = "conversation"


def conversation_key(row: dict[str, Any]) -> str:
    import hashlib

    said = str(row.get("conversation_id") or "") or f"row:{row.get('id')}"
    return hashlib.sha256(said.encode("utf-8")).hexdigest()[:20]


def to_monitor(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """A firm job request handed to the workspace's lead at once: its request, thread, firm rules, library and
    delivered files laid out, nothing pulled and nothing prepared (the lead lists, fetches and reads what it needs,
    row_tools), its runaway stop and conversation written. The claim ends ``to_monitor``: a part of the lay-out the
    seat did not give is read by the lead itself (row_tools ``thread``)."""
    pack = Path(__file__).resolve().parent.parent / "packs" / "law_ca"
    write_whole(home / "cap_usd", f"{kind_cap_usd(row, pack):.2f}\n")
    write_whole(home / CONVERSATION, conversation_key(row) + "\n")
    lay_out(seat, row, home / "inputs")
    return "to_monitor"


#: A matter prepare read (prepare_matter.py, the half-price reading): a chronology's page debit is made from it.
PREPARED = "prepared"


def matter_records(home: Path) -> Path:
    """Where prepare keeps chron_records' lay-out of the row's matter (its manifest.json): outside the row's home,
    so the worker's task names prepared/ only (prepare_reads ``records_dir``)."""
    from workrunner_adapters.prepare_reads import records_dir

    return records_dir(home)


def chronology_record(home: Path, row: dict[str, Any], *, filed: bool = True) -> dict[str, Any] | str:
    """The chronology's debit for a hand-over delivery that files a chronology document: the covered set and the
    pages read of each covered matter file, as the seat records it (handover_return). ``{}`` for a row that is not
    a chronology, or a delivery that files nothing (an answer); ``{"chronology": {...}}`` for one; a code the lead
    can act on when nothing was read.

    Built from what was really read, by either route: the pages ``row_tools read`` saved (``pages/<file id>/``),
    and the pages prepare read (prepared/index.json ``read``, through the lay-out's manifest at
    :func:`matter_records` when prepare made one, chron_delivery.matter_rows unchanged). A file is covered only when
    every page of it was read, by either route or both together; the matter listing
    (``row_tools list``, case-files/listing.json) names the rest as uncovered. The seat drops what an earlier delivery
    on the matter already covered, so the same pages are never paid twice."""
    if not filed or str((row.get("envelope") or {}).get("lane") or "") != "medchron":
        return {}
    got = chronology_now(home)
    return got if isinstance(got, str) else {"chronology": got}


def chronology_now(home: Path) -> dict[str, Any] | str:
    """The chronology debit of :func:`chronology_record`, read from the row's home as it is now; or the code.

    Only the matter's own files (``row_tools list``) read cover to cover are debited, each with the pages read of it:
    pages read of a file not covered, or of a file that is not the matter's (a copy of a document the workspace
    filed), are not, so the record never names a read file its covered set leaves out (the seat's
    ``chronology_bad_record``, 2026-12-17). The finish reads it again before each delivery (handover_finish), so a
    record staged before a read was corrected is never sent as it was. A finished recipe run's reading
    (row_recipe.py, its ``record.json``: covered, uncovered and the pages read, by the matter's file ids) is debited
    too: the recipe read the matter, and a lead that checked its output read only what it needed (2026-12-21)."""
    try:
        read, covered = _prepared_reads(home)
        rows = _prepared_rows(home, covered, read)
    except (OSError, ValueError, TypeError, KeyError):
        return "chronology_unread"
    debit = {str(r["file_id"]): set(r["pages"]) for r in rows["read"]}
    done = set(rows["covered"])
    matter = _listed_ids(home)
    for fid, pages in _tool_reads(home).items():
        if fid not in matter:
            continue  # not one of the matter's files: never debited
        debit.setdefault(fid, set()).update(pages)
        if _every_page(_page_count(home, fid), debit[fid]):
            done.add(fid)
    for run in _recipe_records(home):  # what a finished recipe run read: its delivery record's own debit
        for r in run.get("read") or []:
            if isinstance(r, dict) and r.get("file_id"):
                debit.setdefault(str(r["file_id"]), set()).update(int(p) for p in r.get("pages") or [])
        got = run.get("covered")
        cov: dict[str, Any] = got if isinstance(got, dict) else {}
        done |= {str(f) for f in cov.get("covered") or []} | {str(f) for f in run.get("covered_unread") or []}
        matter |= {str(f) for f in cov.get("uncovered") or []}
    listed = matter | set(rows["uncovered"]) | done
    if not done:
        return "chronology_no_file_read_whole"  # a chronology covers what was read cover to cover, nothing less
    record: dict[str, Any] = {
        "covered": {"covered": sorted(done), "uncovered": sorted(listed - done), "pulled": len(listed)},
        "read": [{"file_id": f, "pages": sorted(debit[f])} for f in sorted(done) if debit.get(f)],
    }
    unread = sorted(f for f in done if not debit.get(f))
    if unread:
        record["covered_unread"] = unread
    return record


def _recipe_records(home: Path) -> list[dict[str, Any]]:
    """The delivery record of every recipe run that finished (``recipe/recipe-<n>/``, ending ``done ...``)."""
    from workrunner_adapters.result_bar import endings

    out = []
    for folder, end in endings(home):
        try:
            got = json.loads((folder / "record.json").read_text(encoding="utf-8")) if end.startswith("done ") else None
        except (OSError, ValueError):
            got = None
        if isinstance(got, dict):
            out.append(got)
    return out


def _prepared_reads(home: Path) -> tuple[dict[str, set[int]], set[str]]:
    """(pages prepare read by file id, the files it read every page of), from prepared/index.json."""
    path = home / PREPARED / "index.json"
    if not path.is_file():
        return {}, set()
    index = json.loads(path.read_text(encoding="utf-8"))
    from workrunner_adapters import chron_records

    manifest = matter_records(home) / chron_records.MANIFEST
    laid = json.loads(manifest.read_text(encoding="utf-8")).get("files") or [] if manifest.is_file() else []
    ids = {str(m.get("file")): str(m.get("file_id") or "") for m in laid}  # an index entry's id, by the lay-out
    counts = {str(m.get("file")): m.get("page_count") for m in laid}
    read: dict[str, set[int]] = {}
    covered: set[str] = set()
    for f in index.get("files") or []:
        fid = str(f.get("file_id") or "") or ids.get(str(f.get("name")), "")
        pages = {int(p) for p in f.get("read") or []}
        if fid and pages:
            read[fid] = pages
            if _every_page(f.get("pages") or counts.get(str(f.get("name"))), pages):
                covered.add(fid)
    return read, covered


def _prepared_rows(home: Path, covered: set[str], read: dict[str, set[int]]) -> dict[str, Any]:
    """prepare's reads as chron_delivery.matter_rows groups them, when prepare laid the matter out; else as read."""
    from workrunner_adapters import chron_records
    from workrunner_adapters.chron_delivery import matter_rows

    records = matter_records(home)
    if (records / chron_records.MANIFEST).is_file():
        return matter_rows(records, [], covered, read)
    rows = [{"file_id": f, "pages": sorted(read[f])} for f in sorted(covered)]
    return {"covered": sorted(covered), "read": rows, "covered_unread": [], "uncovered": sorted(set(read) - covered)}


def _every_page(count: Any, read: set[int]) -> bool:
    """Whether every page of a file of ``count`` pages was read: a file whose pages are not known is not."""
    return isinstance(count, int) and count > 0 and set(range(1, count + 1)) <= read


def _page_count(home: Path, fid: str) -> int | None:
    """The pages of the file ``row_tools fetch`` laid out (``case-files/files/<file id> <name>``): the pages a picture
    makes in an exhibit (jobs/drafting/exhibit_image.py; one, where no picture library is installed), else a PDF's by
    its bytes, whatever it is named; else None."""
    from workrunner_adapters.chron_records import IMAGES, is_pdf
    from workrunner_adapters.exhibit_check import jobs_module
    from workrunner_adapters.records_rehearsal import pdf_pages
    from workrunner_adapters.row_tools import CASE_FILES

    found = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    if not found:
        return None
    if is_pdf(found[0]):
        return pdf_pages(found[0])
    count = jobs_module("drafting/exhibit_image.py").pages(found[0])
    return count or (1 if found[0].suffix.lower() in IMAGES else None)


def _tool_reads(home: Path) -> dict[str, set[int]]:
    """The pages ``row_tools read`` saved, by file id (``pages/<file id>/<n>.txt``)."""
    out: dict[str, set[int]] = {}
    for p in (home / "pages").glob("*/*.txt") if (home / "pages").is_dir() else []:
        if p.stem.isdigit():
            out.setdefault(p.parent.name, set()).add(int(p.stem))
    return out


def _listed_ids(home: Path) -> set[str]:
    """Every file on the matter as ``row_tools list`` read it (case-files/listing.json); none before it was listed."""
    from workrunner_adapters.row_tools import CASE_FILES

    try:
        listed = json.loads((home / CASE_FILES / "listing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(f.get("id")) for f in listed if isinstance(f, dict) and f.get("id") and not f.get("deleted")}


def refresh_main(argv: list[str]) -> int:
    """``refresh <row> --seat-app --repo --home``: :func:`refresh_delivered` for the row, before a worker starts.
    Prints ``REFRESHED <row> <n changed>``; exits nonzero when the row cannot be read (nothing changed)."""
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_job refresh")
    ap.add_argument("owed_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--row-only", action="store_true", help="only whether the seat still gives the row; writes nothing")
    args = ap.parse_args(argv)
    home = Path(args.home) / args.owed_id
    seat = RealSeat(
        args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback"
    )
    got = seat("handover_row", {"owed_id": args.owed_id})
    if not got.get("ok"):
        print(f"REFRESHED {args.owed_id} row_{got.get('error') or 'unread'}")
        return 1
    if args.row_only:
        print(f"REFRESHED {args.owed_id} 0")
        return 0
    print(f"REFRESHED {args.owed_id} {len(refresh(seat, home, got['row']))}")
    return 0


def run_job(owed_id: str, *, home_root: Path, seat: SeatCall) -> str:
    """The claim's one pass over a hand-over row: its ending code (module docstring)."""
    from workrunner_adapters import handover_staged, still_ours

    home = home_root / owed_id
    home.mkdir(parents=True, exist_ok=True)
    if (home / "delivered.json").exists():  # the finish delivered it (handover_finish)
        return "already_delivered"
    if (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists():
        return handover_staged.ENDING  # the lead's result is staged: the finish takes it from here
    seat = handover_staged.hold(seat, home)  # reads only: nothing is filed from the claim
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        return still_ours.refused(str(got.get("error") or ""))
    row = got["row"]
    # The matter's number, for the hand-work task bin/ops-workrunner-run leaves.
    write_whole(home / "matter", str(row.get("matter_number") or row.get("matter_id") or ""))
    return to_monitor(seat, home, row)


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters import handover_staged
    from workrunner_adapters.seat_calls import RealSeat

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["refresh"]:
        return refresh_main(argv[1:])

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_job")
    ap.add_argument("owed_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    args = ap.parse_args(argv)
    scratch = Path(args.home) / args.owed_id / "readback"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    set_call_deadline(STARTED + WALL_S - DELIVER_MARGIN_S)  # no seat call waits out a release past it
    end = run_job(args.owed_id, home_root=Path(args.home), seat=seat)
    print(f"WORKRUNNER_END {args.owed_id} {end}")
    done = ("already_delivered", handover_staged.ENDING, "to_monitor")
    return 0 if end in done else 1


if __name__ == "__main__":
    raise SystemExit(main())
