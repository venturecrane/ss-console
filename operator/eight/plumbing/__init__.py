"""The contract of the plumbing: every call the eight components make to a client's seat, and the shapes they share.

Call shapes only, no logic. The code behind them is in this folder's other modules (README.md names each); the
recording fake every test uses is ``eight/tests/plumbing/fake_seat.py``.

THE ONE DOOR. Everything goes through ``Seat.call(op, **args)``. It answers a dict, always with ``ok``; when not ok,
``error`` is a code. It does not raise for a seat out of reach. Paths in ``args`` are on the workspace's own disk.

READ    may be asked again (3 tries; a restarting seat is waited out about 5 minutes).
ONCE    asked once, never again by itself. For a write, a lost answer is NOT "nothing happened": look first.
"Held"  where the once-only guarantee lives: on the seat, on the workspace (our receipts), or both.

THE REQUEST (op, arguments [optional], what a good answer holds, held)
  handover_row [READ]       owed_id -> row, supports. The first read is the claim, made once. Seat.
      row: id kind reason refusal_code request_ref document_class matter_number matter_id inferred_matter_id
      inferred_matter_number deadline_at request_graph_id conversation_id claimed_at envelope delivered seat_turn_open
      refuses: already_delivered (closed), not_the_workspaces (ended or gone to SMD), no_such_row, bad_id
  handover_mail [READ]      owed_id -> request, thread. The conversation up to the claim. Each message:
      graph_message_id internet_message_id sender received_at ours subject text, and attachments (attachment_id name
      content_type size inline) with attachments_skipped (name type), or attachments_unread
  answer_thread [READ]      request_ref since -> requester, messages, [sent]. Mail after ``since`` (use claimed_at):
      messages are received mail only, each with ``queued``. ``sent`` ABSENT means Sent Items was not read.
  answer_file [READ]        graph_message_id attachment_id dest -> name sha256 bytes. The file is written whole to dest
  handover_answered [ONCE]  owed_id [reclaim] -> answered; with reclaim -> claimed_at. A read; with reclaim a write
      that moves the claim to now, every time. Seat. A second reply after a reclaim is refused: use handover_end.
  handover_matter [ONCE]    owed_id number id -> set matter_id. The seat checks number against id; the same pair again
      is harmless. Seat. Refuses: staged, matter_mismatch, matter_not_found, no_matter_read, operator_matter
  handover_stage [ONCE]     owed_id -> staged staged_at deadline_at. Set once, the deadline moves once; again answers
      staged false. Seat. No matter may be set after it.

THE CLIENT'S SYSTEM, READ
  cases [READ]              words (1-120 characters) -> more, matters (number id title caption status)
  matter_listing [READ]     matter_id -> files (id name ext size folderId updated modified created folder). No hash.
      name is WITHOUT the extension: name + ext is what a save, read_sha and file_meta call it. A few rows carry it
      in both (jobs.filing.full_name). folder: whole path. A file just saved can be missing for minutes.
  matter_folders [READ]     matter_id -> folders (id name parentId path), files (folderId created). path: from the top,
      "/Work/Sent"; parentId null at the top
  pull_files [READ]         matter_id files{id: name} dest [partial] -> sha256{id}, created{id}, failed{id: why}
  read_sha [READ]           matter_id file_id -> sha256 folder_id name. Refuses: not_readable
  page_readings [READ]      sha256 pages (400 at most) -> pages{"n": text or null}. Refuses: no_reader
  attorney_of [READ]        email -> attorney ("" for nobody). Refuses: roster_missing, roster_unusable

THE FIRM'S LIBRARY AND RULES, READ RAW. NEW SHAPES: today's ops of this part also choose and lay out; that is
library.py's work, alone in asking for these.
  library [READ]            kind dest -> files (role "base" or "examples", attorney set_type file_id sha256
      accepted_at), kinds, attorneys. In the order accepted. attorney is the folded name ("avery quill"), null for the
      firm's own. Each file's bytes are written to dest/<sha256>.docx. kind "" -> files []; kinds and attorneys are
      always the whole library's. No library folder on the seat is an empty library; a folder
      without a readable accepted.json refuses library_unreadable
  firm_files [READ]         names -> files{name: text or null}. Names are paths under /var/lib/smd-config; null: not
      on the seat, never "could not be read"
  responsible_attorney [READ]  matter_id -> name ("" for none)
  working_notes [READ]      names -> notes{name: [state, text]}. SMD's own. state: the note's sha256, "none", or why it
      was not taken (text "" then). A name has no ".txt".

SAVING. upload.py's own save_new and save_version are what a save is; these are the single sends they are made of, and
no other module asks for one. NEW NAMES: today they are scripts inside seat_upload.py.
  make_folder [ONCE]        matter_id name [parent_id] -> folder_id. Not keyed: twice is two folders. Workspace only.
      no_folder: it may have been made all the same; never ask again.
  file_meta [READ]          matter_id file_id -> version folder_id name deleted. A file the matter does not hold is a
      good answer: deleted true, the rest "". no_payload is the read failing, never "gone".
  send_file [ONCE]          matter_id folder_id folder_name name path -> folder_id. No file id: read the folder back.
      NOT KEYED ANYWHERE: asked twice it may leave two files. Held on the workspace only, by the receipt.
      This and begin_file refuse no_folder when folder_id is "": settle the folder first.
  send_version [ONCE]       matter_id file_id version folder_id name path -> (ok). Compared on the seat, then sent.
      version_refused: its version, folder or name moved. A version can show minutes later: read again, never resend.
  begin_file [ONCE]         matter_id folder_id folder_name name sha256 -> folder_id file_id url write. The empty file
      exists from here: record file_id and write before the bytes go. Again is a second file. Workspace only.
      Its answer lost: never begun again; SMD is told (begin_not_seen) unless its empty file is seen. folder_name goes
      in the call and is not used.
  begin_version [ONCE]      matter_id file_id version folder_id name sha256 -> url write
  put_bytes [ONCE]          url path -> (ok). From the workspace straight to the store, never through the seat. The
      url is a credential: memory only. upload_refused: nothing stored. upload_failed: it may have landed.
  end_upload [ONCE]         write error (null when the bytes read back) -> (ok). The seat's own record of the upload.

THE ENDING
  handover_deliver [ONCE]   record -> delivered already reply. Closes the row once and replies once, both on the seat:
      safe to ask again with the SAME record, and the first text recorded is the one sent.
      record: owed_id form files (file_id name bytes sha256 [revises]) [answer message answered_by], and any block a
      ready-made run returned, under the name its settings give. The seat takes one such block, for one lane's
      documents; missing or malformed it refuses, AFTER the files were saved. It drops any other key unsaid.
      forms: new_document or revision (with files), answer (no files); QUIET_FORMS send nothing: already_answered
      (with answered_by) and nothing_asked, reply "none". Never quiet once something was saved: WORKSPACE ONLY.
      reply: sent and already_sent are done; none is quiet; failed and unknown are asked again; refused and not_owed
      are not sent, on any later try either. unproven_on_matter: a named file is not there at its sha256, or its
      bytes could not be fetched in two minutes, AND THE ROW HAS BEEN ENDED.
      others: no_matter_read, seat_turn_open (ask later), unworded, empty_message, message_has_ssn, unproven_filing,
      not_answered, record_not_placed
  handover_end [ONCE]       owed_id code (one of END_CODES) -> ended. NOT closed: the row goes back to SMD, and later
      reads answer not_the_workspaces. Seat. ok with ended false is one of two: the row was closed, not ours any
      more or never there, or the page to SMD did not land and the row is STILL OURS, to be ended again.
      handover_row tells which.
  handover_prefer [ONCE]    owed_id quote kind signer [about] -> accepted already_recorded proposal_id run_id. After
      the reply. The seat checks the words are the signer's own and keeps one sentence once. Seat.

VERIFIED against the code on 2026-12-24 by reading it, never by a call to a seat (names and arguments also by
``test_contract.py``, against today's door).
NOT VERIFIED:
  * what the client's system does with a second folder of one name (operator/workrunner_adapters/matter_folders.py:196
    posts one with no key; that it makes a second is inferred)
  * whether a file begun and never sent shows in matter_listing (connectors/smokeball/smokeball_connector/uploads.py:42;
    the fake lists none unless told to)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple, Protocol


class Seat(Protocol):
    """The one door to a client's seat. Real: ``plumbing/seat.py``. In tests: ``fake_seat.FakeSeat``."""

    def call(self, op: str, **args: Any) -> dict[str, Any]: ...


class Op(NamedTuple):
    """One entry point: its arguments (``?`` marks an optional one) and whether it may be asked again."""

    args: str
    read: bool


READ, ONCE = True, False
OPS: dict[str, Op] = {
    "handover_row": Op("owed_id", READ),
    "handover_mail": Op("owed_id", READ),
    "answer_thread": Op("request_ref since", READ),
    "answer_file": Op("graph_message_id attachment_id dest", READ),
    "handover_answered": Op("owed_id reclaim?", ONCE),
    "handover_matter": Op("owed_id number id", ONCE),
    "handover_stage": Op("owed_id", ONCE),
    "cases": Op("words", READ),
    "matter_listing": Op("matter_id", READ),
    "matter_folders": Op("matter_id", READ),
    "pull_files": Op("matter_id files dest partial?", READ),
    "read_sha": Op("matter_id file_id", READ),
    "page_readings": Op("sha256 pages", READ),
    "attorney_of": Op("email", READ),
    "library": Op("kind dest", READ),
    "firm_files": Op("names", READ),
    "responsible_attorney": Op("matter_id", READ),
    "working_notes": Op("names", READ),
    "make_folder": Op("matter_id name parent_id?", ONCE),
    "file_meta": Op("matter_id file_id", READ),
    "send_file": Op("matter_id folder_id folder_name name path", ONCE),
    "send_version": Op("matter_id file_id version folder_id name path", ONCE),
    "begin_file": Op("matter_id folder_id folder_name name sha256", ONCE),
    "begin_version": Op("matter_id file_id version folder_id name sha256", ONCE),
    "put_bytes": Op("url path", ONCE),
    "end_upload": Op("write error", ONCE),
    "handover_deliver": Op("record", ONCE),
    "handover_end": Op("owed_id code", ONCE),
    "handover_prefer": Op("owed_id quote kind signer about?", ONCE),
}
#: The single sends upload.py is made of: no other module asks for one.
SENDS = frozenset("file_meta send_file send_version begin_file begin_version put_bytes end_upload".split())
#: The raw reads library.py is made of: no other module asks for one.
RAW_READS = frozenset({"library", "firm_files", "responsible_attorney", "working_notes"})

# WHAT AN ERROR CODE MEANS. A code in none of these is the seat REFUSING: asking again changes nothing.
#: Nothing was sent: safe to ask again, a write too. Look here BEFORE UNREACHABLE, whose first word one shares.
NOTHING_SENT = frozenset({"seat_unreachable:nothing_placed", "record_not_placed", "spool_failed"})
#: The seat cannot be reached now, each perhaps with ``:cause`` after it. A WRITE MAY HAVE HAPPENED.
UNREACHABLE = frozenset(
    {"seat_unreachable", "seat_error", "seat_draining", "connection_error", "broken_pipe_error"}
    | {"connection_refused_error", "connection_reset_error", "connection_aborted_error"}
)
#: The call was cut off by its own clock, or ended there with no answer (no_payload), or this machine failed
#: under it (os_error). A WRITE MAY HAVE HAPPENED, or may still be happening.
CUT_OFF = frozenset({"timeout_expired", "timeout_error", "no_payload", "os_error"})
#: The seat answered, and it is not the time: ask again later, nothing is wrong and nothing is ended.
LATER = frozenset(
    {"seat_turn_open", "upload_pending", "matter_unread", "mailbox_unread", "no_mailbox", "no_matter_read"}
)
#: A save that went out and is not seen yet: read again, never send again.
NOT_SEEN_YET = frozenset({"not_read_back", "upload_pending"})

QUIET_FORMS = frozenset({"already_answered", "nothing_asked"})
FORMS = frozenset({"new_document", "revision", "answer"}) | QUIET_FORMS
REPLY_DONE = frozenset({"sent", "already_sent"})
#: What a row may be ended with (the seat's list; its own "deadline" is the seat's alone).
END_CODES = frozenset(
    "not_clear_what_is_asked matter_not_settled needs_firm_input no_library_example outside_the_file "
    "legal_judgment_needed inputs_unreadable change_not_proven check_blocked answer_not_found cost_limit "
    "work_not_finished".split()
)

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
SAVES = "saves"  # NEW: one receipt a file, <key>.json, written before its send
BEGUN = "saves/begun"  # NEW: <key>.json, a large file's begin
REPLY = "saves/reply.json"  # NEW: the deliver record, written before it is sent
#: The old code's receipts. A row that has this folder is NEVER saved by the new code.
OLD_RECEIPTS = "finish"


@dataclass(frozen=True)
class Row:
    """One request, as ``handover_row`` answers it; ``raw`` is the whole row."""

    owed_id: str
    request_ref: str
    conversation_id: str
    claimed_at: str
    matter_id: str = ""
    matter_number: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class File:
    """One finished file to save: new into ``folder_id``, or a version of ``revises`` as it was at ``base_sha256``."""

    key: str  # its own name among this row's files, the same on every try
    name: str
    path: str
    sha256: str
    size: int
    folder_id: str = ""
    revises: str = ""
    base_sha256: str = ""


@dataclass(frozen=True)
class Receipt:
    """What the workspace knows of one save. ``sending`` is on disk BEFORE the send; found on a later try it means
    the file may be there: look by folder, name and sha256, and never send it again on its name alone."""

    key: str
    state: str  # SENDING, then SAVED once read back
    matter_id: str
    folder_id: str
    name: str
    sha256: str
    size: int
    at: str  # when it was written, UTC
    file_id: str = ""  # known from the start for a version, else from the read-back


SENDING, SAVED = "sending", "saved"
