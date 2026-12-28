"""What each agent is told beside its page: how its words must end, and how the work is handed back. The Coordinator
reads the last lines, so they are written here once, as code reads them."""

from records_contract import batches, limits

_CAN_GO = f"""One reply carries at most {batches.MAX_FILES_PER_REPLY} papers, a page range counted as one, and \
{batches.MAX_BYTES_PER_REPLY // 1048576} MB in all, with at most {limits.MAX_EXTRACT_PAGES} pages cut from one paper. \
Only these types can go: {", ".join(sorted(limits.SENDABLE))}. Leave out the rest, and say in the reply where it sits.
"""

LEAD = """
Find the matter with `cases` and, when the request names none, set it with `matter`.
End with one last line, exactly one of:
LEAD: PLAN
LEAD: NOTHING ASKED
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>
LEAD: CANNOT TELL THE MATTER"""
AGAIN = """
The work you planned is done, but since then the client wrote again, a task was added or a reply went out: read the thread.
End with one last line, exactly one of:
LEAD: NO CHANGE (nothing new is asked: a thanks, or something the plan already covers)
LEAD: PLAN (it does: write the whole plan again, with what is new in it)
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>"""
WORKER = (
    """
Leave the documents in {work}/, your note of where each fact came from in {work}/sources.md, and the hand-back in
{work}/result.json:
  {{"form": "new_document", "files": [{{"path": "<full path>", "name": "<name to save it under>", "folder_name": "<folder>", "task": "<its id>"}}], "message": "<the reply>"}}
A new version of a document already on the matter is "form": "revision" and its file {{"path": "<full path>", "file_id":
"<its id>", "task": "<its id>"}}, made in your own copy of the one `fetch` gave you. A reply with no new document is "form": "answer" and no files.
`thread` lists the request's tasks: every file and attached paper names the one it is for, where it lists any. What the
email asks for and you could not make is said in the reply, and named in "left": "<in plain words>". Nothing
made at all is new_document with no files, never answer. The reply is plain text with no sign-off and names
every document by the name it is saved under. Code saves and sends it. Papers of the matter's file that the reply is
to carry go in beside these, "pages" like 3-11,15 or 12-end, or "" for the whole paper:
  "attach": [{{"file_id": "<its id>", "pages": "<pages>", "task": "<its id>"}}]
"""
    + _CAN_GO
    + """Every total of money the work adds up goes in too, once for each place it is printed, with its parts. A part taken off
has a minus:
  "totals": [{{"where": "<the document's full path, or reply>", "total": "$1,200.00", "parts": ["$1,500.00", "-$300.00"]}}]
An act the Operator's note says waits, which the client's file shows is done, is named by its tag, or its line is sent:
  "acts_done": ["[act <its tag>]"]
Lasting preferences go in too, five at most:
  "preferences": [{{"quote": ["<their words>", "<and more of them, in order>"], "kind": "<the Library's kind>", "about": "<wording or layout>"}}]"""
)
CHECKER = """
The work is {work}/result.json (the reply, and the path of each document), with the Worker's sources in sources.md.
Change nothing. Start a line with WRONG for a finding that is WRONG and stands, and for nothing else.
End with one last line, exactly one of these, the first if any finding is WRONG, and nothing after it on that line or below:
VERDICT: WRONG
VERDICT: RIGHT"""
