"""What each agent is told beside its page: how its words must end. The Coordinator reads the last lines, so they are
written here once, as code reads them. The form of the hand-back is on the Worker's page."""

import re

from records_contract import batches, limits


def ending(said: str, mark: str) -> str:
    """What the last line that starts with ``mark`` says after it: our own format, whatever was written around it."""
    lines = [line.lstrip(" *`.>#_-").rstrip(" *`.") for line in said.splitlines()]
    return next((x.removeprefix(mark).strip(" *`") for x in reversed(lines) if x.startswith(mark)), "")


def verdict(said: str) -> str:
    """The last line that is not blank, without marks and capitals."""
    return re.sub(r"[*_#>`.-]", "", said.lower()).strip().rpartition("\n")[2].strip()


RIGHT = "verdict: right"
#: What the Lead says after ``CHANGE:`` where we delivered a document in the conversation before (pages/lead.md, step 1).
CHANGES = ("correction", "new change", "unclear")

_CAN_GO = f"""One reply carries at most {batches.MAX_FILES_PER_REPLY} papers, a page range counted as one, and \
{batches.MAX_BYTES_PER_REPLY // 1048576} MB in all, with at most {limits.MAX_EXTRACT_PAGES} pages cut from one paper. \
Only these types can go: {", ".join(sorted(limits.SENDABLE))}. Leave out the rest, and say in the reply where it sits.
"""

AFTER = "LEAD: AFTER <the request that has to end first, from `related`> (no plan: you are asked again when it has)"
LEAD = f"""
Find the matter with `cases` and, when the request names none, set it with `matter`.
End with one last line, exactly one of:
LEAD: PLAN
{AFTER}
LEAD: NOTHING ASKED
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>
LEAD: CANNOT TELL THE MATTER"""
AGAIN = f"""
The work you planned is done, but since then the client wrote again, a task was added or a reply went out: read the thread.
End with one last line, exactly one of:
LEAD: NO CHANGE (nothing new is asked: a thanks, or something the plan already covers)
LEAD: PLAN (it does: write the whole plan again, with what is new in it)
{AFTER}
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>"""
WORKER = f"""
Leave the documents in {{work}}/, your note of where each fact came from in {{work}}/sources.md, and the hand-back, in the
form your page ends with, in {{work}}/result.json. Code saves and sends it.
{_CAN_GO}"""
SINCE = """
Do only the part of your page headed "Papers that came in after the work was saved". The papers are the rows of
{home}/saves/since.json, the documents are named in {work}/result.json, and your note is {work}/sources.md.
If the reply changes, write the whole of it, as it is to go, in {work}/corrected-reply.txt, and change no other file.
End with one last line, this and no more: REPLY: AS IT IS or REPLY: CORRECTED"""
RULE = "RULE <its id>: <FOLLOWED or NOT FOLLOWED or DOES NOT APPLY>, <the paper, where you looked and what is there>"
CHECKER = f"""
The work is {{work}}/result.json (the reply, and the path of each document), with the Worker's sources in sources.md.
Change nothing. Start a line with WRONG for a finding that is WRONG and stands, and for nothing else.
Then, for each paper, one line for each rule your page has you mark, the ones not followed too:
{RULE}
End with one last line, exactly one of these, the first if any finding is WRONG, and nothing after it on that line or below:
VERDICT: WRONG
VERDICT: RIGHT"""
RULES = f"""You have checked this work, and what you wrote is below. The rules named last are in rules.txt and have no line in it
for one paper or more. Look at the work for each of them alone, change nothing, and write one line for each paper:
{RULE}
End with one last line: VERDICT: WRONG if one a person stated is not followed, else VERDICT: RIGHT"""
LINE = """You have checked this work, and what you wrote is below: open nothing and check nothing again. Its last line is not
the one asked for. Going by what you wrote, answer with that one line alone: VERDICT: WRONG or VERDICT: RIGHT"""
SEVERAL = """You have checked this work, and what you wrote is below, in more than one message: open nothing and check nothing
again. What one of them finds WRONG stands, whatever the last one says, unless a later one takes it back or shows it is not so.
Going by what you wrote, answer with one line alone: VERDICT: WRONG or VERDICT: RIGHT"""
