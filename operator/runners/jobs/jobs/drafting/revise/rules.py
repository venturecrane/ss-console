"""The firm's standing rules made in its filed discovery responses: the model
names values, code writes the words.

A rule in force (``wording_rules_store.applicable`` for ``discovery_response``,
frozen in the job by ``firm_wording``) becomes a checklist item whose source is
the rule's id, not a quote from the request (``checklist.rule_items``). Its
PHRASES are the firm's exact words for it: the rule's ``phrases`` when the
store carries them, else every quoted passage in its wording ("respond with
'After a diligent search ...'"). A rule with no phrase is never applied: code
has no words of the firm's to write, and the note says so.

Per document, one model call reads the responses and returns VALUES only::

    {"values": [{"request": "4", "rule": "<rule id>", "action": "replace" | "start" | "end" | "conflict",
                 "phrase": <1-based number of the rule's phrase>,
                 "sentence": "<replace only: the response's own sentence, copied exactly>",
                 "exhibits": ["<a phrase ending at 'Exhibit' only: each exhibit's title as the index lists it>"],
                 "why": "<conflict only: what in the response the rule would contradict>"}]}

Code keeps a value only when its request is one of the document's responses,
its rule is in force, its phrase exists, and a replaced sentence is in that
response's own paragraphs exactly once and is one whole sentence of it, with
at most a bare transition beside it (:func:`cut_problem`, the firm-rules
stage's removal guard: a rule never cuts words it did not name, and
:func:`apply` checks it again on the blocks as they stand). A refused answer is
asked for once more, told what failed; failing again, nothing is filed. A
``conflict`` is never applied: the response as staff wrote it stands, and the
job's notes name it.

EXHIBIT LETTERS ARE CODE'S (2026-11-23). The firm's production phrase ends
"which can be found at Exhibit", and it was written with no letter at all. The
model now names the exhibit by its TITLE as the document's own index lists it,
never by letter (a lone letter is refused), and code fills the letter from that
index when the response is made (``target.fill``); a title the index does not
hold exactly once leaves that response as filed, named in the notes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..verify.items import parse_json
from ..paper import target as tg
from ..rulebook import parts as parts_mod

Ask = Callable[[str, str, str, int], str]
STAGE = "revise-values"
MAX_TOKENS = 8_000
#: A model's output is priced at about five times its input (``core.OUTPUT_WEIGHT``).
OUTPUT_WEIGHT = 5
#: An answer's size per response it could name, for the projection.
ANSWER_CHARS_PER_RESPONSE = 240
_QUOTED = re.compile(r"[\"“]([^\"“”]{12,600})[\"”]")


def phrases(rule: dict[str, Any]) -> list[str]:
    """The firm's exact words for a rule, in its order; [] when it carries none."""
    own = rule.get("phrases")
    if isinstance(own, list) and all(isinstance(p, str) and p.strip() for p in own) and own:
        return [" ".join(p.split()) for p in own]
    found = _QUOTED.findall(" ".join(str(w) for w in rule.get("wording") or []))
    return list(dict.fromkeys(" ".join(p.split()) for p in found))


#: Where a value puts the firm's phrase.
ACTIONS = ("replace", "start", "end")


@dataclass(frozen=True)
class Value:
    """Where one rule's phrase goes in one response. ``phrase`` is the firm's
    exact words (:func:`check` resolves the model's choice to them). ``exhibits``
    are the titles, as the document's index lists them, of the exhibits a
    phrase ending at "Exhibit" points to: code turns them into letters (``target.fill``)."""

    request: str
    rule: str
    action: str
    phrase: str
    sentence: str = ""
    exhibits: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "exhibits", tuple(str(t) for t in self.exhibits))

    def to_dict(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "rule": self.rule,
            "action": self.action,
            "phrase": self.phrase,
            "sentence": self.sentence,
            "exhibits": list(self.exhibits),
        }


def holds(doc: tg.Document, v: Value) -> list[int]:
    """The editable blocks of ``v``'s response holding its sentence exactly."""
    r = doc.by_number().get(v.request)
    if r is None:
        return []
    return [i for i in r.editable if v.sentence and v.sentence in doc.blocks[i]]


def _bare(phrase: str) -> str:
    """The phrase as the already-says-this check reads it: end punctuation off,
    so "... Exhibit B" in a response is the phrase "... Exhibit B." already."""
    return " ".join(phrase.split()).rstrip(" .;,")


#: Why a replace is refused: the sentence it names is not in the response once.
NOT_IN = "the sentence it replaces is not in the response as filed now"
#: Why a replace is refused: its words are not whole sentences of the response.
PART_OF = "the words it replaces are part of a sentence, not the whole of one"
#: Why a replace is refused: it would cut a sentence the rule did not name.
SAYS_MORE = "the words it replaces say more than the one sentence the rule takes the place of"
#: End punctuation a copied sentence may leave off (``_place`` keeps it).
_END = " .;,"


def cut_problem(doc: tg.Document, blocks: list[str], r: tg.Response, sentence: str) -> str:
    """Empty when replacing ``sentence`` in response ``r`` (as ``blocks`` hold it
    now) cuts only the one sentence it names, else why not. The firm-rules
    stage's removal guard (``rulebook.parts.asked``), the one implementation
    for both paths: beside the sentence named, a replace may cut only a
    transition with no answer behind it ("Without waiving,"). Never part of a
    sentence, never a second one: review 2026-12-04, a "sentence" spanning the
    objection and the answer replaced both with the firm's objection, and the
    answer was gone."""
    at = [i for i in r.editable if sentence and blocks[i].count(sentence) == 1]
    if len(at) != 1:
        return NOT_IN
    i = at[0]
    a = blocks[i].find(sentence)
    b = a + len(sentence)
    now = tg.Document(list(blocks), doc.responses, doc.index, doc.notes)
    hit = [p for p in parts_mod.item_parts(now, r, None) if p.block == i and p.at < b and a < p.at + len(p.text)]
    if not hit or any(p.at < a or blocks[i][b : p.at + len(p.text)].strip(_END) for p in hit):
        return PART_OF
    named = next((p for p in hit if parts_mod.asked([p], set(), "") is None), None)
    return "" if parts_mod.asked(hit, {named} if named else set(), "") is not None else SAYS_MORE


def _place(doc: tg.Document, blocks: list[str], r: tg.Response, v: Value, phrase: str) -> str:
    """``phrase`` placed in ``blocks`` as ``v`` says; "" when placed, else why not."""
    if v.action == "replace":
        why = cut_problem(doc, blocks, r, v.sentence)
        if why:
            return f"{why}; left as filed"
        at = [i for i in r.editable if blocks[i].count(v.sentence) == 1]
        after = blocks[at[0]].split(v.sentence, 1)[1][:1]
        if after and after in ".;," and phrase.endswith("."):
            phrase = phrase[:-1]  # the sentence's own end punctuation stays
        blocks[at[0]] = blocks[at[0]].replace(v.sentence, phrase, 1)
    elif v.action == "start":
        if not r.body:
            return "the response has no paragraph to start"
        blocks[r.body[0]] = f"{phrase} {blocks[r.body[0]]}"
    else:
        i = r.editable[-1]
        blocks[i] = f"{blocks[i]} {phrase}"
    return ""


def apply(doc: tg.Document, values: list[Value]) -> tuple[tg.Document, list[str], list[str]]:
    """``values`` made in ``doc``: (the revised document, what was made, what
    could not be). A response that already carries a phrase is left as filed;
    a replace whose sentence is not in exactly one of its blocks is not made
    (the staff may have rewritten it since); a phrase whose exhibit the index
    does not name exactly once is not made (``exhibit_unresolved``)."""
    blocks = list(doc.blocks)
    did: list[str] = []
    skipped: list[str] = []
    by = doc.by_number()
    for v in values:
        r = by.get(v.request)
        if r is None or not r.editable:
            skipped.append(f"{v.request} ({v.rule}): the response has no paragraph of its own to carry it")
            continue
        phrase, why = tg.fill(doc, v.phrase, v.exhibits)
        if why:
            skipped.append(f"{v.request} ({v.rule}): {tg.EXHIBIT_UNRESOLVED}: {why}; left as filed")
            continue
        here = "\n\n".join(blocks[i] for i in r.editable)
        if _bare(phrase) in " ".join(tg.plain(here).split()):
            skipped.append(f"{v.request} ({v.rule}): already reads as the rule says; left as filed")
            continue
        why = _place(doc, blocks, r, v, phrase)
        if why:
            skipped.append(f"{v.request} ({v.rule}): {why}")
            continue
        did.append(f"{v.request} ({v.rule}): {v.action}")
    new = tg.Document(blocks, [tg.Response(**vars(x)) for x in doc.responses], doc.index, doc.notes)
    return new, did, skipped


@dataclass(frozen=True)
class Conflict:
    request: str
    rule: str
    why: str


SYSTEM = (
    "You read discovery responses a law firm has already filed, and the firm's standing rules for them, and say "
    "where each rule applies. You never write wording: code writes the firm's exact phrase. Return ONLY a JSON "
    'object {"values": [...]}, one entry per response a rule applies to: {"request": <the response number as '
    'headed>, "rule": <the rule id>, "action": "replace" | "start" | "end" | "conflict", "phrase": <the number of '
    "the rule's phrase that fits this response>, \"sentence\": <for replace: the response's own sentence the phrase "
    'takes the place of, copied character for character>, "why": <for conflict: one sentence>}. "start" puts the '
    'phrase before the response\'s first paragraph (an objection), "end" after its last. Use "conflict" when the '
    "phrase would contradict what the response says (for example, it says documents will be produced and the "
    "phrase says none exist): code then leaves the response as written. Leave out a response no rule touches and "
    "one that already says what the rule says. Never name a request that is not in the document. When the phrase "
    'you choose ends at "Exhibit", add "exhibits": [<the title of each exhibit the response\'s documents are in, '
    "copied from the document's index of exhibits>]; never a letter, code fills the letter from the index."
)


def user(rules: list[dict[str, Any]], doc: tg.Document, problems: list[str] | None = None) -> str:
    lines = ["THE FIRM'S STANDING RULES:"]
    for r in rules:
        lines.append(f"\n[rule {r['rule_id']}] " + " ".join(str(w).strip() for w in r["wording"]))
        lines += [f"  phrase {n}: {p}" for n, p in enumerate(phrases(r), 1)]
    titles = doc.exhibit_titles()
    lines.append("\nTHE DOCUMENT'S INDEX OF EXHIBITS (titles):")
    lines += [f"- {t}" for t in titles] or ["(the document has no index of exhibits)"]
    lines.append("\nTHE DOCUMENT'S RESPONSES:")
    for resp in doc.responses:
        lines.append(f"\n=== REQUEST {resp.number} ===\n{doc.request_of(resp)}")
        lines.append(f"--- RESPONSE {resp.number} ---\n{doc.text_of(resp)}")
    if problems:
        lines.append("\nYOUR LAST ANSWER WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems))
    return "\n".join(lines) + "\n"


def check(raw: Any, rules: list[dict[str, Any]], doc: tg.Document) -> tuple[list[Value], list[Conflict], list[str]]:
    """(values, conflicts, problems): every problem named, nothing kept on a guess."""
    got = raw.get("values") if isinstance(raw, dict) else None
    if not isinstance(got, list):
        return [], [], ['the answer is an object {"values": [...]}']
    by_rule = {str(r["rule_id"]): phrases(r) for r in rules}
    values: list[Value] = []
    conflicts: list[Conflict] = []
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    for n, v in enumerate(got, 1):
        if not isinstance(v, dict):
            problems.append(f"value {n} is an object")
            continue
        req, rid, act = str(v.get("request") or "").strip(), str(v.get("rule") or "").strip(), v.get("action")
        where = f"value {n} (request {req}, rule {rid})"
        if req not in doc.by_number():
            problems.append(f"{where}: request {req!r} is not one of this document's responses")
            continue
        if rid not in by_rule:
            problems.append(f"{where}: rule {rid!r} is not one of the rules listed")
            continue
        if (req, rid) in seen:
            problems.append(f"{where}: one entry per request and rule")
            continue
        seen.add((req, rid))
        if act == "conflict":
            conflicts.append(Conflict(req, rid, " ".join(str(v.get("why") or "").split())[:300]))
            continue
        if act not in ACTIONS:
            problems.append(f"{where}: action is one of {[*ACTIONS, 'conflict']}")
            continue
        k = v.get("phrase")
        if not (isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= len(by_rule[rid])):
            problems.append(f"{where}: phrase is a number from 1 to {len(by_rule[rid])}")
            continue
        sentence = str(v.get("sentence") or "") if act == "replace" else ""
        exhibits, bad = _exhibits(v.get("exhibits"), by_rule[rid][k - 1])
        if bad:
            problems.append(f"{where}: {bad}")
            continue
        value = Value(req, rid, str(act), by_rule[rid][k - 1], sentence, exhibits)
        if act == "replace" and len(holds(doc, value)) != 1:
            problems.append(f"{where}: the sentence is not copied exactly from that response's own paragraphs")
            continue
        cut = cut_problem(doc, doc.blocks, doc.by_number()[req], sentence) if act == "replace" else ""
        if cut:
            problems.append(f"{where}: {cut}: copy only the one sentence the phrase takes the place of")
            continue
        values.append(value)
    return values, conflicts, problems


_LETTER = re.compile(r"^(?:exhibits?\s+)?[A-Z]$", re.I)


def _exhibits(raw: Any, phrase: str) -> tuple[tuple[str, ...], str]:
    """(the exhibit titles a value names, "") or ((), what is wrong). Only a
    phrase that ends at "Exhibit" takes titles; a letter is never accepted. No
    titles (a document with no index code can read) is not refused here: the
    response is then left as filed and named (``target.fill``), so one
    unreadable index never fails every other document's revision."""
    if not tg.has_slot(phrase) or raw is None or raw == []:
        return (), ""
    if not (isinstance(raw, list) and all(isinstance(t, str) and t.strip() for t in raw)):
        return (), 'the phrase ends at "Exhibit": "exhibits" is a list of the exhibits\' titles from the index'
    if any(_LETTER.match(t.strip()) for t in raw):
        return (), "name each exhibit by its title as the index lists it, never by its letter"
    return tuple(" ".join(t.split()) for t in raw), ""


def ask_values(rules: list[dict[str, Any]], doc: tg.Document, ask: Ask) -> tuple[list[Value], list[Conflict]]:
    """The values for one document; ``ValuesRefused`` after the one retry."""
    problems: list[str] | None = None
    for _ in range(2):
        raw = parse_json(ask(STAGE, SYSTEM, user(rules, doc, problems), MAX_TOKENS))
        values, conflicts, problems = check(raw, rules, doc)
        if not problems:
            return values, conflicts
    raise ValuesRefused(problems or ["no answer"])


class ValuesRefused(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:480])
        self.problems = problems


def plan_chars(rules: list[dict[str, Any]], doc: tg.Document) -> int:
    """One document's calls, priced before any: its read and the one retry."""
    asked = len(SYSTEM) + len(user(rules, doc))
    answer = OUTPUT_WEIGHT * ANSWER_CHARS_PER_RESPONSE * len(doc.responses)
    return 2 * (asked + answer)


def writable(rules: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the rules code can write, the rules with no phrase of the firm's)."""
    return [r for r in rules if phrases(r)], [r for r in rules if not phrases(r)]


def revise_one(
    base_md: str,
    filed: Path,
    values: list[Value],
    out: Path,
    cls: str,
    fmt: dict[str, Any] | None,
    set_type: str | None = None,
    revised: tuple[str, ...] = (),
) -> dict[str, Any]:
    """The values made in the filed file at ``out``, proven by the change's one
    proof (``carry.prove``: only the responses they name change, every other
    part as filed; ``fmt`` None: a rehearsal without the firm's inputs, no
    format check). Raises ``set_units.Refused`` or the job's hold."""
    from ..paper import carry

    doc = tg.read(base_md, set_type)
    new, did, skipped = apply(doc, values)
    allowed = {v.request for v in values}
    rec = carry.prove(
        doc.md, filed, new.md, out, allowed, index_ok=False, cls=cls, fmt=fmt, set_type=set_type, revised=revised
    )
    return {"did": did, "skipped": skipped, **rec}


def to_json(values: list[Value], conflicts: list[Conflict]) -> str:
    return json.dumps({"values": [v.to_dict() for v in values], "conflicts": [vars(c) for c in conflicts]}, indent=1)


def from_json(text: str) -> tuple[list[Value], list[Conflict]]:
    doc = json.loads(text)
    return [Value(**v) for v in doc["values"]], [Conflict(**c) for c in doc["conflicts"]]
