"""The demand's words to each agent run: transcribe, read the bills, take notes, draft, check, check a report.

Every content decision is code's before a run starts (packs/law_ca/demand/job.py, the lay-out in
jobs/demand/workspace_layout.py): whether the file can carry a demand, pre-suit or litigation, who signs, the
amount demanded, the record's fields, which documents are behind the privilege wall, which bill amounts are
admitted and their total. So the runs only transcribe, read bills, take notes and write prose; each brief
says what code already decided and never asks the agent to decide it again. No client, firm or matter is
named here.
"""

from __future__ import annotations

from packs.law_ca.demand import fill
from packs.law_ca.discovery.briefs import READING
from packs.law_ca.documents import briefs as general

TRANSCRIBE = """\
You are transcribing pages of a law firm's matter file that have no text layer, as a careful typist would.

Your inputs folder holds scan/ (the files) and pages.json: for each file, its id, its path under scan/ and
the pages to transcribe ("all", or page numbers). Transcribe exactly what each page shows, word for word,
including every email header line (From, Sent, To, Cc, Subject) as printed. Judge nothing, summarise
nothing, leave out nothing you can read; write [illegible] for a word you cannot read.

For each file write <id>.txt in your out folder: each page you transcribed as a line "[p.N]" (its page
number) followed by its text. A page that shows nothing readable is its "[p.N]" line alone.
{reading}
Nothing goes to anyone.
"""

BILLS = """\
You are reading a law firm's matter file for medical bills, as a careful billing clerk would.

Your inputs folder holds docs/ (this batch's documents as text, page by page "[p.N]") and docs.json (each
document's file name, as you must write it). Another clerk reads the same documents separately; code keeps
only what the two of you agree on, so copy, never estimate or add up.

Write bills.json in your out folder:
{{"bills": [{{"provider": "<the billing provider, as the bill names it>", "from": "<first date of service,
  MM/DD/YYYY>", "to": "<last date of service, or null>", "amount": "<the amount billed, as printed>",
  "file": "<the document's file name from docs.json>", "page": <the page number>}}],
 "providers": [{{"name": "<a medical provider any document names: a treating provider, a referral, an
  order>", "file": "<the document's file name>"}}]}}
One bill row per charge line or per bill total, as the bill itself states it, never both for the same
charge. A balance, a payment or an adjustment is not a charge. Nothing goes to anyone.
"""

NOTES = """\
You are taking notes on part of a large law firm matter file for the person who will draft a demand letter.

Your inputs folder holds docs/ (this part's documents as text, page by page "[p.N]") and docs.json. Write
notes.md in your out folder: the facts a demand rests on (the incident and liability, each injury and its
treatment, each provider and the dates of care, work missed, what the carrier has said), each with the
document's file name and page it comes from, "(file, p. N)". Copy dates, names and amounts exactly. Leave
out nothing a demand would use and state nothing the documents do not say. Nothing goes to anyone.
"""

DRAFT = """\
You are making a first draft of a demand letter to resolve a claim within the policy limits, for a law
firm, as a careful paralegal would.

The firm's request, in the requester's own words: {ask}
{answers}
Your inputs folder holds docs/ and docs.json (the matter's documents as text, page by page "[p.N]";
documents behind the privilege wall are not among them), notes/ (cited notes on a large file, when there
are any), matter.json (what code decided about this demand), base/ (the firm's base document), examples/
(the firm's finished demands of this kind: {examples}) and rules.txt (the firm's recorded rules, numbered).

{reading}

Code has decided, and you never decide again: whether this file can carry a demand, whether it is a
pre-suit or a litigation demand (matter.json "variant"), who signs it, the amount demanded and the bills. matter.json gives the bills table: write every charge as
it gives it, a charge marked with no admitted amount as a highlighted blank in yellow, and the total as it
gives it; write no other medical amount. Write these tokens exactly, each as one piece of text, wherever the
letter names that field, and never the value: {tokens}. Code writes each value from the matter record.

Make the letter for this matter on the firm's base, following the firm's finished example: the handling
attorney's own first, then the firm's. Obey every rule in rules.txt. State nothing the documents do not
support. Build the Word file with python-docx and put plain text in it; never write Word's XML as text.

Write the letter in your out folder under exactly the file name matter.json gives as "letter_file", then
result.json:
{{"documents": [{{"file": "<that file name>"}}], "not_found": ["<anything you looked for and could not find>"],
  "notes": ["<anything the attorney should know>"], "need": null}}
When the base or the finished example is missing or unusable, write only result.json with "documents": []
and "need": "example_needed".
Nothing goes to anyone.
{findings}"""

CHECK = """\
You are checking a first draft of a demand letter for a law firm, independently of whoever wrote it.

Your inputs folder holds docs/ and docs.json (the matter's documents as text), notes/ when there are any,
matter.json (what code decided: the variant, the bills table and its total, the drafting date), base/,
examples/ (the firm's finished demands: {examples}), rules.txt (the firm's recorded rules, numbered) and draft/: {documents}

{reading}

Read the letter as the firm would, beside its examples. What code decided in matter.json is settled: never
send back the bills' amounts, the amount demanded, the signer or the record's fields. Check every rule in
rules.txt by its number, and every fact the letter states against the documents.
Write check.json even when you could not read all of it. Write check.json into your out folder, and nothing
else:
{{"documents": [{{"file": "<draft file name>", "requests": [],
   "document_findings": [{{"code": "<code>", "rule": <rule number or null>, "say": "<what to fix>"}}]}}]}}
An empty document_findings means the letter is fit to send. Each code is one of: {codes}.
"""

COVERAGE_CHECK = """\
You are checking a report a law firm will read, independently of whoever wrote it. Code wrote it from the
matter's documents: it says the file cannot yet carry a demand to the liability carrier, and why.

Your inputs folder holds report.md (the report) and docs/ with docs.json (the matter's documents as text).
Each line of the report quotes or names the document it comes from. Read each quoted document and say
whether the report misreads it: a denial that is not one, a settlement that has not happened, a carrier
letter that is not the carrier's, a lawsuit that was not filed. You add no fact and rewrite nothing.

Write check.json in your out folder:
{{"disputed": <true when any line of the report misreads its document, else false>,
  "lines": [{{"line": "<the report's line, copied>", "why": "<one sentence>"}}]}}
Nothing goes to anyone.
"""


def tokens() -> str:
    return "; ".join(f"{token} ({fill.FIELD_WORDS[field]})" for field, token in fill.TOKENS.items())


def _named(examples: list[str] | None) -> str:
    return "; ".join(examples) if examples else "none listed"


def draft(
    *, ask: str, answers: dict[str, str], findings: list[dict[str, object]], examples: list[str] | None = None
) -> str:
    """The drafter's task; ``findings`` (a revision's) are the general job's own lines; ``examples`` names the
    firm's finished demands the document job found (documents/job.py ``_example_names``)."""
    said = "".join(f"The firm answered your earlier question ({c}): {a}\n" for c, a in sorted(answers.items()))
    lines = "\n".join(
        f"- {f.get('file')}: {f.get('code')}"
        + (f" (rule {f['rule']})" if f.get("rule") else "")
        + (f". The reviewer says: {f['say']}" if f.get("say") else "")
        for f in findings
    )
    return DRAFT.format(
        ask=ask, answers=said, reading=READING, tokens=tokens(), examples=_named(examples),
        findings=general.FINDINGS.format(lines=lines) if findings else "",
    )  # fmt: skip


def check(*, documents: list[dict[str, object]], examples: list[str] | None = None) -> str:
    named = "; ".join(str(d.get("file")) for d in documents)
    return CHECK.format(
        documents=named, reading=READING, codes=", ".join(general.CHECKER_CODES), examples=_named(examples)
    )
