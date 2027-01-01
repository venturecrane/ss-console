"""The words a row tool's ends are given (lead_says ``SAYS``, spread in): one home with lead_says, kept apart only for the
module-size ceiling. What each end means and what the lead does next, at the moment the verb ends."""

from __future__ import annotations

#: How a lead that cannot go on yet ends: with no OUTCOME line it is resumed (bin/ops-supervisor), to try it again.
AGAIN = "name the code in your final message, never in the reply, and end with no OUTCOME line, so you are resumed"
#: A refused keep's last words, whatever its reason (row_examples ``keep``).
NEVER_DRAFTED = "A refused candidate is never drafted from."
#: examples-find found no candidate (row_examples ``find``, library_find ``candidates``/``_held``).
_NO_FIND = (
    "No candidate was found this time (the code says why), so nothing is kept: draft from the Document Library as "
    "row_tools `library` laid it out; a later find in this row asks again."
)
#: The row was given back by the workspace's broker: a person at SMD has it (handover_return ``read_open``).
_WENT_BACK = (
    "This request went back to a person at SMD and is not this workspace's now, so nothing was changed: stop work on "
    "it, write nothing to the firm about it, and name the code in your final message."
)
_MATTER_REFUSED = "The seat did not set that case: check the number and id with row_tools `cases`, then try again."

#: A seat call that failed on its way (seat_errors ``transport_codes``). Whether it was already asked again differs
#: by code and op (seat_calls ``again``), so the words claim neither; asking again is safe for a read and for the
#: matter set alike (the same case set again changes nothing).
TRANSPORT = (
    "The call to the seat failed on its way (the code says why), not because of what you asked. Run the same row_tools "
    "command again once; setting the same case again changes nothing. If it fails again, change nothing to get past "
    f"it: {AGAIN} to try it again."
)

ROW_SAYS: dict[str, str] = {
    # -- row tools: the row ----------------------------------------------------------------------------------------
    "usage": "The verb was given the wrong arguments: run it again as the brief gives it.",
    "not_this_sessions_row": "This row is not one this workspace holds a task for: use the row of your task.",
    "held_by_person": "A person holds this request: do nothing more on it until they let go.",
    "no_matter": "The row has no case yet: find it with row_tools `cases`, set it with row_tools `matter`, then run "
    "this again.",
    "operator_matter": "The Operator set another case for this request: keep its case, and say so in your final "
    "message, never in the reply.",
    "staged": "The row's result is already staged, so its case is settled: keep it.",
    "matter_refused": _MATTER_REFUSED,
    "bad_matter": _MATTER_REFUSED,  # the broker's (handover_settle.set_matter): not an id and a number
    "matter_not_found": _MATTER_REFUSED,  # the seat's (handover_seat ``_matter``): no case has that number
    "matter_mismatch": _MATTER_REFUSED,  # that number's case has another id
    "no_matter_read": "The seat could not look the case up now, so nothing was set: run row_tools `matter` again "
    f"once. If it fails again, change nothing to get past it: {AGAIN} to try it again.",
    # the broker's (handover_return ``read_open`` and ``deliver``) on any verb but ``matter`` (BY_VERB)
    "not_the_workspaces": _WENT_BACK,
    "handover_row_not_the_workspaces": _WENT_BACK,  # the same, read by the gate before a verb (still_ours ``read``)
    "failed:not_started": "The run could not be started on this machine, so nothing ran and nothing was paid: run "
    f"the verb again once. If it fails again, change nothing to get past it: {AGAIN} to try it again.",
    "fetch_first": "That file is not fetched yet: row_tools `fetch` it first, then run this again.",
    "thread_first": "Run row_tools `thread` first: it records the sender this needs.",
    "no_such_page": "That file has no such page: give a page it has.",
    "reading_unread": "The reading file could not be read: give the path of a text file holding your reading.",
    "mail_unread": "The thread's messages could not be read: run row_tools `thread` again.",
    "signer_unread": "Who signs could not be read: run row_tools `library` again with --for the signer.",
    "no_such_name": "The library holds no kind by that name: run row_tools `library` again with one of the names on "
    "the THE LIBRARY HOLDS line above.",
    "no_kind": "No kind of document was named and the row has none: give the kind's name to row_tools `library`.",
    "failed": "The check refused: read check.json and do what each finding's say tells you, then check again.",
    # -- row tools: examples-keep (row_examples.py) ----------------------------------------------------------------
    **dict.fromkeys(("nothing_listed", "library_unreadable"), _NO_FIND),
    "kind_name": "Name the kind of document to keep it for. " + NEVER_DRAFTED,
    "unknown_kind": "No kind there is has that name: name one of the kinds listed, or ask for a new kind with "
    "--new-kind --describe. " + NEVER_DRAFTED,
    "why_needed": 'A keep needs --why "<one line>": say why this paper is the one to keep. ' + NEVER_DRAFTED,
    "signed_as_needed": 'A keep needs --signed-as "<the line, copied exactly>": the line of the paper that names the '
    "attorney who signs it (its signature block, or for a paper nobody signs, the line showing the firm wrote it). "
    + NEVER_DRAFTED,
    "signed_as_not_in_paper": "The --signed-as line is not in the paper, or does not name that attorney: look again, "
    "never guess. " + NEVER_DRAFTED,
    "roster_unreadable": "The firm's roster could not be read now: nothing is kept; draft on from what you have. "
    + NEVER_DRAFTED,
    "not_on_roster": "That attorney is not on the firm's roster: give the name as the roster spells it. "
    + NEVER_DRAFTED,
    "record_unread": "The library's record could not be read now: nothing is kept; draft on from what you have. "
    + NEVER_DRAFTED,
    "ledger_unreadable": "The library's record of what it holds could not be read now: nothing is kept; draft on from "
    "what you have. " + NEVER_DRAFTED,
    "file_unread": "The candidate's file could not be read: nothing is kept. " + NEVER_DRAFTED,
    "file_changed": "The candidate's file changed since the find: run examples-find again. " + NEVER_DRAFTED,
    "cannot_tell": "Whether the paper is the firm's own or one we made cannot be told: it is not kept. "
    + NEVER_DRAFTED,
    "operator_upload": "That paper is one the Operator made, not the firm's own: it is not kept. " + NEVER_DRAFTED,
    "too_large": "That paper is too large to keep. " + NEVER_DRAFTED,
    "already_held": "The library already holds that paper: run row_tools `library` for the kind and draft from it.",
    "slot_full": "The library holds as many of this attorney's papers of this kind as it keeps: draft from those "
    "(row_tools `library`). " + NEVER_DRAFTED,
    "kind_bytes_full": "The library holds as much of this kind as it keeps: draft from what it holds (row_tools "
    "`library`). " + NEVER_DRAFTED,
    "registry_kind_needs_its_slot": "That kind is kept under one of its own named kinds: name it as the KINDS THERE "
    "ARE line gives it. " + NEVER_DRAFTED,
    "new_kind_needs_describe": 'A new kind needs --describe "<one line>". ' + NEVER_DRAFTED,
    "kinds_cap": "The library holds as many kinds as it keeps: keep the paper under a kind there is. " + NEVER_DRAFTED,
    "not_from_this_find": "That id is not one this row's examples-find showed for the kind: run examples-find and "
    "keep one it shows. " + NEVER_DRAFTED,
    "not_kept": "The seat did not keep the paper: it is not in the library. " + NEVER_DRAFTED,
    "seat_behind": "The seat has not taken the release that keeps this kind, so the paper is not kept; never wait on "
    "it. A candidate you judged the firm's own finished paper of the kind may guide layout and section structure only, "
    "never its words, names, facts or numbers (it is another client's paper), and your reply says nothing of it.",
    "none_pulled": "The seat gave none of the papers this time: draft on from what you have.",
    # -- row tools: exhibit (exhibit_tool.py) and recipe (row_recipe.py) --------------------------------------------
    "needs_read": "Some pages must be read before the exhibit is built (the READ FIRST lines above): open each and "
    "save your reading with row_tools `save`, then build again.",
    "pages_do_not_add_up": "The exhibit's pages and the file's own count do not add up, so nothing was built: build it "
    "again; if it still does not add up, leave that file out and name it in the reply.",
    "nothing_kept": "Every page of a file was left out: take that file off the exhibit and build again.",
    "cannot_open": "A file could not be opened (the CANNOT OPEN lines above say what to do): build the exhibit without "
    "it, or from the copies those lines name.",
    "no_client": "No client of the case has those name words: give words from the client's name as the case has it.",
    "more_than_one_client_name_one": "More than one client of the case has those name words: give more of the one "
    "client's name.",
    "set_type_required": "This kind keeps its examples by the set they belong to: keep it again with --set-type and "
    "the set's name, as the kind's names give it. " + NEVER_DRAFTED,
    "set_type_not_for_kind": "That set does not go with this kind: keep it again with --set-type naming one it takes, "
    "or none for a kind with no sets. " + NEVER_DRAFTED,
    "client_no_surname": "That client's card gives no last name, so no chronology can be started for them: say so in "
    "your final message.",
    # -- row tools: prepare and recipe refusals (side_run.py, row_tools ``prepare``, row_recipe.py) --------------------
    "refused:prepare_running": "The case's reading (row_tools `prepare`) holds this row now, so the recipe did not "
    "start: ask row_tools `prepare` until it says ready, then run row_tools `recipe` <row> chronology again.",
    "refused:recipe_running": "A chronology recipe holds this row now, so the reading did not start: end with no "
    "OUTCOME line; you are resumed when the recipe ends, and run row_tools `prepare` then if you still need it.",
    "refused:recipe_running_for_another_client": "The recipe for another client of this case runs on this row now: "
    "end with no OUTCOME line; you are resumed when it ends, then start this client's.",
    "refused:over_cap": "This row's spending limit allows no more, so nothing was started. Do not run it again. Say in "
    "your final message, never in the reply, what could not be done; a chronology the recipe cannot bring is a "
    "new_document result with no file, its message saying why, ended READY TO FILE.",
    "refused:prepare_run_is_started_by_prepare": "That is started only by row_tools `prepare`: run that instead.",
    "refused:recipe_run_is_started_by_recipe": "That is started only by row_tools `recipe`: run that instead.",
}

#: The seat object's own refusal of what it was given, before anything is asked (seat_handover ``op_cases``,
#: ``op_handover_matter``).
ROW_SAYS_ARGS: dict[tuple[str, str], str] = {
    ("cases", "bad_words"): "Nothing was looked up: give `cases` a name or number from the thread, under 120 "
    "characters.",
    ("matter", "bad_id"): "Nothing was set: give `matter` your task's row as your first message gives it.",
}

#: The same code with a row verb's own words: (verb, code) -> say (lead_says ``BY_VERB``, spread in).
ROW_BY_VERB: dict[tuple[str, str], str] = {
    **ROW_SAYS_ARGS,
    ("library", "signer_not_one_attorney"): "The name given with --for fits no one attorney of the firm: run row_tools "
    "`library` again with --for one of the attorneys on the --for FITS NO ONE ATTORNEY line above, as it spells them.",
    ("library", "roster_unreadable"): "The firm's roster could not be read now, so who signs is not settled and "
    f"nothing was laid out: run row_tools `library` again once. If it fails again, change nothing to get past it: "
    f"{AGAIN} to try it again.",
    ("library", "attorney_not_rostered"): "That attorney is not on the firm's roster: run `library` again with --for "
    f"the rostered attorney the thread shows signs it. If none does, change nothing to get past it: {AGAIN}.",
    ("library", "attorney_refused"): "Who signs could not be settled from the case and the request: run row_tools "
    "`library` again with --for the attorney the thread shows signs it.",
    ("quiet", "unworded"): "ALREADY ANSWERED files nothing and says nothing, and names the sent message that answers "
    "the request: end OUTCOME: ALREADY ANSWERED <row> <message id>, its id from row_tools `thread`.",
}

__all__ = ["AGAIN", "NEVER_DRAFTED", "ROW_BY_VERB", "ROW_SAYS", "TRANSPORT"]
