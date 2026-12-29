"""What a reader of the check and the row tools is told about each code: one home for those words (2026-12-23).

WHY. The one lead's brief explained most codes up front, pages before the lead met one, and a lead that forgot the
sentence acted on a bare code. So every refusal and note says what it means and what to do next at the moment it is
given. The brief and the lead's route were deleted on 2026-12-24; "the lead" here is whoever runs the tools by hand.

BY CONSTRUCTION. result_check gives every finding and note in check.json its ``say`` through :func:`said`, and
row_tools prints :func:`row_line` before a verb's last line when the verb did not end well. A ``say`` written beside
its code (a check's own SAY constant, often with the finding's own place in it) is kept as it is; this file holds
the words for every code that has none. A code with no words here raises under tests (``PYTEST_CURRENT_TEST``), so
a bare code cannot ship through any tested path; in production it gets :data:`GENERIC`, so a live check never
crashes for want of words.

``{what}`` in a say is the finding's own ``what``. No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import os
import re
from typing import Any

from workrunner_adapters import matter_copies, matter_folders
from workrunner_adapters.lead_says_rows import AGAIN as _AGAIN
from workrunner_adapters.lead_says_rows import NEVER_DRAFTED, ROW_BY_VERB, ROW_SAYS, TRANSPORT
from workrunner_adapters.seat_errors import transport_codes

#: The production words for a finding's code with none: never a crash for want of words.
GENERIC = (
    "{code}: no words are held for this code. Change nothing to get past it and do not guess. Name the code in your "
    "final message, end with your OUTCOME, and code checks again before filing."
)
#: The production words for a row tool's end with none: it is printed after its code, so it does not repeat it.
ROW_GENERIC = (
    "no words are held for this end. Change nothing to get past it and do not guess: name it in your final message, "
    "never in the reply, and end with your OUTCOME; code checks again before filing."
)
#: What a code is: lower-case words joined by ``_``, ``:`` or ``-`` (a verb's end such as ``refused:over_cap``).
CODE = re.compile(r"[a-z_][a-z0-9_:-]*")  # a private type's code starts with _ (seat_errors ``type_code``)
#: A fresh check of every fact, wherever a say asks for one (the brief no longer says it: test_lead_says_closed).
FRESH = (
    "have a fresh reader who wrote none of it check every fact against the pages it cites, with errors planted in a "
    "copy to prove it catches them,"
)

SAYS: dict[str, str] = {
    # -- the result itself ---------------------------------------------------------------------------------------
    "form_unknown": 'result.json "form" must be "new_document", "revision" or "answer": set it and check again.',
    "answer_files_nothing": 'An "answer" files nothing: take the files out of result.json, or make it a new_document '
    "or a revision.",
    "no_case_set_it_first_with_row_tools_matter": "This request has no case, and a file is filed only on one: find it "
    "with row_tools `cases`, set it with row_tools `matter`, then check again.",
    "result_file_unreadable": "A file result.json names could not be read: give each file's path as it is on disk, "
    "then check again.",
    "ambiguous_revise_target": "Two live files fit the file this revises: name the one you mean by its file_id.",
    "revise_base_not_fetched": "A revision is built on the live copy: row_tools `fetch` the file it revises first, "
    "then build the revision on that copy and check again.",
    "base_not_live": "The file you built this revision on has changed on the case since: row_tools `fetch` it again "
    "and build the revision on the copy as it is now.",
    "check_crashed": "The check itself did not run, so nothing is filed from it. Leave the document as it is and run "
    "row_tools `check` again. If it fails again, say so in your final message and end READY TO FILE: code checks "
    "again before filing.",
    "check_unavailable": "The check itself did not run, so nothing is filed from it. Leave the document as it is and "
    "run row_tools `check` again. If it fails again, say so in your final message and end READY TO FILE: code checks "
    "again before filing.",
    "check_failed": "A part of the check failed on this file: check again; if it fails again, say so in your final "
    "message.",
    # -- the Word file -------------------------------------------------------------------------------------------
    "not_a_word_file": "This .docx does not open as a Word file: save it again as a Word document and check again.",
    "markup_in_text": "Word's own markup is in this document's visible words: the file's XML was written as text. "
    "Write the words as words and check again.",
    "internal_id_in_text": "One of our own ids is in this document's words: take it out and check again.",
    "internal_mark_in_file": "A mark of ours is left in this file: take it out and check again.",
    "cut_page_differs": "A page of this cut differs from its source: build it again from the source file.",
    "wrong_matter": "This file is going to another case than this request's: file it only on this request's case.",
    "file_not_handed_over": "This revises a file the request was not handed: revise only a file of this case you "
    "fetched.",
    "ssn_in_file": "A full Social Security number is in this file. In a Word file it is refused: take it out or "
    "mask it. In a PDF, sheet or text file you file as it is, judge whether the firm keeps it there.",
    "ssn_in_message": "Your message holds a full Social Security number: take it out.",
    "format_differs": "Fix each difference from the firm's example, or say why it stands.",
    # -- every value from a source ---------------------------------------------------------------------------
    "date_not_cited": "A date in this paragraph is in no source of yours: cite in claims the page that prints it, "
    "correct it to the page, or take it out.",
    "amount_not_cited": "A dollar amount in this paragraph is in no source of yours: cite in claims or bills the page "
    "that prints it, declare it in sums if it is worked out from bills, or take it out.",
    "name_not_cited": "A name in this paragraph is in no matter source: see that it belongs here (a name the firm's "
    "papers carry is fine); never one left from another matter.",
    "number_not_cited": "A number in this paragraph is in no matter source: see that it belongs here; never one left "
    "from another matter.",
    "only_in_example": "This value is in the firm's examples or base but in no matter source: see that it is the "
    "firm's own wording, not another matter's detail left from the example.",
    "answer_not_cited": "A value in this answer is in no source of yours: cite the page that prints it in claims, or "
    "take it out.",
    "date_written_unchecked": "The firm's time zone is not known, so the date this document is written was not "
    "checked: see that it is today's date where the firm is.",
    "base_text_removed": "This revision drops a paragraph of the live file the request does not name: put it back "
    "unless the attorney asked for it to go.",
    "total_not_codes": "The letter's total is not code's total of the bills: state the total code gives from the "
    "bills you listed.",
    "walled_text": "Words from a walled document are in this letter: take them out; a walled document is never quoted.",
    # -- claims and bills ------------------------------------------------------------------------------------
    "quote_not_on_page": "This claim's quote is not on the page it cites: copy the quote exactly from that page, or "
    "cite the page that prints it.",
    "quote_unchecked": "No saved reading of this page was had, so the quote was not checked against it: see that the "
    "page prints it.",
    "value_not_in_quote": "This claim's value is not in its quote: quote the words on the page that state it.",
    "cite_walled": "This claim cites a walled document: cite a page of a document the wall kept, or take the claim "
    "out.",
    "cite_not_in_index": "This claim cites a page its file does not have: cite the file and page that print it.",
    "claim_malformed": 'A claim needs "text", "file", "page" and "quote" (or "url" and "quote" for the law): fix it.',
    "claims_malformed": 'result.json "claims" must be a list of claims: fix it.',
    "bill_malformed": 'A bill needs "amount", "file", "page" and "quote": fix it.',
    "bills_malformed": 'result.json "bills" must be a list of bills: fix it.',
    "sums_malformed": 'result.json "sums" must be a list of sums: fix it.',
    "bill_duplicate": "This bill is listed more times than its page prints it: list each charge once.",
    "law_not_fetched": "The law page this claim cites could not be read: cite the official government page's url, "
    "or take the figure out.",
    # -- whose pages -------------------------------------------------------------------------------------------
    "page_not_read": "This page of the PDF has no text and no saved reading (a scan or a photo): open it and save your "
    "reading, one line for a photo, under the case file the page came from (row_tools `save` <row> <file id> <that "
    "file's page> <reading file>), then build again: kept there, it holds through every later build. Give the PDF's "
    "path in place of the file id only for a page of a PDF you made yourself from no case file; made again, it is read "
    "again.",
    "other_persons_page": "This page is labelled with another person's name, not the client's: take it out of the file "
    "(build it again without it). A person the client card lacks whose pages are the client's (a decedent) is named "
    "on the entry as its patient_of_record.",
    "other_birth_date_page": "This page prints a birth date that is none of the client's: take it out, or save a "
    "reading of it (row_tools `save`) that names the client or the patient of record.",
    "follows_other_persons_page": "This page follows another person's page and names no one: take it out, or save a "
    "reading of it (row_tools `save`) that names the client or the patient of record.",
    "client_identity_unread": "The client's names could not be read, so whose pages this file holds is not known: run "
    "row_tools `list` again, then check again.",
    "pdf_does_not_open": "This PDF does not open: build it again.",
    "patient_of_record": "You named this person as the patient of record: your reply names them in full and says why.",
    "patient_of_record_needs_a_full_name_and_why": "patient_of_record on this file's result entry needs the person's "
    'full "name" and a "why": put the same patient_of_record you gave row_tools `exhibit` on the result entry, and '
    "name the person and why in the reply.",
    "patient_of_record_not_in_reply": "Your reply does not name the patient of record of this file: name the person "
    "in full and say why their pages are the client's.",
    # -- the reply -----------------------------------------------------------------------------------------------
    "reply_misses_file": "Your message does not name this file: name every file filed and where it is filed. Your "
    "message replaces the Operator's own sentence saying what was filed.",
    # -- a revision ----------------------------------------------------------------------------------------------
    "conform_nothing_restyled": "Nothing in this revision differs from the live file: make the change the request "
    "asks for, or answer without filing.",
    # -- the facts read --------------------------------------------------------------------------------------------
    "fact_differs_from_page": "A fact in this paragraph is not what the page it rests on prints: the page gives the "
    "same fact with another value or in another role. Correct it to what the page prints, cite in claims the page "
    "that does state it, or take it out; never argue it in the reply. Then "
    f"{FRESH} before you check again.",
    "facts_not_verified": "The document's facts could not be read against their pages now. This is not yours: leave "
    "the document as it is and end READY TO FILE; code reads it again before filing.",
    "checker_partial": "The checker read too little of this document against the matter file (at: sections read, "
    f"sections in all): {FRESH} before the reply says they are right.",
    "checker_unasked": "Some sentences of this document were not asked of the checker (at: asked, in all): "
    f"{FRESH} before the reply says they are right.",
    "checker_catch_rate": "Planted errors (at: caught, planted, false-flags, sentences; unread=no-room); twice-missed, unrefused: held.",
    "verify_unreached": "The facts could not be read against their pages in time, so the document is filed unread: "
    f"{FRESH} before the reply says they are right.",
    "verify_crashed": "The facts read failed, so the document's facts are unchecked: "
    f"{FRESH} before the reply says they are right.",
    "verify_over_cap": "The facts read did not fit its spending limit, so the document's facts are unchecked: "
    f"{FRESH} before the reply says they are right.",
    "verify_control_missed": "The facts reading was not trusted, so the document's facts are unchecked: "
    f"{FRESH} before the reply says they are right.",
    "facts_unsupported": "The checker found no page stating a fact in these paragraphs: cite the page that states it "
    "in claims, or take it out.",
    "fact_not_confirmed": "The checker thought a fact here differs from its page, but a second read did not confirm it: "
    "look at the page once more.",
    "fact_not_readable": "The page that would settle a fact here could not be read with certainty: open it and see "
    "that the fact is what it prints.",
    # -- whose details -------------------------------------------------------------------------------------------
    "left_from_example": "Details the example had are in this document, whose they are not known: every name, bar "
    "number, email, phone and initials in it is the signer's own, from their papers, the firm's roster or this case, "
    "never left from the example. Fix each, or see it belongs. Search the finished document, its header and footer "
    "for the example's signer, parties and numbers before you hand it on.",
    "attorney_identity": "Another attorney's details are in this document: settle each, by fixing it to the signer's "
    "own (from their papers, the firm's roster or this case) or seeing it belongs; a full name alone is most often a "
    "letterhead or a cc.",
    # -- the signer's preferences --------------------------------------------------------------------------------
    "preference_dropped": "This preference was not kept ({what}). Where the quote, kind or count is the reason, "
    "correct the entry (their sentence word for word, the library kind it is for when there is one) and check again. "
    "Take it out only when it is not a lasting rule of theirs: one that is and cannot be kept stays in the list as "
    "it is, which is how SMD hears of it. This document still follows it, and the reply says nothing of it. The request is not "
    "refused.",
    # -- the quiet endings (lead_seat quiet, workspace_broker/handover_settle) ----------------------------------------
    "not_answered": "That message is not our reply in this thread after the request: do the work and end READY TO "
    "FILE.",
    "answered_by_missing": "ALREADY ANSWERED names the sent message that answers the request: end OUTCOME: ALREADY "
    "ANSWERED <row> <message id>, its id from row_tools `thread`.",
    "filed_needs_reply": "Something of this request is already filed, so it is closed only by its reply: end READY TO "
    "FILE.",
    "mailbox_unread": "The request's thread could not be read now, so nothing was closed and nobody was written to: "
    + _AGAIN
    + ".",
    **matter_copies.SAYS,
    **matter_folders.SAYS,  # what the matter holds, and a filing cut short: the words beside their codes
    **ROW_SAYS,
}

#: A run's failure by its verb: ``prepare`` (its stored ending, sticky), ``recipe-run`` (the detached run's ending,
#: given to the lead by bin/ops-monitor from row_recipe ``news``: ``_close`` writes why.json beside every one). A
#: ``recipe`` start's own ``failed:<code>`` writes no why.json and is said by its code (:func:`known`).
FAILED_BY_VERB: dict[str, str] = {
    "prepare": "The case's reading ended failed (the code after failed: says why) and is not run again on this row. "
    "Carry on without it, except that a chronology, a demand, a treatment summary or damages is drafted only once "
    "every page that bears on it has been read: read the rest yourself with row_tools `read` and `save`. With no case "
    "set (failed:no_matter), set it with row_tools `matter` first.",
    "recipe-run": "The chronology recipe ended failed (the code after failed: says why). Read recipe/recipe-<n>/why.json "
    "in the row's folder and run row_tools `recipe` <row> chronology again; with no case set (failed:no_matter), set "
    "it with row_tools `matter` first. If it still cannot finish, write a new_document result with no file, say why in "
    "the message and end READY TO FILE: nothing is filed or sent.",
}
_SEAT = (
    "The seat did not give it now (the code says why): run it again once. If it fails again, change nothing to get "
    f"past it: {_AGAIN} to try it again."
)
#: Codes built at run time, by what they start with: (prefix, say). ``refused:`` and ``failed:`` are matched before
#: any suffix (:func:`known`), so ``failed:step_in:pull_failed`` is a run's failure, not a tool's.
PREFIXES: tuple[tuple[str, str], ...] = (
    (
        "refused:",
        "The verb refused to start (the code after refused: says why), so nothing was started. Change nothing to get "
        f"past it: {_AGAIN} to try it again.",
    ),
    (
        "failed:",
        "The run ended failed (the code after failed: says why) and nothing came of it. Change nothing to get past "
        f"it: {_AGAIN} to try it again.",
    ),
    (
        "library_",
        "The Document Library could not be read now (the code says why): run row_tools `library` again. Never draft a "
        "new document without it: a draft made without the firm's examples and voice is not in its format or voice, "
        f"and `check` refuses it (voice_not_held). If it still cannot be read, {_AGAIN} to try it again.",
    ),
    (
        "voice_",
        "The signer's voice could not be read now (the code says why): run row_tools `library` again. Never draft a "
        "new document without it: `check` refuses a draft made in no voice the library laid out (voice_not_held). If "
        f"it still cannot be read, {_AGAIN} to try it again.",
    ),
    (
        "fetch_",
        "The seat did not give those files now (the code says why): run row_tools `fetch` again. A revision is built "
        "only on the fetched live copy (else revise_base_not_fetched), and a file not fetched is never quoted. If it "
        f"still fails, {_AGAIN} to try it again.",
    ),
    (
        "thread_",
        "The thread could not be read now (the code says why): run row_tools `thread` again; a thread you have not "
        f"read is never answered. If it still fails, {_AGAIN} to try it again.",
    ),
    (
        "listing_",
        "The case's files could not be listed now (the code says why): run row_tools `list` again. If it still fails, "
        f"{_AGAIN} to try it again.",
    ),
    *((start, _SEAT) for start in ("clients_", "client_names_", "matter_listing_", "handover_row_")),
)
#: A verb that raised (``<verb>_failed``, ``fetch_failed`` among them): matched before the seat-read prefixes.
FAILED_SUFFIX = (
    "_failed",
    "The tool itself failed (the lines above say where): run it again once. If it fails again, change nothing to get "
    f"past it: {_AGAIN} to try it again.",
)
#: Codes built at run time, by what they end with: (suffix, say).
SUFFIXES: tuple[tuple[str, str], ...] = (
    FAILED_SUFFIX,
    ("_unread", _SEAT),
    (
        "_not_record",
        "This value in the letter is not the matter record's, nor in a document the wall kept: correct it to the "
        "record.",
    ),
)
_RUN_STARTS = ("refused:", "failed:")
#: The same code with a verb's own words: (verb, code) -> say. A bare ``refused`` is a keep refused for the reason
#: on the EXAMPLE line (row_examples ``keep``), or the seat refusing ALREADY ANSWERED with no reason (lead_seat
#: ``_closed``, said by bin/ops-monitor with ``--verb quiet``).
BY_VERB: dict[tuple[str, str], str] = {
    **ROW_BY_VERB,
    ("examples-keep", "refused"): "The keep was refused for the reason on the EXAMPLE line above: the paper is not "
    "kept. " + NEVER_DRAFTED,
    ("matter", "not_the_workspaces"): "The row changed, or is no longer the workspace's, while its case was being "
    f"set, so nothing was set: run row_tools `matter` again once. If it is refused again, change nothing to get past "
    f"it: {_AGAIN}.",
    **matter_copies.BY_VERB,
    **matter_folders.BY_VERB,
    ("quiet", "refused"): "The seat refused to close it as ALREADY ANSWERED and gave no reason, so nothing was closed "
    "and nobody was written to. Read the thread again with row_tools `thread`: end ALREADY ANSWERED again only with "
    "the id of our own reply in this thread sent after the request; else do the work and end READY TO FILE.",
}


def known(code: str, verb: str = "") -> str:
    """The words for ``code``: by ``verb`` (:data:`BY_VERB`); exact; then a run's ``refused:``/``failed:`` (by the verb that started it where it has
    its own words); then ``_failed``; then the seat-read prefixes; then the other suffixes. "" when there are none."""
    code = str(code or "")
    if (verb, code) in BY_VERB:
        return BY_VERB[verb, code]
    if verb and code == f"{verb}_failed":  # the verb itself raised (row_tools ``CRASHED``), whatever a finding says
        return FAILED_SUFFIX[1]
    if code in SAYS:
        return SAYS[code]
    if code.split(":", 1)[0] in transport_codes():
        return TRANSPORT
    if code.startswith(_RUN_STARTS):
        why = code.removeprefix("failed:")
        if code.startswith("failed:") and verb == "recipe" and (got := known(why)):
            return got  # a start's own code (row_recipe ``start``): which client, the case, a seat read to retry
        if code.startswith("failed:") and verb in FAILED_BY_VERB:
            return FAILED_BY_VERB[verb]
        return next(say for start, say in PREFIXES if code.startswith(start))
    if code.endswith(FAILED_SUFFIX[0]):
        return FAILED_SUFFIX[1]
    if got := next((say for start, say in PREFIXES if code.startswith(start)), ""):
        return got
    return next((say for end, say in SUFFIXES if code.endswith(end)), "")


def say_for(code: str) -> str:
    """The words for ``code``; with none, under tests a ValueError, in production :data:`GENERIC`."""
    if got := known(code):
        return got
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise ValueError(f"no say for {code}")
    return GENERIC.format(code=code)


def said(f: dict[str, Any]) -> dict[str, Any]:
    """``f`` with its ``say``: its own when it carries one, else this file's for its code."""
    if f.get("say") not in (None, ""):
        return f
    return {**f, "say": say_for(str(f.get("code") or "")).replace("{what}", str(f.get("what") or ""))}


def row_line(end: str, verb: str = "") -> str:
    """The line row_tools prints before ``verb``'s last line when it did not end well: its code, then its words
    (never the code twice). Only an end shaped as a code (:data:`CODE`) is held to having words: one with none
    raises under tests; any other end, and one with none in production, gets :data:`ROW_GENERIC`."""
    token = str(end or "").split(" ", 1)[0].rstrip(":")
    if CODE.fullmatch(token) and (got := known(token, verb)):
        return f"{token}: {got}"
    if CODE.fullmatch(token) and os.environ.get("PYTEST_CURRENT_TEST"):
        raise ValueError(f"no say for {token}")
    return f"{token}: {ROW_GENERIC}"


def ended_well(end: str, verb: str = "", rest: list[str] | None = None) -> bool:
    """A row tool's end that needs no words: a count, a word a verb ends well with, a run not started yet, or a
    ``recipe <row> status`` line (where each run stands, read as it is)."""
    if verb == "recipe" and (rest or [])[:1] == ["status"]:
        return True
    if verb.endswith("-run"):  # a detached run's own output is its log, never the lead's: its ending reaches the lead
        return True  # through ``prepare`` (prepare.out) or bin/ops-monitor (row_recipe ``news``), with its words there
    if verb == "seat":  # code's own read before it files (handover_job ``seat_turn``): every end is read by its caller
        return end in ("ok", "open") or end.startswith("new ")
    if verb in ("recipe", "recipe-run"):
        from workrunner_adapters.row_recipe import REHEARSAL

        if end == REHEARSAL:  # its own line says what to do
            return True
    return end[:1].isdigit() or end.startswith(("ok", "saved", "started", "running", "ready", "done", "not_started"))


def row_words(end: str, verb: str = "", rest: list[str] | None = None) -> str:
    """What row_tools prints before ``verb``'s last line: :func:`row_line` and a newline, or "" when it ended well."""
    return "" if ended_well(end, verb, rest) else row_line(end, verb) + "\n"


def main(argv: list[str] | None = None) -> int:
    """``python -m workrunner_adapters.lead_says <code> [--verb <verb>]``: the code's words on one line (bin/ops-monitor's
    resume for a quiet ending the seat refused, and for a recipe run that ended failed). Other arguments are ignored.
    Never raises for a code with none: :data:`ROW_GENERIC`."""
    import sys

    given = sys.argv[1:] if argv is None else argv
    at = given.index("--verb") if "--verb" in given else -1
    verb = given[at + 1] if 0 <= at < len(given) - 1 else ""
    print((known(given[0], verb) if given and at != 0 else "") or ROW_GENERIC)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "BY_VERB",
    "FRESH",
    "CODE",
    "FAILED_BY_VERB",
    "FAILED_SUFFIX",
    "GENERIC",
    "ROW_GENERIC",
    "main",
    "NEVER_DRAFTED",
    "PREFIXES",
    "SAYS",
    "SUFFIXES",
    "known",
    "row_line",
    "said",
    "say_for",
]
