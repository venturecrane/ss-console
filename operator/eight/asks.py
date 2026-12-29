"""What each agent is told beside its page: how its words must end. The Coordinator reads the last lines, so they are
written here once, as code reads them. The form of the hand-back is on the Worker's page."""

from jobs.wording_rules_store import KINDS, SCOPE_MAX
from records_contract import batches, limits


def ending(said: str, mark: str) -> str:
    """What the last line that starts with ``mark`` says after it: our own format, whatever was written around it."""
    lines = [line.lstrip(" *`.>#_-").rstrip(" *`.") for line in said.splitlines()]
    return next((x.removeprefix(mark).strip(" *`") for x in reversed(lines) if x.startswith(mark)), "")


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
WORKER = f"""
Leave the documents in {{work}}/, your note of where each fact came from in {{work}}/sources.md, and the hand-back, in the
form your page ends with, in {{work}}/result.json. Code saves and sends it.
A lasting preference's "kind" is one of these names only where it means just that: {", ".join(KINDS)}. Otherwise it is plain
words for which documents they meant, as short as says it and {SCOPE_MAX} characters at most.
{_CAN_GO}"""
CHECKER = """
The work is {work}/result.json (the reply, and the path of each document), with the Worker's sources in sources.md.
Change nothing. Start a line with WRONG for a finding that is WRONG and stands, and for nothing else.
Then the line that opens PREFERENCES RIGHT: as your page says.
End with one last line, exactly one of these, the first if any finding is WRONG, and nothing after it on that line or below:
VERDICT: WRONG
VERDICT: RIGHT"""
LINE = """You have checked this work, and what you wrote is below: open nothing and check nothing again. Its last line is not
the one asked for. Going by what you wrote, answer with that one line alone: VERDICT: WRONG or VERDICT: RIGHT"""
