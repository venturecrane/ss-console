"""The drafter's and the checker's task for a kind of litigation document other than discovery responses.

Short on purpose. On 2026-12-06 a long instruction sheet caused most of a real draft's faults (one added
rule left 35 answers unwritten that the file held), so the general task says only: make this kind of
document for this matter, on the firm's base, after the firm's finished example of the same kind,
obeying every recorded rule, stating nothing the file does not support, highlighting what a person must
supply. The firm's examples carry the format and voice. Each kind adds one short note of what it needs
that an example alone does not give (its plugin.py). No client, firm or matter is named here.
"""

from __future__ import annotations

from dataclasses import dataclass

from packs.law_ca.discovery.briefs import NOT_READ, READING

#: What the checker of any of these kinds may name; anything else is kept as unclassified.
CHECKER_CODES = (
    "not_on_firm_base",
    "not_like_examples",
    "rule_broken",
    "states_something_not_in_file",
    "left_for_attorney",
    "missing_part",
    "could_not_read",
)


@dataclass(frozen=True)
class Kind:
    """One kind of document as the agents are told it."""

    words: str  # how the kind is said: "mediation brief"
    needs: str  # what this kind needs that an example alone does not give
    questions: dict[str, str]  # each question the drafter may stop on -> when to stop on it
    check_also: str = ""  # what the checker of this kind confirms beside the general reading
    counted: bool = False  # result.json gives each document's count_asked and count_written


DRAFT = """\
You are making a first draft of a {words} for a law firm, as a careful paralegal would.

The firm's request, in the requester's own words: {ask}
{answers}{revising}
Your inputs folder holds matter/ (every file on the matter), base/ (the firm's base document), examples/
(the firm's finished documents; a file's name says whose it is and what kind) and rules.txt (the firm's
recorded rules, numbered).
{not_read}

{reading}

Make this {words} for this matter. Build it on the firm's base. Follow the firm's finished example of the
same kind: the handling attorney's own first, then the firm's. Obey every rule in rules.txt. State nothing
the matter's file does not support. Highlight in yellow only what a person must supply. Build each Word
file with python-docx and put plain text in it; never write Word's XML as text.
This kind also needs: {needs}

Write each document as a Word file (.docx) in your out folder, then result.json:
{{"documents": [{{"file": "<file name>"}}], "not_found": ["<anything you looked for and could not find>"],
  "notes": ["<anything the attorney should know>"], "need": null}}
When you must stop instead, write only result.json with "documents": [] and "need" set to one of:
{stops}.
Nothing goes to anyone.
{findings}"""

REVISING = """
This is a revision. delivered/ holds the documents the firm already has, as it has them now, and the
request above is the firm's change. Revise those documents: make the change the request asks, keep
everything it does not change, and keep each document's file name as it is in delivered/. In result.json,
give each document that replaces one in delivered/ "revises": "<its file name in delivered/>".
A name ending "(filed copy N of M)" means the matter holds separate filed documents of one name, which may
hold different text: revise each one the change applies to, and give "revises" its exact name in
delivered/, the copy ending included.
"""

FINDINGS = """
A colleague read your earlier draft as the firm would and sent it back with these points. Your earlier
documents are in your inputs folder under earlier/. Write them again, fixing every one:
{lines}
"""

CHECK = """\
You are checking a first draft of a {words} for a law firm, independently of whoever wrote it.

Your inputs folder holds matter/, base/, examples/ (the firm's finished documents), rules.txt (the firm's
recorded rules, numbered) and draft/: {documents}

{reading}

Read each draft document as the firm would, beside its examples, and send back whatever would make the
firm return it. Check every rule in rules.txt by its number.{also}
Write check.json even when you could not read all of a document: name what you could not read with
could_not_read. Never end without it.

Write check.json into your out folder, and nothing else:
{{"documents": [{{"file": "<draft file name>", "requests": [],
   "document_findings": [{{"code": "<code>", "rule": <rule number or null>, "say": "<what to fix>"}}]}}]}}
An empty document_findings means the document is fit to send. Each code is one of: {codes}.
"say" is for the person who wrote the draft: one or two plain sentences on what is wrong and where in the
matter's file the right answer is.
"""


def _stops(kind: Kind) -> str:
    asks = {"example_needed": "the base or the finished example is missing or unusable", **kind.questions}
    return "; ".join(f'"{code}" ({when})' for code, when in asks.items())


def draft(
    kind: Kind, *, ask: str, answers: dict[str, str], findings: list[dict[str, object]], revising: bool = False
) -> str:
    said = "".join(f"The firm answered your earlier question ({c}): {a}\n" for c, a in sorted(answers.items()))
    lines = "\n".join(
        f"- {f.get('file')}: {f.get('code')}"
        + (f" (rule {f['rule']})" if f.get("rule") else "")
        + (f". The reviewer says: {f['say']}" if f.get("say") else "")
        for f in findings
    )
    found = FINDINGS.format(lines=lines) if findings else ""
    return DRAFT.format(
        words=kind.words,
        ask=ask,
        answers=said,
        revising=REVISING if revising else "",
        not_read=NOT_READ,
        reading=READING,
        needs=kind.needs,
        stops=_stops(kind),
        findings=found,
    )


def check(kind: Kind, *, documents: list[dict[str, object]]) -> str:
    named = "; ".join(str(d.get("file")) for d in documents)
    also = f" {kind.check_also}" if kind.check_also else ""
    return CHECK.format(words=kind.words, documents=named, reading=READING, codes=", ".join(CHECKER_CODES), also=also)
