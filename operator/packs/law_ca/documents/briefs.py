"""The drafter's and the checker's task for a kind of litigation document other than discovery responses.

Short on purpose. On 2026-12-06 a long instruction sheet caused most of a real draft's faults (one added
rule left 35 answers unwritten that the file held), so the general task says only: make this kind of
document for this matter, on the firm's base, after the firm's finished example of the same kind,
obeying every recorded rule, stating nothing the file does not support, highlighting what a person must
supply. The firm's examples carry the format and voice; both briefs name them, and the drafter copies each
paragraph's formatting from the example's paragraph of the same kind, which code checks
(documents/format_check.py, 2026-12-09). Each kind adds one short note of what it needs
that an example alone does not give (its plugin.py). No client, firm or matter is named here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from packs.law_ca.discovery.briefs import NOT_READ, READING
from packs.law_ca.documents.prepared import CHECK_INPUTS, DRAFT_INPUTS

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
    # What code decided (ask, answers, the order's lines: documents/planned.py) -> lines the drafter is told
    told: Callable[[str, dict[str, str], Sequence[Any]], str] | None = None


DRAFT = """\
You are making a first draft of a {words} for a law firm, as a careful paralegal would.

The firm's request, in the requester's own words: {ask}
{answers}
Your inputs folder holds base/ (the firm's base document), examples/ (the firm's finished documents; a
file's name says whose it is and what kind: {examples}), rules.txt (the firm's recorded rules, numbered) and
the matter, prepared by code:
{matter}
{not_read}

{reading}

Make this {words} for this matter. Build it on the firm's base. Follow the firm's finished example of the
same kind: the handling attorney's own first, then the firm's. Obey every rule in rules.txt. State nothing
the matter's file does not support. Highlight in yellow only what a person must supply. Build each Word
file with python-docx and put plain text in it; never write Word's XML as text. Keep the firm's formatting:
the base gives the caption and frame; make every other paragraph (a title, a heading, a numbered request,
its text, the body) by copying the paragraph properties (pPr) and run properties (rPr) of the same kind of
paragraph in an example, never with python-docx's add_paragraph and its default style, which loses the line
spacing and the underlining. Code checks both against the examples.
This kind also needs: {needs}{decided}

Write each document as a Word file (.docx) in your out folder, then result.json:
{{"documents": [{{"file": "<file name>"}}], "not_found": ["<anything you looked for and could not find>"],
  "notes": ["<anything the attorney should know>"], "need": null}}
When you must stop instead, write only result.json with "documents": [] and "need" set to one of:
{stops}.
Nothing goes to anyone.
{findings}"""

FINDINGS = """
A colleague read your earlier draft as the firm would and sent it back with these points. Your earlier
documents are in your inputs folder under earlier/. Write them again, fixing every one:
{lines}
"""

CHECK = """\
You are checking a first draft of a {words} for a law firm, independently of whoever wrote it.

Your inputs folder holds base/, examples/ (the firm's finished documents: {examples}), rules.txt (the firm's
recorded rules, numbered), draft/: {documents}, and of the matter:
{matter}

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


def _named(examples: list[str] | None) -> str:
    return "; ".join(examples) if examples else "none listed"


def draft(
    kind: Kind,
    *,
    ask: str,
    answers: dict[str, str],
    findings: list[dict[str, object]],
    examples: list[str] | None = None,
    plan: Sequence[Any] = (),
) -> str:
    """The drafter's task. ``plan``: the order's lines (documents/planned.py), which the kind's ``told`` reads."""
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
        not_read=NOT_READ,
        reading=READING,
        needs=kind.needs,
        decided=kind.told(ask, answers, plan) if kind.told else "",
        stops=_stops(kind),
        findings=found,
        examples=_named(examples),
        matter=DRAFT_INPUTS,
    )


# ---- a revision: the agent proposes changes as values; code writes them into the firm's file ------------

PROPOSE = """\
You are making a change a law firm asked for to documents it already has. Code keeps the documents and
writes every change into them itself: you write no Word file. You return only the changes, as values.

The firm's request, in the requester's own words: {ask}

Code read from the request that it asks to change these parts, and only these. Each is shown as the firm
has it now:
{targets}

Your inputs folder holds rules.txt (the firm's recorded rules, numbered), delivered/ (the documents as the
firm has them; read them, never write them) and the matter, prepared by code:
{matter}
{not_read}

{reading}

Write one change for each part above, and no other. Change only what the request asks of that part; keep
every other word of it as it is. State nothing the matter's file does not support, and obey every rule in
rules.txt.{exhibits}{whole}
{again}
Write changes.json into your out folder, and nothing else:
{{"changes": [{{"quote": "<the request's own words that ask for this change, copied exactly>",
  "file": "<the document's file name, as above>", "target": "<as above, e.g. item:7>",
  "part": "<as above: objections, answer, request or whole>",
  "kind": "<replace | shorten | add_sentence | caption_field | append_item | exhibit_add>",
  "text": "<the new text>", "cites": ["<a matter file a new fact or value is taken from>"]}}]}}
The kinds: "replace" gives the part's complete new text; "shorten" gives the part's complete new text,
shorter, saying nothing it did not; "add_sentence" gives only the sentences to add after the part's own;
"caption_field" gives the field's new value copied from the pleading "cites" names; "append_item" (an item
added at the end) gives "parts": {{"<each part the last item has>": "<its text>"}} instead of "text". Put a
paragraph break inside a text as a new line. Any figure, date or name you add must be in the request or in
a matter file you name in "cites".
Nothing goes to anyone.
"""

PROPOSE_WHOLE = """
The request corrects whole sets, so every item of each is shown above. Change only the items whose words the
correction touches, each with its complete new text (kind "replace"), and leave every other item out of
changes.json: an item left out stays exactly as the firm has it. Keep each item's number, its place and the
firm's form and voice; say the correction in the item's own words. Every change carries the same quote of the
request."""

PROPOSE_EXHIBITS = """
An exhibit the request asks for is cut by code from the matter's own file: give a change of kind
"exhibit_add" with "source": {"file": "<the matter file, a PDF>", "pages": [<page numbers, or "3-5">]},
for a new exhibit "thing": "<the request's own words naming it, e.g. the scene photos>", "responses":
[<the number of each response the request attaches it to>] and a "title" when the firm's index titles its
exhibits, and for an exhibit the firm already has, "exhibit": "<its
file name in delivered/>" and "mode": "append" or "replace". Code gives a new exhibit its label and its line
in the index; each response you change names exactly the new exhibits paired with it. Never build an exhibit
yourself."""

PROPOSE_LOCATED = """
The request named no part by heading or number, so a separate read located each of its asks, and code checked
that every place is the part's own words. Under each part above are the asks located in it and the words each
is about. Change each part only within those words (you may add words right after them); every other character
of the part stays exactly as it is, or code refuses the change. Make one change per part, for all the asks
located in it, and give it one of their quotes. Use kind "replace", "shorten" or "add_sentence"; where an ask
removes a paragraph target (para:N) entirely and its every word is located, kind "remove_unit" with no text."""

AGAIN = """
An earlier change to these parts was refused, for the reasons below. Write each of them again, meeting the
request exactly:
{lines}
"""

CHECK_CHANGES = """\
You are checking changes made to documents a law firm already has, independently of whoever proposed them.
Check only the changes below: each part as it was and as it would be. Nothing else in the documents is
yours to judge.

The firm's request, in the requester's own words: {ask}

Your inputs folder holds rules.txt (the firm's recorded rules, numbered) and, of the matter, text/: the text
of the matter files you are given (those the changes cite, or every one where the firm checks against the
whole file), page by page.

{reading}

The changes:
{changes}

For each change give one verdict:
"met": it does what its quote of the request asks, and nothing more;
"not_met": it does not do what its quote asks, or does only part of it;
"more_than_asked": it changes more than its quote asks;
"states_something_not_in_file": the new text states something the matter's file does not support;
"rule_broken": the new text breaks a rule in rules.txt (name its number in "say").
Write check.json into your out folder, and nothing else:
{{"changes": [{{"id": <the change's id>, "verdict": "<one of the five>", "say": "<one or two plain sentences>"}}]}}
Every change gets a verdict. Never end without check.json.

For a new exhibit, open its cut pages (the file under exhibits/ that its row names) and confirm from the
pages themselves that it is what the request's words name: a police report, scene photographs, a bill from
that provider. "met" only when the pages show it, "not_met" when they show something else, and in "say" one
sentence of what the pages show. A file name proves nothing.
"""


def _shown(text: str) -> str:
    return "\n".join(f"    | {line}" for line in (text or "(empty)").splitlines() or ["(empty)"])


def _located(t: dict[str, object]) -> str:
    """The asks a separate read located in a part, and the words each is about (revise/located.py)."""
    if "located" not in t:
        return ""
    asks = "; ".join(f'"{q}"' for q in t.get("asks") or [])  # type: ignore[union-attr]
    words = "\n".join(f"    > {w}" for w in t.get("located") or [])  # type: ignore[union-attr]
    return f"\n  asks located here: {asks}\n  the words they are about:\n{words}"


def propose(
    *,
    ask: str,
    targets: list[dict[str, object]],
    exhibits: bool = False,
    again: list[dict[str, object]] | None = None,
    whole: bool = False,
) -> str:
    """The one paid run of a revision: the request, the parts code pinned with their current text, the rules.
    ``targets``: {file, target, part, label, text} each; ``again``: {target, file, part, why} each, a re-ask."""
    shown = "\n".join(
        f"- file {t['file']}, target {t['target']}, part {t['part']} ({t.get('label') or t['target']}):\n"
        f"{_shown(str(t.get('text') or ''))}" + _located(t)
        for t in targets
    )
    lines = "\n".join(f"- {a['file']} {a['target']} {a['part']}: {a['why']}" for a in again or [])
    return PROPOSE.format(
        ask=ask,
        targets=shown,
        not_read=NOT_READ,
        reading=READING,
        exhibits=PROPOSE_EXHIBITS if exhibits else "",
        whole=(PROPOSE_WHOLE if whole else "") + (PROPOSE_LOCATED if any("located" in t for t in targets) else ""),
        again=AGAIN.format(lines=lines) if again else "",
        matter=DRAFT_INPUTS,
    )


CHECK_WHOLE = """
Then judge the request as a whole, not change by change. Read every sentence of it, greetings and asides too:
does it ask for any change to the documents that none of the changes above makes, wholly or in part? Add to
check.json, beside "changes": "request": {"verdict": "complete" or "missing", "say": "<what is asked and not
made; empty when complete>"}. "complete" only when every change the request asks for is made above.
"""


def check_changes(*, ask: str, changes: list[dict[str, object]], whole: bool = False) -> str:
    """The checker of a revision: only the changed parts, before and after, one verdict per change."""
    shown = "\n".join(
        f"- id {c['id']}: {c['file']} {c['target']} {c['part']} ({c['kind']}); its quote of the request: "
        f'"{c["quote"]}"'
        + "".join(f' and "{q}"' for q in c.get("also") or [])  # type: ignore[union-attr]
        + f"\n  BEFORE:\n{_shown(str(c['before']))}\n  AFTER:\n{_shown(str(c['after']))}"
        for c in changes
    )
    return CHECK_CHANGES.format(ask=ask, reading=READING, changes=shown) + (CHECK_WHOLE if whole else "")


def check(kind: Kind, *, documents: list[dict[str, object]], examples: list[str] | None = None) -> str:
    named = "; ".join(str(d.get("file")) for d in documents)
    also = f" {kind.check_also}" if kind.check_also else ""
    return CHECK.format(
        words=kind.words,
        documents=named,
        reading=READING,
        codes=", ".join(CHECKER_CODES),
        also=also,
        examples=_named(examples),
        matter=CHECK_INPUTS,
    )
