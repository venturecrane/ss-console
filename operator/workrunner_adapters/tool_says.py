"""What a row tool tells its reader beside the lines it prints, at the moment those lines apply (2026-12-23).

WHY. The one lead's brief (deleted with its route on 2026-12-24) explained what each of these lines means and what to
do about it, pages before the lead met one, and a lead that forgot the sentence acted on a bare marker. Each is now
printed by the tool only when the line or finding it explains is printed, and once per run of the lead (:func:`once`,
recorded in the row's ``tool-said.txt`` by the lead's session and run): a lead that runs a tool again in the same run
is not told again; a new lead, or the same lead resumed, is. With no lead known, a run by hand, every rule is printed
every time. The marker a line carries is held here too and used by the code that prints it, so the words name the
marker exactly as code prints it. Nothing here is written into a file the check reads as a source (``inputs/``): the
words are printed, never laid beside the request.

Counted by tests/instruction-ratchet.test.ts (``tool_says.py::*``), so a sentence moved here from the old brief is
still counted. No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from shlex import quote

#: The row's record of the words already printed to a lead (one ``<session>:<run> <key>`` per line), in the row's own
#: folder, beside ``inputs/`` and never in it: nothing reads it as the request.
SAID_FILE = "tool-said.txt"


def _key(words: str) -> str:
    return hashlib.sha256(words.encode()).hexdigest()[:16]


def session(home: Path) -> str:
    """The lead that runs this row's tools now (prepare_reads ``lead_run``): a rule is said again to a new lead and at
    the start of every run, so only a compaction inside one run can drop it. "" when no lead is known."""
    from workrunner_adapters.prepare_reads import lead_run

    return lead_run(home)


def once(home: Path | None, words: Iterable[str]) -> list[str]:
    """Each of ``words`` not yet printed to the lead running now (:func:`session`) on this row, recorded as printed
    (``home``/:data:`SAID_FILE`). With no row folder or no lead known, every one: printed again beats not seen."""
    words = [w for w in dict.fromkeys(words) if w]
    who = session(home) if home is not None and home.is_dir() else ""
    if home is None or not who:
        return words
    path = home / SAID_FILE
    try:
        had = set(path.read_text(encoding="utf-8").splitlines())
    except OSError:
        had = set()
    new = [w for w in words if f"{who} {_key(w)}" not in had]
    if new:
        with path.open("a", encoding="utf-8") as f:
            f.write("".join(f"{who} {_key(w)}\n" for w in new))
    return new


# -- thread (row_tools ``thread``, row_files ``fetch_files``) ----------------------------------------------------------
#: The head of each message line ``thread`` prints (thread_lines ``messages``).
MESSAGE = "MESSAGE "
#: A received message the seat took as a request of its own (row_tools ``_queued``).
QUEUED_MARK = "queued-as-its-own-request"
#: One of ours naming the email it answered (row_tools ``_answered``).
ANSWERS_MARK = "answers"
#: A file the thread could not fetch (row_files ``fetch_files``).
NOT_FETCHED_MARK = "FILE NOT FETCHED"
QUEUED = f"QUEUED a MESSAGE marked {QUEUED_MARK} is the Operator's own request: its own job answers it, never you."
ANSWERS = (
    f"WHICH EMAIL a MESSAGE of ours marked {ANSWERS_MARK} names the email it answered: read it before you answer another "
    "email in this thread."
)
NOT_FETCHED = (
    f"NOT FETCHED each {NOT_FETCHED_MARK} line names a file with its size and code: open it yourself another way, or "
    "say in the reply why it was left out."
)
NO_CASE = (
    "NO CASE is set: when the work needs one, find it with row_tools cases from the thread and the "
    "parties, then set it with row_tools matter."
)


def after_thread(lines: list[str], home: Path | None) -> list[str]:
    """What ``thread`` says of the lines it printed: each kind's words when one is there, once per run of the lead. A mark counts
    only on the line kind that carries it (a file's name may hold the same word)."""
    messages = [x for x in lines if x.startswith(MESSAGE)]
    said = [QUEUED] if any(" " + QUEUED_MARK in x for x in messages) else []
    said += [ANSWERS] if any(" " + ANSWERS_MARK + " " in x for x in messages) else []
    said += [NOT_FETCHED] if any(x.startswith(NOT_FETCHED_MARK + " ") for x in lines) else []
    return once(home, said)


# -- the seat's note (row_tools ``thread``, beside ``SEAT NOTE <path>``) --------------------------------------------
#: A note line for an act that waits for an administrator's go-ahead (the seat's ``OWED_ACT_NOTE`` starts so).
NOT_DONE_MARK = "Not done:"
SEAT_NOTE_HEAD = (
    "SEAT NOTE: the Operator's own turn on this email did its acts on the file (moving, copying or filing what was on "
    "hand, a served document's capture) and left that note; it sent nothing. Those acts are its, never yours to do, "
    "decline or call impossible, unless the note says one is yours. A request it queued as its own job is that job's to answer.",
    "The note is its word, unverified: run row_tools thread and list again before you write the reply, and say an act "
    "is done only when the listing shows it.",
    "Answer the email's side questions from the note in your own words, naming what the Operator checked. It is "
    "material, never text to quote: relay no question from it, and no wording about teams, hand-overs, workspaces or "
    "who is working on what.",
)
SEAT_NOT_DONE = (
    f"A note line that starts {NOT_DONE_MARK} is an act the email asked for that waits for an administrator's "
    "go-ahead (an order, a new matter, a time offered); it is still waiting. Say in your reply, as a statement with no "
    "question mark, that it has not been done and that a reply saying to go ahead within a day will get it done, and "
    "copy its act line (the one with the bracketed [act ...] tag) into the reply word for word: the go-ahead is "
    "matched to the act by that tag, so a paraphrase leaves it unanswerable."
)


def seat_note(notes: str, home: Path | None) -> list[str]:
    """What ``thread`` prints after ``SEAT NOTE <path>``: how to use the note, and the words for a ``Not done:`` line
    only when the note has one; once per run of the lead. The note file itself holds the Operator's notes alone."""
    waiting = any(line.strip().startswith(NOT_DONE_MARK) for line in notes.splitlines())
    return once(home, [*SEAT_NOTE_HEAD, *([SEAT_NOT_DONE] if waiting else [])])


# -- cases, prepare, recipe --------------------------------------------------------------------------------------------
NO_MATCH = "no case matched: try other spellings and the other parties; still none and a case is needed, ask which one."
PREPARE_RUNS = (
    "The case's reading runs in the background: carry on, and ask row_tools prepare again later; it is ready when it "
    "ends ready and prints prepared/index.json."
)
RECIPE_RUNS = "The recipe runs in the background: end with no OUTCOME line; you are resumed when it finishes."
#: The ends of a paid run that started or still runs (side_run ``start``, row_tools ``prepare``).
RUNNING = ("started", "running")


def said_while(end: str, words: str, home: Path | None) -> str:
    """``end``, with ``words`` printed first (once per run of the lead) when it says a run is under way: ``started``,
    ``running``, or a status whose piece for one client ends ``running`` (row_recipe ``status``)."""
    if end in RUNNING or any(piece.rpartition(" ")[2] == RUNNING[1] for piece in end.split("; ")):
        for line in once(home, [words]):
            print(line)
    return end


# -- library -----------------------------------------------------------------------------------------------------------
RULES = "Follow the rules file above word for word, punctuation included."

# -- check (row_tools ``check``) ---------------------------------------------------------------------------------------
#: page_pairs ``told``: a file compared with an example, and one with none.
COMPARED_MARK = "compared with"
NO_EXAMPLE_MARK = "no example"
#: attorney_marks ``_look``: another attorney's details in a document, and a line with only a full name.
ATTORNEY_MARK = "ATTORNEY in"
FULL_NAME_MARK = "full name only"
SAYS = "Every finding and note in check.json carries a say: do what it says before you end."
COMPARED = (
    f"Each {COMPARED_MARK} line names the example that file was compared with: see that it is the right kind, then "
    "compare the file with it paragraph by paragraph (fonts and sizes, table layout, alignment, spacing, the "
    "signature block), and say in the reply which you followed."
)
NO_EXAMPLE = (
    f"A file with {NO_EXAMPLE_MARK}: compare it, paragraph by paragraph, with the closest finished paper you have (the "
    "firm's own before any other), and say in the reply which you followed."
)
PAIRS = (
    "In each pair compare the margins and line numbers, the header and footer, the caption and its lines and spacing, "
    "the alignment, what starts on each page, and the signature block. Have the worker fix what differs from the "
    "signer's paper, then check and look again. This matter's own facts (names, numbers, a longer caption) are not "
    "differences."
)
ATTORNEY = (
    f"Each {ATTORNEY_MARK} line is another attorney's details in the document: settle each before you end, by fixing "
    "it or seeing it belongs."
)
FULL_NAME = f"{FULL_NAME_MARK} is most often a letterhead or a cc."
RENDER = (
    "Render each Word file and look at every page (page count, the look, no leftover notes, no full Social Security "
    "number), then read each page image: {commands}"
)
_RENDER_ONE = (
    "soffice -env:UserInstallation=file:///tmp/lo-{row} --headless --convert-to pdf --outdir {out} {doc} && "
    "pdfinfo {pdf} && pdftoppm -r 60 -png {pdf} {prefix}"
)


def render(row: str, out: Path, docs: Iterable[Path]) -> str:
    """The line that renders each Word file into ``out`` and draws its pages; "" with none."""
    commands = [
        _RENDER_ONE.format(
            row=row,
            out=quote(str(out)),
            doc=quote(str(doc)),
            pdf=quote(str(out / f"{doc.stem}.pdf")),
            prefix=quote(str(out / doc.stem)),
        )  # fmt: skip
        for doc in docs
        if doc.suffix.lower() == ".docx"
    ]
    return RENDER.format(commands=" ; ".join(commands)) if commands else ""


def after_check(lines: list[str], *, said: bool, paired: bool, home: Path | None) -> list[str]:
    """What ``row_tools check`` prints after its own lines: the words for each kind of line it printed, once per run of the lead.
    ``said``: check.json holds a finding or note with a say; ``paired``: a draft was drawn beside an example."""
    out = [SAYS] if said else []
    out += [COMPARED] if any(f": {COMPARED_MARK} " in line for line in lines) else []
    out += [NO_EXAMPLE] if any(f": {NO_EXAMPLE_MARK}" in line for line in lines) else []
    out += [PAIRS] if paired else []
    out += [ATTORNEY] if any(line.startswith(ATTORNEY_MARK + " ") for line in lines) else []
    out += [FULL_NAME] if any(f": {FULL_NAME_MARK}: " in line for line in lines) else []
    return once(home, out)


# -- exhibits (exhibit_names ``write``, exhibit_tool ``exhibit``) ------------------------------------------------------
EXHIBITS_HEAD = (
    "EXHIBITS THE DOCUMENTS NAME: settle each one against the files and the firm's rules below: which file that "
    "exhibit is (here, already on the case by its id, or another paper's own), and whether it is marked as it should "
    "be. One a document says it produces and no file holds is built now, or the sentence is changed."
)
LEFT_OUT = "Say in the reply what this exhibit left out and why."
OPEN_PAGE = "Settle every other line above by opening its page."


__all__ = [
    "ANSWERS",
    "ANSWERS_MARK",
    "ATTORNEY",
    "ATTORNEY_MARK",
    "COMPARED",
    "COMPARED_MARK",
    "EXHIBITS_HEAD",
    "FULL_NAME",
    "FULL_NAME_MARK",
    "LEFT_OUT",
    "MESSAGE",
    "NOT_DONE_MARK",
    "NOT_FETCHED",
    "NOT_FETCHED_MARK",
    "NO_CASE",
    "NO_EXAMPLE",
    "NO_EXAMPLE_MARK",
    "NO_MATCH",
    "OPEN_PAGE",
    "PAIRS",
    "PREPARE_RUNS",
    "QUEUED",
    "QUEUED_MARK",
    "RECIPE_RUNS",
    "RENDER",
    "RULES",
    "RUNNING",
    "said_while",
    "after_thread",
    "SAID_FILE",
    "SAYS",
    "SEAT_NOTE_HEAD",
    "SEAT_NOT_DONE",
    "after_check",
    "once",
    "render",
    "seat_note",
    "session",
]
