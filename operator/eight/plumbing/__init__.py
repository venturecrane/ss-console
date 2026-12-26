"""The contract of the plumbing: every call the eight components make to a client's seat, and the shapes they share.

Call shapes only, no logic. The code behind them is in this folder's other modules (README.md names each); the
recording fake every test uses is ``eight/tests/plumbing/fake_seat.py``.

THE ONE DOOR. Everything goes through ``Seat.call(op, **args)``. It answers a dict, always with ``ok``; when not ok,
``error`` is a code. It does not raise for a seat out of reach. Paths in ``args`` are on the workspace's own disk.

READ    may be asked again (3 tries; a restarting seat is waited out about 5 minutes).
ONCE    asked once, never again by itself. For a write, a lost answer is NOT "nothing happened": look first.
        ``save.py`` and ``reply.py`` alone ask for the ones that save, reply or end a request.

THE REQUEST (op, arguments [optional], what a good answer holds)
  handover_row [READ]       owed_id -> row, supports. The first read is the claim, made once.
      row: id kind reason refusal_code request_ref document_class matter_number matter_id inferred_matter_id
      inferred_matter_number deadline_at request_graph_id conversation_id claimed_at envelope delivered seat_turn_open
      tasks: each ask the seat accepted (id lane matter_id envelope [matter_set_by]). matter_id: where its work is saved
      refuses: already_delivered (closed), not_the_workspaces (ended or gone to SMD), no_such_row, bad_id
  handover_mail [READ]      owed_id -> request, thread. The conversation up to the claim. Each message:
      graph_message_id internet_message_id sender received_at ours subject text, and attachments (attachment_id name
      content_type size inline) with attachments_skipped (name type), or attachments_unread
  answer_thread [READ]      request_ref since -> requester, messages, [sent]. Mail after ``since`` (use claimed_at):
      messages are received mail only, each with ``queued``. ``sent`` ABSENT means Sent Items was not read.
  answer_file [READ]        graph_message_id attachment_id dest -> name sha256 bytes. The file is written whole to dest
  handover_matter [ONCE]    owed_id number id [task] -> set matter_id. That task's alone; the same again is harmless. Refuses:
      staged, matter_mismatch, matter_not_found, no_matter_read, unknown_task, operator_matter (the ask named another)
  handover_answered [ONCE]  owed_id [reclaim] -> answered: a reply went out in the thread since the claim. With
      reclaim, claimed_at instead: the claim is moved to now
  handover_stage [ONCE]     owed_id tasks? -> staged. The tasks and matters are fixed from here; harmless again. tasks:
      the ids planned for. Refuses: new_task, when the row holds another
  handover_attach [READ]    owed_id attach -> files (file_id name pages size). Whether the reply can carry these papers of
      the matter's file (file_id pages sha256 task), nothing sent. Refuses: attach_refused, refused (file_id code say)
  handover_deliver [ONCE]   record -> delivered already reply. THE ONE REPLY, once a row on the seat's side: the same
      record again is safe. record: owed_id form files (file_id name bytes sha256 task [revises]) answer message [attach left], and what
      ``ready_made.accept`` gave. reply: sent, already_sent; failed, unknown (ask again); refused, not_owed (never).
      A file that is not on its task's matter at its sha256 ENDS the row
  handover_prefer [ONCE]    owed_id quote kind signer [about] -> accepted. After the reply only

THE CLIENT'S SYSTEM, READ
  cases [READ]              words (1-120 characters) -> more, matters (number id title caption status)
  matter_listing [READ]     matter_id -> files (id name ext size folderId updated modified created folder). No hash.
      name is WITHOUT the extension; a few rows carry it in both (jobs.filing.full_name). folder: whole path. A file
      just saved can be missing for minutes.
  pull_files [READ]         matter_id files{id: name} dest [partial] -> sha256{id}, created{id}, failed{id: why}
  matter_folders [READ]     matter_id -> folders (id name parentId path), files (folderId created)
  read_sha [READ]           matter_id file_id -> version folder_id name sha256, the hash last, of the bytes as served
      now: a new version can show the old ones for minutes. Refuses: not_readable (gone, or empty)
  page_readings [READ]      sha256 pages (400 at most) -> pages{"n": text or null}. Refuses: no_reader

THE CLIENT'S SYSTEM, WRITTEN. Asked twice, each is there twice: a receipt goes before every one (save.py).
  make_folder [ONCE]        matter_id name [parent_id] -> folder_id
  send_file [ONCE]          matter_id folder_id folder_name name path -> folder_id. The new file's id is NOT answered
      A file over the connector's own limit goes in three steps inside the one call (seat.py), a version too
  send_version [ONCE]       matter_id file_id version folder_id name path -> (ok). Refuses version_refused, nothing
      sent, when the file is no longer at that version, folder and name

THE FIRM'S LIBRARY AND RULES, READ RAW: library.py, alone in asking for these, chooses and lays out.
  library [READ]            kind dest -> files (role "base" or "examples", attorney set_type file_id sha256
      accepted_at), kinds, attorneys. In the order accepted. attorney is the folded name ("avery quill"), null for the
      firm's own. Each file's bytes are written to dest/<sha256>.docx. kind "" -> files []; kinds and attorneys are
      always the whole library's. No library folder on the seat is an empty library; a folder
      without a readable accepted.json refuses library_unreadable
  firm_files [READ]         names -> files{name: text or null}. Names are paths in the seat's settings; null: not
      on the seat, never "could not be read"
  responsible_attorney [READ]  matter_id -> name ("" for none)
  working_notes [READ]      names -> notes{name: [state, text]}. SMD's own. state: the note's sha256, "none", or why it
      was not taken (text "" then). A name has no ".txt".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple, Protocol


class Seat(Protocol):
    """The one door to a client's seat. Real: ``plumbing/seat.py``. In tests: ``fake_seat.FakeSeat``."""

    def call(self, op: str, **args: Any) -> dict[str, Any]: ...


class Op(NamedTuple):
    """One entry point: its arguments (``?`` marks an optional one), whether it may be asked again, and what a good
    answer must hold for the caller to work from it."""

    args: str
    read: bool
    shape: dict[str, type]


READ, ONCE = True, False
OPS: dict[str, Op] = {
    "handover_row": Op("owed_id", READ, {"row": dict}),
    "handover_mail": Op("owed_id", READ, {"request": dict, "thread": list}),
    "answer_thread": Op("request_ref since", READ, {"requester": str, "messages": list}),
    "answer_file": Op("graph_message_id attachment_id dest", READ, {"name": str, "sha256": str, "bytes": int}),
    "handover_matter": Op("owed_id number id task?", ONCE, {"matter_id": str}),
    "handover_answered": Op("owed_id reclaim?", ONCE, {"answered": bool}),
    "handover_stage": Op("owed_id tasks?", ONCE, {"staged": bool}),
    "handover_attach": Op("owed_id attach", READ, {"files": list}),
    "handover_deliver": Op("record", ONCE, {"delivered": bool, "already": bool, "reply": str}),
    "handover_prefer": Op("owed_id quote kind signer about?", ONCE, {"accepted": bool}),
    "cases": Op("words", READ, {"more": bool, "matters": list}),
    "matter_listing": Op("matter_id", READ, {"files": list}),
    "pull_files": Op("matter_id files dest partial?", READ, {"sha256": dict, "created": dict, "failed": dict}),
    "matter_folders": Op("matter_id", READ, {"folders": list, "files": list}),
    "read_sha": Op("matter_id file_id", READ, {"version": str, "folder_id": str, "name": str, "sha256": str}),
    "make_folder": Op("matter_id name parent_id?", ONCE, {"folder_id": str}),
    "send_file": Op("matter_id folder_id folder_name name path", ONCE, {"folder_id": str}),
    "send_version": Op("matter_id file_id version folder_id name path", ONCE, {}),
    "page_readings": Op("sha256 pages", READ, {"pages": dict}),
    "library": Op("kind dest", READ, {"files": list, "kinds": list, "attorneys": list}),
    "firm_files": Op("names", READ, {"files": dict}),
    "responsible_attorney": Op("matter_id", READ, {"name": str}),
    "working_notes": Op("names", READ, {"notes": dict}),
}

# WHAT AN ERROR CODE MEANS. A code in none of these is the seat REFUSING: asking again changes nothing.
#: Nothing was sent: safe to ask again, a write too. Look here BEFORE UNREACHABLE, whose first word one shares.
NOTHING_SENT = frozenset({"seat_unreachable:nothing_placed", "record_not_placed"})
#: The seat cannot be reached now, each perhaps with ``:cause`` after it. A WRITE MAY HAVE HAPPENED.
UNREACHABLE = frozenset(
    {"seat_unreachable", "seat_error", "seat_draining", "connection_error", "broken_pipe_error"}
    | {"connection_refused_error", "connection_reset_error", "connection_aborted_error"}
)
#: The call was cut off by its own clock, or ended there with no answer (no_payload), or this machine failed
#: under it (os_error). A WRITE MAY HAVE HAPPENED, or may still be happening.
CUT_OFF = frozenset({"timeout_expired", "timeout_error", "no_payload", "os_error"})
#: The seat answered, and it is not the time: ask again later, nothing is wrong and nothing is ended.
LATER = frozenset({"seat_turn_open", "matter_unread", "mailbox_unread", "no_mailbox", "no_matter_read"})


def later(code: str) -> bool:
    """Whether to ask again later: no refusal."""
    return code in NOTHING_SENT or code.partition(":")[0] in UNREACHABLE | CUT_OFF | LATER


SEAT_APP = "EIGHT_SEAT_APP"  # the variable that names an agent's seat to its tool, set by agents.py alone

# WHERE THINGS LIE under a row's home, ``~/workrunner/<row>/``. Agents read there and never write there.
REQUEST_DIR = "inputs/request"  # the request email's own files
THREAD_FILES = "thread/files"  # every other message's files
AFTER_CLAIM = "thread/after-claim.json"  # mail that came after the claim, as last read
LISTING = "case-files/listing.json"  # the matter's files, as last listed
CASE_FILES = "case-files/files"  # the ones fetched
PAGES = "pages"  # <file id>/<n>.txt, a file's pages as text
LIBRARY = "library"  # <slot>/base, <slot>/examples, <slot>/others
RULES = "rules.txt"
STAGED = "staged"  # the finished work and its result, held for a check


@dataclass(frozen=True)
class Row:
    """One request, as ``handover_row`` answers it; ``raw`` is the whole row, ``supports`` what the seat does for it."""

    owed_id: str
    request_ref: str
    conversation_id: str
    claimed_at: str
    matter_id: str = ""
    matter_number: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    supports: tuple[str, ...] = ()
