"""The contract of the plumbing: every call the components make to a client's seat, and the shapes they share.
Call shapes only, no logic. The fake every test uses is ``document_deliverables/tests/plumbing/fake_seat.py``.

THE ONE DOOR. Everything goes through ``Seat.call(op, **args)``. It answers a dict, always with ``ok``; when not ok,
``error`` is a code. It does not raise for a seat out of reach. Paths in ``args`` are on the workspace's own disk.
``OPS`` holds one row for each call and is all that says what the call takes, answers and goes by."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple, Protocol

Answer = dict[str, Any]


class Seat(Protocol):
    """The one door to a client's seat. Real: ``plumbing/seat.py``. In tests: ``fake_seat.FakeSeat``."""

    def call(self, op: str, **args: Any) -> dict[str, Any]: ...


class Op(NamedTuple):
    """One call to the seat."""

    args: str  # in the order they go on its line; ``?`` marks an optional one
    read: bool  # READ or ONCE
    holds: dict[str, type]  # what a good answer must hold for the caller to work from it (ops.py)
    way: str = ""  # its way in: a method of seat.py's; none, and it is the function of its own name in reads.py
    name: str = ""  # that way's word for it: the broker's verb, or the program in scripts.py


#: READ may be asked again (3 tries; a restarting seat is waited out about 5 minutes). ONCE is asked once, never again
#: by itself: for a write, a lost answer is NOT "nothing happened": look first. ``save.py`` and ``reply.py`` alone ask
#: for the ones that save, reply or end a request.
READ, ONCE = True, False
TAUGHT = "owed_id rule proof about how message_id? kinds? whose? reader? matter? evidence? after_reply?"
KEPT = {"standards": list, "unread": list, "relationships": list}
OPS: dict[str, Op] = {
    # THE REQUEST. The first read of its row is the claim, made once. supports: what the seat does for it. row: id kind
    # reason refusal_code request_ref document_class matter_number matter_id inferred_matter_id inferred_matter_number
    # deadline_at request_graph_id conversation_id claimed_at envelope delivered seat_turn_open; seat_paused (the word
    # of PAUSED it holds with, absent when none); tasks: each ask the seat accepted (its id, kind of work, matter_id and
    # envelope). matter_id is the one the agents' tools read. Refuses: already_delivered (closed), not_the_workspaces
    # (ended or gone to SMD), no_such_row, bad_id
    "handover_row": Op("owed_id", READ, {"row": dict}, "broker", "row"),
    # The conversation up to the claim. Each message: graph_message_id internet_message_id sender received_at ours
    # subject text, and attachments (attachment_id name content_type size inline) with attachments_skipped (name type),
    # or attachments_unread
    "handover_mail": Op("owed_id", READ, {"request": dict, "thread": list}, "broker", "mail"),
    # Received mail after ``since`` (claimed_at), each with ``queued``. ``sent`` ABSENT: Sent Items was not read
    "answer_thread": Op("request_ref since", READ, {"requester": str, "messages": list}, "broker", "answers"),
    # The file is written whole to dest
    "answer_file": Op("graph_message_id attachment_id dest", READ, {"name": str, "sha256": str, "bytes": int}),
    # The seat checks number against id; the same pair again is harmless. Refuses: staged, matter_mismatch,
    # matter_not_found, no_matter_read, operator_matter
    "handover_matter": Op("owed_id number id", ONCE, {"matter_id": str}, "record", "matter"),
    # Whether a reply went out in the thread since the claim. With reclaim, the claim is moved to now: claimed_at
    "handover_answered": Op("owed_id reclaim?", ONCE, {"answered": bool}, "broker", "answered"),
    # The tasks and matters are fixed from here; harmless again. tasks: the ids planned for. Refuses: new_task
    "handover_stage": Op("owed_id tasks?", ONCE, {"staged": bool}, "broker", "stage"),
    # Whether the reply can carry these papers of the matter's file (file_id pages sha256 task), nothing sent. files:
    # file_id name pages size. Refuses: attach_refused, refused (file_id code say)
    "handover_attach": Op("owed_id attach", READ, {"files": list}, "record", "attach"),
    # THE ONE REPLY, once a row on the seat's side: the same record again is safe. record: owed_id form files (file_id
    # name bytes sha256 task [revises]) answer message [attach left], and what ``ready_made.accept`` gave. reply: sent,
    # already_sent; failed, unknown (ask again); refused, not_owed (never). A file that is not on its task's matter at
    # its sha256 ENDS the row
    "handover_deliver": Op("record", ONCE, {"delivered": bool, "already": bool, "reply": str}, "record", "deliver"),
    # What an email taught, for the seat to judge and keep; safe again. after_reply: nobody is written to about it
    "handover_rule": Op(TAUGHT, ONCE, {"accepted": bool}, "record", "rule"),
    "handover_prefer": Op("owed_id quote kind signer about", ONCE, {"accepted": bool}, "record", "prefer"),  # _older
    "usage_report": Op("requests", ONCE, {"kept": list, "unknown": list}, "record", "usage-report"),
    # THE CLIENT'S SYSTEM, READ. words: 1-120 characters. matters: number id title caption status
    "cases": Op("words", READ, {"more": bool, "matters": list}, "connector", "cases"),
    # files: id name ext size folderId updated modified created folder. No hash. name is WITHOUT the extension; a few
    # rows carry it in both (tasks.filing.full_name). folder: whole path. A file just saved can be missing for minutes.
    # within: seconds for all of it, asked once
    "matter_listing": Op("matter_id within?", READ, {"files": list}),
    # files: {id: the name to write it under in dest}. sha256 and created by id, failed{id: why}
    "pull_files": Op("matter_id files dest partial?", READ, {"sha256": dict, "created": dict, "failed": dict}),
    # folders: id name parentId path. files: folderId created
    "matter_folders": Op("matter_id", READ, {"folders": list, "files": list}),
    # Of the bytes as served now: a new version can show the old ones for minutes. Refuses: not_readable (gone, or empty)
    "read_sha": Op("matter_id file_id", READ, {"version": str, "folder_id": str, "name": str, "sha256": str}),
    # THE CLIENT'S SYSTEM, WRITTEN. Asked twice, each is there twice: a receipt goes before every one (save.py)
    "make_folder": Op("matter_id name parent_id?", ONCE, {"folder_id": str}, "write", "make_folder"),
    # The new file's id is NOT answered. It goes in three steps inside the one call (seat.py), a version too
    "send_file": Op("matter_id folder_id folder_name path name", ONCE, {"folder_id": str}, "write", "send_file"),
    # Refuses: version_refused, nothing stored: the file is no longer at that version, folder and name, or it broke
    "send_version": Op("matter_id file_id version folder_id name path", ONCE, {}, "write", "send_version"),
    # pages: 400 at most asked; {"n": text or null} answered
    "page_readings": Op("sha256 pages", READ, {"pages": dict}),
    # THE FIRM'S LIBRARY AND RULES, READ RAW: library.py, alone in asking for these, chooses and lays out. files, in the
    # order accepted: role ("base" or "examples") attorney set_type file_id sha256 accepted_at. attorney is the folded
    # name ("avery quill"), null for the firm's own. Each file's bytes are written to dest/<sha256>.docx. kind "" ->
    # files []; kinds and attorneys are always the whole library's. No library folder on the seat is an empty library; a
    # folder without a readable accepted.json refuses library_unreadable
    "library": Op("kind dest", READ, {"files": list, "kinds": list, "attorneys": list}),
    # files: {name: text or null}. A name is a path in the seat's settings; null: not there, never "could not be read"
    "firm_files": Op("names", READ, {"files": dict}),
    "responsible_attorney": Op("matter_id", READ, {"name": str}),  # name: "" for none
    # notes: {name: [state, text]}, a name without ".txt". state: the note's sha256, "none", or why it was not taken
    "working_notes": Op("names", READ, {"notes": dict}),
    # WHAT WAS KEPT THAT APPLIES to a piece of work, the Knowledge Base's one answer (workspace_broker/knowledge_for.py says
    # what each item holds). person: a name or an address; scheduled: whom a scheduled run writes to, in its place
    "knowledge_for": Op("work person? subject? scheduled?", READ, KEPT),
}

# WHAT AN ERROR CODE MEANS. A code in none of these is the seat REFUSING: asking again changes nothing.
AWAITING = "awaiting_approval"  # the firm's yes to drafting past its cost limit: nothing begun or said, SMD not told
#: The client has the Operator paused, or the seat's limit refuses saves, or one of the two cannot be read: held till over.
PAUSED = frozenset({"seat_paused", "seat_stop_unread", "seat_not_permitted", "seat_limit_unread",
                    "seat_held", AWAITING})  # fmt: skip
#: Nothing was sent: safe to ask again, a write too. Look here BEFORE UNREACHABLE, whose first word one shares.
NOTHING_SENT = PAUSED | {"seat_unreachable:nothing_placed", "record_not_placed"}
#: The seat cannot be reached now, each perhaps with ``:cause`` after it. A WRITE MAY HAVE HAPPENED.
UNREACHABLE = frozenset({"seat_unreachable", "seat_error", "seat_draining", "connection_error", "broken_pipe_error",
    "connection_refused_error", "connection_reset_error", "connection_aborted_error"})  # fmt: skip
#: The call was cut off by its own clock, or ended there with no answer (no_payload), or this machine failed
#: under it (os_error). A WRITE MAY HAVE HAPPENED, or may still be happening.
CUT_OFF = frozenset({"timeout_expired", "timeout_error", "no_payload", "os_error"})
#: The seat answered, and it is not the time: ask again later, nothing is wrong and nothing is ended.
LATER = frozenset({"seat_turn_open", "matter_unread", "mailbox_unread", "no_mailbox", "no_matter_read"})


def later(code: str) -> bool:
    """Whether to ask again later. A write that got one of these may have happened, unless it is in NOTHING_SENT."""
    return code in NOTHING_SENT or code.partition(":")[0] in UNREACHABLE | CUT_OFF | LATER


SEAT_APP = "EIGHT_SEAT_APP"  # the variable that names an agent's seat to its tool, set by agents.py alone

# WHERE THINGS LIE under a row's home, ``~/workrunner/<row>/``. Agents read there and never write there.
REQUEST_DIR = "inputs/request"  # the request email's own files
THREAD_FILES = "thread/files"  # every other message's files
AFTER_CLAIM = "thread/after-claim.json"  # mail that came after the claim, as last read
LISTING = "case-files/listing.json"  # the matter's files, as last listed
WORKED_FROM = "case-files/worked-from.json"  # that list as it was when the Worker handed back
CASE_FILES = "case-files/files"  # the ones fetched
PAGES = "pages"  # <file id>/<n>.txt, a file's pages as text, or text.txt, all the words of a Word file
LIBRARY = "library"  # <slot>/base, <slot>/examples, <slot>/others
RULES = "rules.txt"
STAGED = "staged"  # the finished work and its result, held for a check


@dataclass(frozen=True)
class Row:
    """One request, as ``handover_row`` answers it; ``raw`` is the whole row, ``supports`` what the seat does for it."""

    owed_id: str
    request_ref: str
    claimed_at: str
    matter_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    supports: tuple[str, ...] = ()
