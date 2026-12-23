"""What a row tool tells the lead beside the lines it prints, at the moment those lines apply (2026-12-23).

WHY. The lead's brief (ops-machine/finisher/lead-brief.md) explained what each of these lines means and what to do
about it, pages before the lead met one, and a lead that forgot the sentence acted on a bare marker. Each is now
printed by the tool, once per run, only when the line it explains is printed. The marker a line carries is held here
too and used by the code that prints it, so the words name the marker exactly as code prints it.

Counted by tests/instruction-ratchet.test.ts (``tool_says.py::*``), so a sentence moved here from the brief is still
counted. No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from shlex import quote

# -- thread (row_tools ``thread``, row_files ``fetch_files``) ----------------------------------------------------------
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
    "NO CASE this request has none set: when its work needs one, find it with row_tools cases from the thread and the "
    "parties, then set it with row_tools matter."
)


def after_thread(lines: list[str]) -> list[str]:
    """What ``thread`` says of the lines it printed: each kind's words once, and only when one is there."""
    marks = [(QUEUED, " " + QUEUED_MARK), (ANSWERS, " " + ANSWERS_MARK), (NOT_FETCHED, NOT_FETCHED_MARK + " ")]
    return [words for words, mark in marks if any(mark in x for x in lines)]


#: The line after ``SEAT NOTE <path>``: what to do with the note is at the head of that file (:func:`seat_note`).
SEAT_NOTE_READ = "read that note before you write the reply; how to use it is at its top."

# -- the seat's note (handover_job ``write_seat_notes``) ---------------------------------------------------------------
#: Where code's words end and the Operator's note begins in ``seat-note.txt``.
NOTE_STARTS = "---- the Operator's note ----"
#: A note line for an act that waits for an administrator's go-ahead (the seat's ``OWED_ACT_NOTE`` starts so).
NOT_DONE_MARK = "Not done:"
SEAT_NOTE_HEAD = (
    f"HOW TO USE THIS NOTE (code's words; the Operator's note is below {NOTE_STARTS}):",
    "- The Operator's own turn on this email did its acts on the file (moving, copying or filing what was on hand, a "
    "served document's capture) and left this note; it sent nothing. Those acts are its, never yours to do, decline "
    "or call impossible. A request it queued as its own job is that job's to answer.",
    "- The note is its word, unverified: run row_tools thread and list again before you write the reply, and say an "
    "act is done only when the listing shows it.",
    "- Answer the email's side questions from it in your own words, naming what the Operator checked (\"the April "
    'letter is in Correspondence"). It is material, never text to quote: relay no question from it, and no wording '
    "about teams, hand-overs, workspaces or who is working on what.",
)
SEAT_NOT_DONE = (
    f"- A note line that starts {NOT_DONE_MARK} is an act the email asked for that waits for an administrator's "
    "go-ahead (an order, a new matter, a time offered); it is still waiting. Say in your reply, as a statement with no "
    "question mark, that it has not been done and that a reply saying to go ahead within a day will get it done, and "
    "copy its act line (the one with the bracketed [act ...] tag) into the reply word for word: the go-ahead is "
    "matched to the act by that tag, so a paraphrase leaves it unanswerable."
)


def seat_note(notes: str) -> str:
    """``seat-note.txt`` as laid out: code's words for using it, then the Operator's notes as the seat gave them. The
    words for a ``Not done:`` line only when one of the notes has one."""
    waiting = any(line.strip().startswith(NOT_DONE_MARK) for line in notes.splitlines())
    head = [*SEAT_NOTE_HEAD, *([SEAT_NOT_DONE] if waiting else [])]
    return "\n".join([*head, "", NOTE_STARTS, "", notes.strip()]) + "\n"


# -- cases, prepare, recipe --------------------------------------------------------------------------------------------
NO_MATCH = "no case matched: try other spellings and the other parties; still none and a case is needed, ask which one."
PREPARE_RUNS = (
    "The case's reading runs in the background: carry on, and ask row_tools prepare again later; it is ready when it "
    "ends ready and prints prepared/index.json."
)
RECIPE_RUNS = "The recipe runs in the background: end with no OUTCOME line; you are resumed when it finishes."
#: The ends of a paid run that started or still runs (side_run ``start``, row_tools ``prepare``).
RUNNING = ("started", "running")


def said_while(end: str, words: str) -> str:
    """``end``, with ``words`` printed first when it says the run is under way (``started``, ``running``)."""
    if end in RUNNING:
        print(words)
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


def after_check(lines: list[str], *, said: bool, paired: bool) -> list[str]:
    """What ``row_tools check`` prints after its own lines: the words for each kind of line it printed, once.
    ``said``: check.json holds a finding or note; ``paired``: a draft was drawn beside an example."""
    out = [SAYS] if said else []
    out += [COMPARED] if any(f": {COMPARED_MARK} " in line for line in lines) else []
    out += [NO_EXAMPLE] if any(f": {NO_EXAMPLE_MARK}" in line for line in lines) else []
    out += [PAIRS] if paired else []
    out += [ATTORNEY] if any(line.startswith(ATTORNEY_MARK + " ") for line in lines) else []
    out += [FULL_NAME] if any(f": {FULL_NAME_MARK}: " in line for line in lines) else []
    return out


# -- exhibits (exhibit_names ``write``, exhibit_tool ``exhibit``) ------------------------------------------------------
#: What marks the exhibits of every paper but a production. Printed by every build and in every ``exhibits.txt``,
#: whether or not the firm set its letters.
OTHER_PAPERS = (
    "ANY OTHER PAPER: the firm's letters, where it set them, are not its rule. Mark its exhibits (letters or numbers, "
    "one a source or grouped) as the signer's own finished papers of that kind mark theirs: the library's examples of "
    "the kind, laid in the row's library folder (the firm's example where the signer has none); read those before you "
    "mark one."
)
EXHIBITS_HEAD = (
    "EXHIBITS THE DOCUMENTS NAME: settle each one against the files and the firm's rules below: which file that "
    "exhibit is (here, already on the case by its id, or another paper's own), and whether it is marked as it should "
    "be. One a document says it produces and no file holds is built now, or the sentence is changed."
)
BILL_MARK = "BILL NOT IN EXHIBIT"
BILLS = f"Each {BILL_MARK} line: add that bill to a bills exhibit, or say in the reply why it was left out."
LEFT_OUT = "Say in the reply what was left out of this exhibit and why."
OPEN_PAGE = "Settle every other line above by opening its page."


__all__ = [
    "ANSWERS",
    "ANSWERS_MARK",
    "ATTORNEY",
    "ATTORNEY_MARK",
    "BILLS",
    "BILL_MARK",
    "COMPARED",
    "COMPARED_MARK",
    "EXHIBITS_HEAD",
    "FULL_NAME",
    "FULL_NAME_MARK",
    "LEFT_OUT",
    "NOTE_STARTS",
    "NOT_DONE_MARK",
    "NOT_FETCHED",
    "NOT_FETCHED_MARK",
    "NO_CASE",
    "NO_EXAMPLE",
    "NO_EXAMPLE_MARK",
    "NO_MATCH",
    "OPEN_PAGE",
    "OTHER_PAPERS",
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
    "SAYS",
    "SEAT_NOTE_HEAD",
    "SEAT_NOTE_READ",
    "SEAT_NOT_DONE",
    "after_check",
    "render",
    "seat_note",
]
