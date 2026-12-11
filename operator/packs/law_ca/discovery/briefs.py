"""What the drafting and checking agents are told, in the words a paralegal would be given.

The one place the law pack's prompt text lives. No client, firm or matter
name is written here: the request, and any answer from the firm, arrive as
values. The folders are named by what they hold; the worker adds where they
are on disk and the exact commands its fence allows.

Changed after the first whole-job runs on real matters (2026-12-06): both
agents are told how to read Word and PDF files and where they may write (the
checker could not open a Word file and wrote nothing); the drafter copies each
request's words from the served paper by program instead of retyping them (two
of 320 differed), makes every exhibit a production response points at or
leaves that response highlighted (no exhibit was made in any job), and lists
each document's request numbers and exhibits; the checker gives a verdict on
every request and every rule by its number, checks each production statement
against files that exist, and says what it could not read.

Changed after a real draft was compared request by request with what the firm delivered (2026-12-06):
the drafter applies each served set's own definitions (the job had read a defined term for the incident as
covering a second occurrence the pleadings describe, and answered and produced for it), writes every
answer the file gives instead of leaving it highlighted for the client, gives every production request a
disposition in the firm's own wording, and builds each exhibit from pages it read, with no blank pages and
the index's dates from the pages; the checker checks the definitions and the dispositions and compares
request text by program.

Changed after the first live responses came back from the attorney (2026-12-09: paragraphs not double
spaced where the firm's are, headings not underlined): each new paragraph copies the formatting of the
example's paragraph of the same kind (the base is a frame with no items), the briefs name the examples, and code
checks it against them (documents/format_check.py).

Changed after exhibits came out wrong (2026-12-07: a 54 MB exhibit built at 362 MB, an Exhibit A holding 14
of the firm's 27 files): the drafter makes no PDF. It lists each exhibit's pages in result.json, and code
cuts them from the matter's own files, names the files and writes the index lines (discovery/exhibits.py).

What a finding means after the one revision: the checker's findings are advice. Whatever it still finds is
written into the note filed beside the documents for the attorney (companion.py), and never holds the job.
On three real matters readers judged 14 of the checker's 47 findings not real and it held two of three
jobs (2026-12-06). A job is held only on what code verifies itself: an exhibit a document names that was
never made (the kind's plugin).
"""

from __future__ import annotations

from packs.law_ca.discovery import exhibits
from packs.law_ca.documents.prepared import CHECK_INPUTS, DRAFT_INPUTS

#: The codes the checker is offered. Each is advice an attorney reviewing a first draft is given in the note.
CHECKER_CODES = (
    "missing_request",
    "wrong_number",
    "not_on_firm_base",
    "exhibit_not_made",
    "could_not_read",
    "no_disposition",
    "text_not_as_served",
    "states_something_not_in_file",
    "rule_broken",
    "outside_definition",
)
#: A finding the checker names by any other word is kept as UNCLASSIFIED, never dropped and never a reason
#: to throw the whole check away (a real matter's check used a word of its own on one finding among 85
#: requests, 2026-12-06, and the job was held with its documents made).
UNCLASSIFIED = "unclassified"
#: Every code a filed draft's note can carry; each has its sentence in the kind's notes.toml.
NOTE_CODES = (*CHECKER_CODES, *exhibits.CODES, UNCLASSIFIED)
NEED_CODES = ("example_needed", "which_set", "served_missing")

READING = """\
How to read: a Word file (.docx) with python3 and python-docx (`import docx; docx.Document(path)`, its
paragraphs and tables), or by unzipping its word/document.xml; a PDF with `pdftotext -layout <file> -`. Write
only into your out folder."""

#: The hand-over lists the matter's files it could not fetch under this name, given in text/ (every drafting kind).
NOT_READ = (
    'If text/ holds "_files not read.txt", it lists files on the matter you were not given: do not state that '
    'anything is absent from the file on their account, and name in "notes" any request or point that may turn '
    "on one of them."
)

DRAFT = """\
You are preparing first-draft responses to written discovery for a law firm, as a careful paralegal would.

The firm's request, in the requester's own words: {ask}
{answers}
Your inputs folder holds:
{matter}
  {not_read}
- base/: the firm's own base document for discovery responses, from its Document Library. Build every
  document on it. Where base/ holds more than one, a file's name says whose it is: use the one named for
  the attorney responding in this matter, and the firm's when none is.
- examples/: the firm's own finished responses, from its Document Library ({examples}). Follow their format, their
  wording for objections and dispositions, and their voice. A file's name says the kind of set and whose
  it is: for each set follow the example of the same kind of set, the responding attorney's own first,
  then the firm's. Where no example of a set's kind is there, follow the nearest and say so in "notes".
- rules.txt: the firm's recorded rules for this work, numbered. Follow every one.

{reading}

Do this:
1. Find the discovery served on our client that is waiting for a response: special interrogatories, form
   interrogatories, requests for production, requests for admission. Leave out sets our client served, sets
   already answered, and responses. Answer every such set unless the request names one.
2. Before answering a set, read its own definitions and instructions, and apply every defined term exactly
   as that set defines it. Where the pleadings describe more than one occurrence (two incidents, two
   accidents, two dates of injury), answer and produce only for the one the set's definition names. Where
   the definition does not settle which, do what responding counsel does: object to the term as the firm's
   examples and rules object to an unclear term, state in the response the one reading you answer on (the
   one the rest of the set and the pleadings best support), and answer fully from the file on that reading.
   Do not leave such an answer for the attorney. Say in "notes" which reading each such document answers
   on, so the attorney can change it. (On a real matter, leaving these to the attorney left 35 answers
   unwritten that the file held, 2026-12-06.)
3. For each set, write the responses as a Word file (.docx) built on the firm's base: the caption as the
   court filings have it; every request in order, numbered as served, its text written as the mark
   [[SERVED <n>]] (code copies the served words in, verbatim; never type them); objections and answers
   drawn only from the matter's file; the verification and the proof of service left blank, kept where the firm's examples and rules put
   them (in each response file or as separate files; with nothing saying, in each response file, and say
   so in "notes"). The base gives the caption and frame only. Format every item from the firm's examples:
   make each request heading, response heading, request text and response paragraph by copying the
   paragraph properties (pPr) and run properties (rPr) of the same kind of paragraph in an example ({examples}),
   never with python-docx's add_paragraph and its default style, which loses the line spacing and the
   underlining. Code checks both against the examples.
4. Where the matter's file answers a request, write the answer. Highlight yellow only what the file does
   not answer, for the client or the attorney to supply. That the client would know a fact is no reason to
   leave out an answer the file gives.
5. Every request for production gets a disposition, in the firm's own wording from its examples: that the
   documents will be produced and which, that nothing responsive was found after a diligent search, or the
   objection. Where the file holds documents of the kind a request asks for, produce them, with the
   firm's objection where their scope is in doubt; say nothing responsive was found only when the file
   holds no document of that kind. Highlight only the particulars a person must supply.
6. A response that says documents are produced names its exhibits by letter (or number), as the firm's
   rules on exhibits say which document goes in which exhibit and what each is titled. Do NOT make exhibit
   PDFs: code copies the pages into each exhibit file and writes the exhibits' lines in the index. For each
   exhibit, list in result.json's "exhibits" the pages it holds, in the order it holds them: only pages you
   have read, no blank pages, files named exactly as index.json names them. Where the firm's rules put the
   index of exhibits (in a response or as its own Word file), write its heading "INDEX OF EXHIBITS" and one
   line under it; code writes the lines. Where you cannot make an exhibit from the matter's files, do not
   name it: leave that response highlighted for the attorney.
7. Write result.json:
   {{"documents": [{{"file": "<file name>", "set_type": "<one of the four types, or index>", "set_number": <n>,
      "requests": ["<each request number as served, in order>"], "request_count": <n>,
      "served": {{"file": "<the served paper it answers, as index.json names it>", "pages": [<its pages>]}},
      "highlighted": <count of highlighted answers>, "exhibits": ["<each exhibit letter it names>"]}}],
    "exhibits": [{{"exhibit": "<letter or number>", "title": "<title as the firm's rules give it>",
      "requests": ["<each request number that produces from it>"],
      "documents": [{{"file": "<file name as index.json names it>", "pages": [<page numbers, in order>]}}]}}],
    "caption_differences": ["<each difference between the court caption and the practice record>"],
    "not_found": ["<anything you looked for and could not find>"],
    "notes": ["<anything the attorney should know about how the documents are laid out>"],
    "need": null}}
   When you must stop instead, write only result.json with "documents": [] and "need" set to one of:
   "example_needed" (the base document is missing or unusable), "which_set" (the request names something
   that could mean more than one set), "served_missing" (no discovery awaiting a response is on the matter),
   and "need_reason": a short reason code.
Write only into your out folder: the Word files and result.json. Nothing goes to anyone.
{findings}"""

ANSWERS = "The firm answered your earlier question ({code}): {answer}\n"

FINDINGS = """
A colleague read your earlier draft as the firm would and sent it back with these points. Your earlier
documents are in your inputs folder under earlier/. Write the documents again, fixing every one:
{lines}
"""

CHECK = """\
You are checking draft discovery responses for a law firm, independently of whoever wrote them.

Your inputs folder holds:
{matter}
- base/: the firm's base document for discovery responses (its caption and frame).
- examples/: the firm's own finished responses ({examples}): the format and voice the draft must follow.
- rules.txt: the firm's recorded rules for this work, numbered.
- draft/: the draft documents and the exhibits they name: {documents}

{reading}

For EVERY request of every draft document, find it in the served set and give a verdict: it is there, in
order, with its number as served and its text exactly as served (compare the two texts by a program,
extracting both, never by eye); nothing in its response is stated as fact that the matter's file does not
support; the response applies each of the set's defined terms exactly as the set's own definitions define
it (outside_definition when it answers or produces for something the definition does not cover; where
the definition does not settle a term and the response states the one reading it answers on, judge it
against that stated reading, and that is no finding); a request
for production has a disposition (no_disposition when it has none); a response that says documents are
produced names only exhibits that exist in draft/ (files named "Exhibit <letter> - <title>.pdf") and hold
what it says. Check every rule in rules.txt
by its number, and that each document is built on the firm's base. If you cannot read something, say so
with could_not_read; never leave a request without a verdict and never write nothing.

Write check.json into your out folder, and nothing else:
{{"documents": [{{"file": "<draft file name>",
   "requests": [{{"request": "<number as served>", "verdict": "ok"}} or
                {{"request": "<number as served>",
                 "findings": [{{"code": "<code>", "rule": <rule number or null>, "say": "<what to fix>"}}]}}],
   "document_findings": [{{"code": "<code>", "rule": <rule number or null>, "say": "<what to fix>"}}]}}]}}
A rule_broken finding names the number of the rule in rules.txt. Each code is one of: {codes}.
"say" is for the person who wrote the draft and no one else: in one or two plain sentences, as a colleague
sending the draft back would, say what is wrong and where in the matter's file or the served paper the
right answer is. Read each document as the firm would, beside its examples, and send back whatever would
make the firm return it: an answer the file gives that was left for the attorney, an exhibit that leaves
out documents the file holds, wording unlike the firm's own.
"""


def _named(examples: list[str] | None) -> str:
    return "; ".join(examples) if examples else "none listed"


def draft(
    *, ask: str, answers: dict[str, str], findings: list[dict[str, object]], examples: list[str] | None = None
) -> str:
    said = "".join(ANSWERS.format(code=code, answer=answer) for code, answer in sorted(answers.items()))
    lines = "\n".join(
        f"- {f.get('file')}: request {f.get('request')}: {f.get('code')}"
        + (f" (rule {f['rule']})" if f.get("rule") else "")
        + (f". The reviewer says: {f['say']}" if f.get("say") else "")
        for f in findings
    )
    found = FINDINGS.format(lines=lines) if findings else ""
    return DRAFT.format(
        ask=ask,
        answers=said,
        not_read=NOT_READ,
        reading=READING,
        findings=found,
        examples=_named(examples),
        matter=DRAFT_INPUTS,
    )


def check(*, documents: list[dict[str, object]], examples: list[str] | None = None) -> str:
    named = "; ".join(f"{d.get('file')} ({d.get('set_type')}, set {d.get('set_number')})" for d in documents)
    return CHECK.format(
        documents=named, reading=READING, codes=", ".join(CHECKER_CODES), examples=_named(examples), matter=CHECK_INPUTS
    )
