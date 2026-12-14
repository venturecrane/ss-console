"""A revision request that names no heading, item or quote: its asks located in the documents by a declared
read, checked by code, and every change held to the words located for it.

Attorneys ask in their own words ("take out the deposition cites throughout", "tone down the part about
fault", "add the new offer after the medical specials"). named.py reads a target only from words code can
pin (a number, a heading, a quote); a request in plain words pins nothing and was held ``revise_not_pinned``
(2026-12-14: a brief's revision with four asks and no heading). The rule here is general: no list of
phrasings, no request-by-request case.

LOCATE (one agent run, ``locate``, before the propose run): the run reads the request and the delivered
documents as numbered units, and returns located.json::

    {"asks": [{"quote": "<the request's own words for one change>", "everywhere": true|false,
               "places": [{"file": "<file>", "target": "para:12", "words": "<the unit's own words the change is about>"}]}],
     "no_change": ["<request words that ask for no change: a greeting, a thank-you>"],
     "unclear": "<empty, or why some ask's place cannot be told>"}

CODE CHECKS what it returned (``parse``), and holds the job for SMD under ``revise_not_pinned`` (the firm is
asked nothing) when any fails: ``unclear`` is not empty (an ambiguous place is never guessed); a quote is not
the request's own words; together the quotes leave a word of the request in no ask and no ``no_change``; a
``no_change`` entry is not whole clauses or states a figure, date, number, quotation or citation; a place is
no section, paragraph or item of a delivered document (the notes for the attorney never are); a place's words
are not that unit's own words, in a row. On a response, code reads which part the words stand in (its
objections or its answer), and the change must write that part, as a pinned item's must. An ask marked
``everywhere`` ("throughout", "every", "all of them") is completed by code: every other unit holding the same
located words becomes a place of it too. Whether every ask is made is judged on the whole request by the check
(flow.py ``_failures``): a ``missing`` verdict holds the job, so a partial revision is never filed.

THE CHANGES (``admit``) the propose run then makes are one per located unit, each carrying the quote of an
ask that located it, of a kind that rewrites words (replace, shorten, add_sentence). Each is checked by code
(``outside``): the unit's text outside the union of its located words (widened to the punctuation and spaces
beside them, never past a paragraph) is the same, character for character, in the same order. A change that
moves anything else is refused (``revise_change_refused``) and nothing is filed. New content a change brings
(a figure, a date, a quotation of an exhibit, a name) is held, as every replace's is, to the request's words,
the part's own or a matter file the change cites (changes.facts_problem). prove.py then proves, from the
written Word file, that nothing outside the changed units moved.

A request code CAN pin on a document of headed prose (a heading, a quote) is located too, so every other ask
in it is found as well; each unit code pinned must be among the located ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import models
from packs.law_ca.documents.revise import apply as apply_mod
from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import named
from packs.law_ca.documents.revise import units as units_mod

#: The units an ask may be located in: prose and items. A caption field, the signature block and the exhibit
#: index have their own rules (named.py, changes.py) and are never located.
KINDS = ("section", "paragraph", "item")
#: The changes a located ask may make: rewrites of words, never a caption, an appended item or an exhibit.
CHANGE_KINDS = ("replace", "shorten", "add_sentence", "remove_unit")
MAX_PLACES = 120
OUT = "located.json"
CALL = "locate"
#: The locate run's own time limit and spend ceiling (each kind's draft step allows for it beside its runs).
TIMEOUT_S = 600
CEILING_MICROS = 1_500_000


class Unlocated(Exception):
    """The asks could not be located by code's rules: held for SMD, never a question to the firm."""

    code = named.NOT_PINNED

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Place:
    file: str
    target: str
    words: str
    #: The part of the unit the words stand in, read by code (``part_of``): a response's objections or its
    #: answer, or the whole (prose, a propounded item, or words in both of a response's parts).
    part: str = "whole"


@dataclass(frozen=True)
class Ask:
    quote: str
    places: tuple[Place, ...]
    everywhere: bool = False


# ---- when a request is located -----------------------------------------------------------------------------


def _prose_pins(pinned: list[named.Target], docs: dict[str, Any]) -> bool:
    """Every unit code pinned is a section or paragraph of a document of headed prose (a heading or a quote)."""
    return bool(pinned) and all(
        docs[t.file].shape != "items" and t.unit.startswith(("section:", "para:")) and not t.may_keep for t in pinned
    )


def wanted(request: str, docs: dict[str, Any]) -> tuple[bool, list[named.Target], named.Unpinned | None]:
    """(locate?, the targets code pinned, the stop code gave). A request is located when code's pin names
    nothing it can read (``revise_not_pinned``, never a formatting request) or names only headed prose; any
    other stop (a renumbering, a number in no document, the whole document again) stays the stop it was."""
    try:
        pinned = named.pin(request, docs)
    except named.Unpinned as exc:
        located = exc.code == named.NOT_PINNED and bool(docs) and not named._FORMATTING.search(request)
        return located, [], exc
    return _prose_pins(pinned, docs), pinned, None


# ---- what the locate run reads -----------------------------------------------------------------------------


def listing(docs: dict[str, Any]) -> str:
    """The delivered documents as the locate run reads them: each unit it may name, with its own words."""
    out = []
    for f, u in docs.items():
        out.append(f"=== file: {f}")
        for unit in u.units:
            if not locatable(unit):
                continue
            label = f" ({unit.label})" if unit.label else ""
            out.append(f"--- target: {unit.id}{label}")
            out.append(str(unit.parts.get("whole", "")))
    return "\n".join(out) + "\n"


BRIEF = Path(__file__).resolve().parent / "briefs" / "locate_v1.txt"


def run(ctx: Any, request: str, docs: dict[str, Any]) -> tuple[list[Ask], int]:
    """The locate run and code's checks of its answer: (the asks, what the run spent); or Unlocated."""
    reads = [
        common.ref(dict(ctx.keep("request.txt", request.encode("utf-8"))), "request.txt"),
        common.ref(dict(ctx.keep("documents.txt", listing(docs).encode("utf-8"))), "documents.txt"),
    ]
    reply = ctx.work(CALL, BRIEF.read_text(encoding="utf-8"), reads=reads, timeout_s=TIMEOUT_S,
                     max_cost_micros=CEILING_MICROS, model=models.of(CALL))  # fmt: skip
    if not reply.get("ok"):
        raise Unlocated(f"the locate read failed: {reply.get('error_code') or 'failed'}")
    return parse(common.json_out(ctx, reply, OUT), request, docs), common.usage(reply)


# ---- code's checks of what it returned ---------------------------------------------------------------------


def locatable(unit: Any) -> bool:
    """A unit an ask may be located in: a section, paragraph or item, never the notes for the attorney (the
    firm's own note beside the papers, carried forward, never revised)."""
    return unit.kind in KINDS and not (unit.kind == "section" and units_mod._NOTES.match(unit.label or ""))


#: A response's parts a located change writes, as a pinned item's are (changes._part_allowed): its objections
#: or its answer, never the propounded request it answers.
RESPONSE_PARTS = ("objections", "answer")


def part_of(unit: Any, words: str) -> str | None:
    """The part of ``unit`` the located words stand in; None when they are not its own words. A response's
    words are its objections' or its answer's (both, or across them: its whole); anything else is its whole."""
    if unit.kind == "item" and any(k in unit.parts for k in RESPONSE_PARTS):
        found = [k for k in RESPONSE_PARTS if named.spans(words, str(unit.parts.get(k, "")))]
        if len(found) == 1:
            return found[0]
    return "whole" if named.spans(words, str(unit.parts.get("whole", ""))) else None


def _unit(docs: dict[str, Any], file: str, target: str) -> Any:
    u = docs.get(file)
    unit = u.unit(target) if u is not None else None
    return unit if unit is not None and locatable(unit) else None


#: Where a clause of the request ends: a no_change entry is whole clauses, never words cut from an instruction.
_BOUND = ".!?;:,\n"


def _whole_clause(quote: str, request: str) -> bool:
    for s, e in named.spans(quote, request):
        left = request[:s].rstrip(" \t\"'“‘(")
        right = request[e:].lstrip(" \t\"'”’)")
        if (not left or left[-1] in _BOUND) and (not right or right[0] in _BOUND):
            return True
    return False


def _no_change(raw: Any, request: str) -> list[str]:
    """The request's words the read says ask for nothing, checked: each the request's own words, whole
    clauses (never a word cut from an instruction), stating no figure, date, number, quotation or citation (a
    clause that states one is about the document). Whether a whole clause asks for something is the check's
    to judge, on the whole request (flow.py ``_failures``)."""
    out = [q for q in raw.get("no_change") or [] if isinstance(q, str) and q.strip()]
    for q in out:
        if not named.in_request(q, request):
            raise Unlocated(f"{q!r} is not the request's own words")
        if not _whole_clause(q, request):
            raise Unlocated(f"{q!r} is not a whole clause of the request")
        if ch.tokens(q):
            raise Unlocated(f"{q!r} states {sorted(ch.tokens(q))[0]!r}, so it is about the document")
    return out


def _covered(request: str, quotes: list[str]) -> list[str]:
    """The request's words that stand in no quote (punctuation and spacing ignored)."""
    held = [s for q in quotes for s in named.spans(q, request)]
    return [
        m.group(0) for m in re.finditer(r"\w+", request) if not any(a <= m.start() and m.end() <= b for a, b in held)
    ]


def _str(v: Any) -> str:
    return v if isinstance(v, str) else ""


def parse(raw: Any, request: str, docs: dict[str, Any]) -> list[Ask]:
    """located.json as code admits it, ``everywhere`` asks completed by code; or Unlocated."""
    if not isinstance(raw, dict) or not isinstance(raw.get("asks"), list) or not raw["asks"]:
        raise Unlocated('the locate read gave no {"asks": [...]}')
    if _str(raw.get("unclear")).strip():
        raise Unlocated(f"the locate read could not tell where: {_str(raw.get('unclear')).strip()}")
    no_change = _no_change(raw, request)
    asks: list[Ask] = []
    for n, a in enumerate(raw["asks"], 1):
        if not isinstance(a, dict) or not _str(a.get("quote")).strip() or not isinstance(a.get("places"), list):
            raise Unlocated(f"ask {n} gives no quote of the request or no places")
        quote = _str(a["quote"])
        if not named.in_request(quote, request):
            raise Unlocated(f"ask {n}: {quote!r} is not the request's own words")
        places = []
        for p in a["places"]:
            file, target, words = (_str((p or {}).get(k)) for k in ("file", "target", "words"))
            unit = _unit(docs, file, target)
            if unit is None:
                raise Unlocated(f"ask {n}: {target} of {file} is no section, paragraph or item to revise")
            part = part_of(unit, words) if named._words(words) else None
            if part is None:
                raise Unlocated(f"ask {n}: the words given for {target} are not its own words")
            places.append(Place(file, target, words, part))
        if not places:
            raise Unlocated(f"ask {n}: located nowhere")
        everywhere = a.get("everywhere") is True
        asks.append(Ask(quote, tuple(everywhere and _everywhere(places, docs) or places), everywhere))
    if sum(len(a.places) for a in asks) > MAX_PLACES:
        raise Unlocated(f"more than {MAX_PLACES} places is no targeted revision")
    left = _covered(request, [a.quote for a in asks] + no_change)
    if left:
        raise Unlocated(f"the request's words {' '.join(left[:8])!r} are in no ask")
    return asks


def _everywhere(places: list[Place], docs: dict[str, Any]) -> list[Place]:
    """An ask meant throughout: its places, and every other unit that holds the same located words."""
    out = list(dict.fromkeys(places))
    have = {(p.file, p.target, " ".join(named._words(p.words))) for p in out}
    for words in dict.fromkeys(p.words for p in places):
        key = " ".join(named._words(words))
        for f, u in docs.items():
            for unit in u.units:
                part = part_of(unit, words) if locatable(unit) and (f, unit.id, key) not in have else None
                if part is not None:
                    out.append(Place(f, unit.id, words, part))
                    have.add((f, unit.id, key))
    return out


def _parts(asks: list[Ask]) -> dict[tuple[str, str], str]:
    """Each located unit's part: the one its places stand in, or its whole when they stand in more than one."""
    out: dict[tuple[str, str], str] = {}
    for a in asks:
        for p in a.places:
            k = (p.file, p.target)
            out[k] = p.part if out.get(k, p.part) == p.part else "whole"
    return out


def targets(asks: list[Ask]) -> list[named.Target]:
    """One target per located unit, in the order located, on the part its places stand in."""
    return [named.Target(f, t, part) for (f, t), part in _parts(asks).items()]


def quotes_at(asks: list[Ask], file: str, target: str) -> list[str]:
    """The request's quotes of every ask located in one unit: verified request words (``parse``), the only
    words a check reads as the request's for a change there."""
    return list(dict.fromkeys(a.quote for a in asks for p in a.places if (p.file, p.target) == (file, target)))


def holds_pins(asks: list[Ask], pinned: list[named.Target]) -> None:
    """Every unit code pinned from the request's own words is among the located ones."""
    located = {(p.file, p.target) for a in asks for p in a.places}
    left = [t for t in pinned if (t.file, t.unit) not in located]
    if left:
        raise Unlocated(f"the request names {left[0].unit} of {left[0].file}, and no ask is located there")


# ---- where a change may write --------------------------------------------------------------------------------


def _widen(text: str, s: int, e: int) -> tuple[int, int]:
    """A located span with the punctuation and spaces beside it, never past a paragraph break."""
    while s > 0 and not (text[s - 1].isalnum() or text[s - 1] in "_\n"):
        s -= 1
    while e < len(text) and not (text[e].isalnum() or text[e] in "_\n"):
        e += 1
    return s, e


def spans(text: str, words: list[str]) -> list[tuple[int, int]]:
    """Where in ``text`` the located words stand, each widened (``_widen``), overlapping ones merged."""
    got = sorted(_widen(text, s, e) for w in words for s, e in named.spans(w, text))
    out: list[tuple[int, int]] = []
    for s, e in got:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def outside(before: str, after: str, where: list[tuple[int, int]]) -> str:
    """Why ``after`` changes ``before`` outside ``where``; "" when every character outside it is kept, in order.

    ``after`` must read: before[:s1] + (anything) + before[e1:s2] + (anything) + ... + before[ek:]."""
    if not where:
        return "nothing is located in this part"
    fixed = (
        [before[: where[0][0]]] + [before[e:s] for (_, e), (s, _) in zip(where, where[1:])] + [before[where[-1][1] :]]
    )
    if not after.startswith(fixed[0]):
        return "it changes the words before the located ones"
    at = len(fixed[0])
    for piece in fixed[1:-1]:
        found = after.find(piece, at)
        if found < 0:
            return "it changes the words between the located ones"
        at = found + len(piece)
    if not after.endswith(fixed[-1]) or len(after) - len(fixed[-1]) < at:
        return "it changes the words after the located ones"
    return ""


# ---- admission of the propose run's changes ------------------------------------------------------------------


def as_json(asks: list[Ask]) -> list[dict[str, Any]]:
    return [{"quote": a.quote, "everywhere": a.everywhere, "places": [p.__dict__ for p in a.places]} for a in asks]


def from_json(rows: Any) -> list[Ask]:
    return [Ask(str(r["quote"]), tuple(Place(**p) for p in r["places"]), bool(r.get("everywhere"))) for r in rows or []]


def _quotes_of(asks: list[Ask]) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = {}
    for a in asks:
        for p in a.places:
            q = out.setdefault((p.file, p.target), [])
            if a.quote not in q:
                q.append(a.quote)
    return out


def rows(asks: list[Ask], docs: dict[str, Any]) -> list[dict[str, Any]]:
    """What the propose run is shown for each located unit: its text, the asks located there and the words."""
    out = []
    quotes, parts = _quotes_of(asks), _parts(asks)
    for f, t in quotes:
        unit = docs[f].unit(t)
        words = list(dict.fromkeys(p.words for a in asks for p in a.places if (p.file, p.target) == (f, t)))
        out.append(
            {
                "file": f,
                "target": t,
                "part": parts[(f, t)],
                "label": unit.label,
                "text": unit.parts.get(parts[(f, t)], ""),
                "asks": quotes[(f, t)],
                "located": words,
            }
        )
    return out


def planned(p: ch.Proposed, doc: Any, words: list[str]) -> ch.Proposed:
    """A located change with its plan (units.plan_lines), checked paragraph by paragraph: a paragraph is removed
    only when every one of its words is located, an edited one changes only inside its own located words, and
    a line is added only after a paragraph an ask is located in. A line code cannot give exactly one paragraph
    holds the job (``revise_unproven``), never a guess."""
    change = ch.compose(p, doc)
    texts, _keep = apply_mod.part_texts(doc, change)
    where = [spans(t, words) for t in texts]
    removable = {i for i, t in enumerate(texts) if not outside(t, "", where[i])}
    try:
        plan = apply_mod.plan_of(doc, change, removable)
    except apply_mod.ApplyError as exc:
        raise ch.Refused(ch.UNPROVEN, f"change {p.n} to {p.target}: {exc.why}") from exc
    for kind, i, line in plan:
        if kind == "edit":
            problem = outside(texts[i], line, where[i]) if where[i] else "it changes a paragraph no ask is located in"
        elif kind == "add":
            problem = "" if where[max(i, 0)] else "it adds a paragraph after one no ask is located in"
        else:
            problem = ""
        if problem:
            raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n} to {p.target}: {problem}")
    return ch.Proposed(**{**p.__dict__, "plan": plan})


def admit(proposed: list[ch.Proposed], request: str, docs: dict[str, Any], asks: list[Ask]) -> list[ch.Proposed]:
    """The proposed changes when each rewrites one located unit's located part, inside its located words, for
    an ask located there, and every located unit has its change; or changes.Refused. A response's objections
    and its answer are kept apart as a pinned item's are: a change writes the part its words stand in. The
    other asks located in a unit are the check's to read (``quotes_at``), never carried on the change."""
    quotes, parts = _quotes_of(asks), _parts(asks)
    words = {k: [p.words for a in asks for p in a.places if (p.file, p.target) == k] for k in quotes}
    seen: set[tuple[str, str]] = set()
    out = []
    for p in proposed:
        where = (p.file, p.target)
        if p.kind not in CHANGE_KINDS:
            raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n}: a located ask is changed in words, not as {p.kind}")
        if where not in quotes:
            raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n}: {p.target} of {p.file} is not where an ask is")
        if p.part != parts[where]:
            raise ch.Refused(
                ch.CHANGE_REFUSED,
                f"change {p.n}: the ask is located in the {parts[where]} of {p.target}, not the {p.part}",
            )
        if where in seen:
            raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n}: a second change to {p.target} of {p.file}")
        seen.add(where)
        mine = [q for q in quotes[where] if named._words(q) == named._words(p.quote)]
        if not mine:
            raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n}: its quote is no ask located in {p.target}")
        if p.kind == "remove_unit":
            before = ch.before_text(p, docs[p.file])
            if docs[p.file].unit(p.target).kind != "paragraph":
                raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n}: only a paragraph is removed whole, not {p.target}")
            problem = outside(before, "", spans(before, words[where]))  # every one of its words located
            if problem:
                raise ch.Refused(ch.CHANGE_REFUSED, f"change {p.n} to {p.target}: {problem}")
            out.append(p)
            continue
        out.append(planned(p, docs[p.file], words[where]))
    left = [k for k in quotes if k not in seen]
    if left:
        raise ch.Refused(
            ch.CHANGE_REFUSED, f"an ask is located in {left[0][1]} of {left[0][0]}, and no change makes it"
        )
    missed = named.uncovered(request, (a.quote for a in asks), docs)
    if missed:
        raise ch.Refused(ch.CHANGE_REFUSED, missed[0])
    return out


__all__ = [
    "Ask",
    "CALL",
    "CEILING_MICROS",
    "CHANGE_KINDS",
    "KINDS",
    "OUT",
    "Place",
    "TIMEOUT_S",
    "Unlocated",
    "admit",
    "as_json",
    "from_json",
    "holds_pins",
    "listing",
    "outside",
    "locatable",
    "parse",
    "part_of",
    "quotes_at",
    "run",
    "rows",
    "spans",
    "targets",
    "wanted",
]
