"""What each agent is told beside its page: how its words must end, and how the work is handed back. The Coordinator
reads the last lines, so they are written here once, as code reads them."""

LEAD = """
Find the matter with `cases` and, when the request names none, set it with `matter`.
End with one last line, exactly one of:
LEAD: PLAN
LEAD: NOTHING ASKED
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>
LEAD: CANNOT TELL THE MATTER"""
AGAIN = """
The work you planned is done, but the client has written again, or a reply has gone out, since: read the thread.
End with one last line, exactly one of:
LEAD: NO CHANGE (the new email changes nothing about what was asked: a thanks, or something the plan already covers)
LEAD: PLAN (it does: write the whole plan again, with what is new in it)
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>"""
AGAIN_SAVED = """
The documents you planned are saved on the client's file and stay as they are, but the client has written again, or a
reply has gone out, before ours went: read the thread. Only the words of our reply can still change.
End with one last line, exactly one of:
LEAD: NO CHANGE (the reply can go as it is)
LEAD: PLAN (it cannot: write what it must say now. What it cannot do for the client, it says plainly)"""
REOPENED = """
The Operator did not take that ending, so the request is still open: treat it as one that asks for something, and plan
what answers it. End with one last line, exactly one of:
LEAD: PLAN
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>
LEAD: CANNOT TELL THE MATTER"""
WORKER = """
Leave the documents in {work}/, your note of where each fact came from in {work}/sources.md, and the hand-back in
{work}/result.json:
  {{"form": "new_document", "files": [{{"path": "<full path>", "name": "<name to save it under>", "folder_name": "<folder>"}}], "message": "<the reply>"}}
A new version of a document already on the matter is "form": "revision" and its file {{"path": "<full path>", "file_id":
"<its id>"}}, made from the copy `fetch` gave you. A reply with no new document is "form": "answer" and no files.
Work you could not make is new_document with no files, never answer. The reply is plain text with no sign-off and names
every document by the name it is saved under. Code saves and sends it. Lasting preferences go in too, five at most:
  "preferences": [{{"quote": "<the signer's whole sentence, word for word>", "kind": "<the Library's kind>", "about": "<wording or layout>"}}]"""
CHECKER = """
The work is {work}/result.json (the reply, and the path of each document), with the Worker's sources in sources.md.
Change nothing. End with one last line: VERDICT: WRONG if any finding is WRONG, else VERDICT: RIGHT"""
REPLY_ONLY = """
The documents are saved on the client's file already and cannot change now: make none, and leave "form" and "files" in
{work}/result.json as they are. Write only its "message", the reply, again: plain text with no sign-off that names every
document by the name it is saved under. Code sends it."""
REPLY_CHECK = """
The documents are saved already and cannot change now: look only at the reply."""
