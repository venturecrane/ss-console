"""Which sets each party gets: two independent reads that must agree, checked by code (tworeads design, #4611).

Why. The firm's words decide which sets each defendant gets, and every reader code had of their MEANING (clauses,
negations, "only", "everything else", the answer's mode) was a guess that missed on phrasings no rule foresaw
(the second review of #4611: 59 requests, 16 answers). Code now judges no meaning. Two independent reads, each
blind to the other, write one table: for every eligible defendant x every set type, made / not made / unsure,
why, and the firm's words for it (``table``'s read shape below). Code verifies only what code verifies reliably:

(a) every quote is the firm's words, verbatim after set_names.norm;
(b) a set made by name has a quote naming it by the one grammar of set names (records_contract/set_names.py); a
    set made as the usual is one of the firm's usual sets, and a party given the usual sets has each of them made
    or closed by a quoted refusal or limit; a refusal or limit quotes the firm and names no other set wrongly;
(c) each reference to parties resolves: "all", or names that each pick exactly one party; a name word two parties
    share is told apart by the table; a role word with no name points at the one party code verified in that role;
    the cells citing a reference are exactly the parties it resolves to;
(d) every party the words name has a quoted cell or a passing mention quoting its name;
(f) every set name the grammar finds lies inside a quote of a cell of that set type, and no set-like word is left
    unread (set_names.residue);
(e) the two verified tables agree cell by cell (``settle``); unsure is never agreement.

A read failing a check, or two reads that disagree, is one third read's to settle (``TIEBREAK``: its whole table
must equal A's or B's), else the firm's one question. At the question the agreed cells freeze; the answer's two
reads decide only the open cells. Nothing here is a list of client names, matters or documents: parties come
from the order, set names from the grammar of the legal vocabulary, roles from order_rules.ROLE_WORDS.

A read (briefs/read_v5.txt for A, briefs/sets_v1.txt for B and C)::

    {"refs": [{"quote": str, "parties": "all" | [name as printed, ...]}],
     "cells": [{"party": name as printed, "set": set type, "state": "made"|"not_made"|"unsure",
                "basis": "named"|"usual"|"refused"|"limited"|"not_asked"|None, "quotes": [str], "ref": int|None}],
     "passing": [{"party": name as printed, "quote": str}]}

Total: one cell per eligible party x each of ``ALL_SETS``. Missing or malformed is ``Fault("shape")``: that read
is run again, never the firm.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.documents.propounded import FROGS, WORD_SETS, spelled
from records_contract import order, order_rules, set_names

ALL_SETS = (*WORD_SETS, FROGS)
#: Why a line is on the order: the firm named its set, it asked for discovery with no set named (the usual Word
#: sets), the form came with the usual sets because the library is ready for it, or the answer to the question.
NAMED, GENERAL, DEFAULT, ANSWER = "named", "general", "default", "answer"
#: On disagreement, or one read failing a check, a third blind read (sets:c) may settle it, only by matching A's or
#: B's whole table exactly, both passing every check. No mixing of cells.
TIEBREAK = True
MADE, NOT_MADE, UNSURE = "made", "not_made", "unsure"
_BASES = {MADE: ("named", "usual"), NOT_MADE: ("refused", "limited", "not_asked"), UNSURE: (None, "named", "usual",
          "refused", "limited", "not_asked")}  # fmt: skip
#: A cell's outcome, as tables are compared and as order.json stores frozen cells.
OUT_NAMED, OUT_USUAL, OUT_NOT, OUT_UNSURE = "made:named", "made:usual", "not_made", "unsure"
Key = tuple[str, str]  # (party id, set type)


@dataclass(frozen=True)
class Gap:
    """Why a set (or, with no set type, the whole question) is not settled."""

    set_type: str | None
    why: str


@dataclass
class Decision:
    """Each (party id, set type) made, with its source; each refused; and every gap that keeps it unsettled.
    ``disagreed``: A and B differ or one failed a check, and no third read has been given: run sets:c and call
    ``settle`` again with three reads. ``again``: indexes of reads to run again (bad shape). ``agreed``: the
    agreed cells' outcomes (frozen at the question); ``open``: the cells the answer decides (``stored``)."""

    made: dict[Key, str] = field(default_factory=dict)
    refused: set[Key] = field(default_factory=set)
    gaps: list[Gap] = field(default_factory=list)
    mentioned: frozenset[str] = frozenset()
    disagreed: bool = False
    again: tuple[int, ...] = ()
    agreed: dict[Key, str] = field(default_factory=dict)
    open: frozenset[Key] = frozenset()

    @property
    def settled(self) -> bool:
        return not self.gaps and bool(self.made)

    def opened(self) -> set[str]:
        return {g.set_type for g in self.gaps if g.set_type}


@dataclass(frozen=True)
class Cell:
    """One cell: the party's id (resolved from its printed name), set type, state, basis, quotes, ref index."""

    party: str
    set_type: str
    state: str
    basis: str | None
    quotes: tuple[str, ...] = ()
    ref: int | None = None


@dataclass(frozen=True)
class Table:
    """One read that passed every check (a, b, c, d, f): its cells by (party id, set type)."""

    cells: dict[Key, Cell]

    def outcomes(self) -> dict[Key, str]:
        """Each cell as OUT_NAMED / OUT_USUAL / OUT_NOT / OUT_UNSURE: what two tables must agree on (check e)."""
        return {k: _outcome(c) for k, c in self.cells.items()}


@dataclass(frozen=True)
class Fault:
    """Why one read failed: ``check`` "shape" (malformed or not total: run that read again) or the failed check
    "a", "b", "c", "d" or "f" (module doc)."""

    check: str
    why: str


# -- the words ---------------------------------------------------------------------------------------------


def flat(raw: str) -> str:
    """The words as every reader here reads them: one line per paragraph, its spacing collapsed, its case kept
    (the grammar reads "FI" and "SI" in capitals only), a set type an earlier answer spelled as its code written
    as its name (propounded ``spelled``)."""
    paragraphs = re.split(r"\n\s*\n", spelled(str(raw or "")))
    return "\n".join(p for p in (" ".join(unicodedata.normalize("NFKC", x).split()) for x in paragraphs) if p)


def _compared(text: str) -> str:
    """The text as quotes are compared with it (set_names.norm, line by line), the same length so a place found
    in one is the place in the other; plain lower case where norm would change the length."""
    out = "\n".join(set_names.norm(line) for line in text.split("\n"))
    return out if len(out) == len(text) else text.lower()


class _Text:
    """The firm's words (one text, or request and answer), flat, with every place a quote is found."""

    def __init__(self, words: str | tuple[str, ...] | list[str]) -> None:
        parts = [words] if isinstance(words, str) else [str(w or "") for w in words]
        self.parts = [_compared(flat(p)) for p in parts]
        self.text = "\n".join(flat(p) for p in parts)
        self.compared = _compared(self.text)

    def spans(self, quote: Any) -> list[tuple[int, int]]:
        q = set_names.norm(str(quote or ""))
        out, i = [], self.compared.find(q) if q else -1
        while i >= 0:
            out.append((i, i + len(q)))
            i = self.compared.find(q, i + 1)
        return out

    def only_in_last(self, quote: Any) -> bool:
        """The quote is the answer's words (the last part) and not the request's."""
        q = set_names.norm(str(quote or ""))
        return len(self.parts) > 1 and bool(q) and q in self.parts[-1] and all(q not in p for p in self.parts[:-1])


# -- parties -----------------------------------------------------------------------------------------------


def _roles(p: dict[str, Any]) -> set[str]:
    """Every verified role of a planned party (records_contract.order_rules ``roles``), its first role among them."""
    role = p.get("role")
    first = role.get("value") if isinstance(role, dict) else role
    out = {str(r["value"]) for r in p.get("roles") or [] if isinstance(r, dict) and r.get("value")}
    return out | ({str(first)} if first else set())


def _distinct(p: dict[str, Any]) -> frozenset[str]:
    """A party's distinctive words: those of its printed name that alone name it (records_contract.order ``same``)."""
    name = str(p["name_as_printed"])
    return frozenset(w for w in re.findall(r"[a-z0-9]+", name.lower()) if order.same(w, name))


def _ids_in(words: str, parties: list[dict[str, Any]]) -> tuple[set[str], dict[str, set[str]]]:
    """(the parties the words name, {a word two parties share: those parties} for words left unsettled). A party
    whose every distinctive word is there is named, unless another so named holds all its words ("John Smith
    Trucking" names the company, not JOHN SMITH); a word left over names the one party it fits."""
    said = {x.lower() for x in re.findall(r"[A-Za-z0-9]+", words)}
    full = {str(p["id"]): _distinct(p) for p in parties if _distinct(p) and _distinct(p) <= said}
    ids = {pid for pid, ws in full.items() if not any(ws < other for other in full.values())}
    covered = set().union(*(full[pid] for pid in ids)) if ids else set()
    shared: dict[str, set[str]] = {}
    for w in said - covered:
        hit = {str(p["id"]) for p in parties if order.same(w, str(p["name_as_printed"]))}
        if len(hit) == 1:
            ids |= hit
        elif hit:
            shared[w] = hit
    return ids, {w: hit for w, hit in shared.items() if not hit & ids}


def _party_id(name: Any, parties: list[dict[str, Any]]) -> str | None:
    """The one party a read's printed name picks (exactly as printed, else records_contract.order ``only``)."""
    if not isinstance(name, str) or not name.strip():
        return None
    for p in parties:
        if set_names.norm(str(p["name_as_printed"])) == set_names.norm(name):
            return str(p["id"])
    printed = {str(p["name_as_printed"]): str(p["id"]) for p in parties}
    one = order.only(name, list(printed))
    return printed[one] if one else None


def _resolve(value: Any, parties: list[dict[str, Any]]) -> set[str] | None:
    """A ref's declared parties as ids: "all", or names each picking exactly one party; None otherwise."""
    if isinstance(value, str) and value.strip().lower() == "all":
        return {str(p["id"]) for p in parties}
    if not isinstance(value, list) or not value:
        return None
    ids = [_party_id(v, parties) for v in value]
    return None if None in ids else {str(i) for i in ids}


_ROLE_RE = {r: re.compile(rf"(?<![a-z0-9])(?:{w})(?![a-z0-9])", re.I) for r, w in order_rules.ROLE_WORDS.items()}


# -- one read ----------------------------------------------------------------------------------------------


def _outcome(c: Cell) -> str:
    if c.state == MADE:
        return OUT_NAMED if c.basis == "named" else OUT_USUAL
    return OUT_NOT if c.state == NOT_MADE else OUT_UNSURE


def _shape(read: Any, parties: list[dict[str, Any]]) -> tuple[dict[Key, Cell], list[dict[str, Any]], list[Any]] | Fault:
    """The read's cells by (party id, set type), its refs and passing entries; Fault("shape") when not total."""
    if not isinstance(read, dict) or not isinstance(read.get("cells"), list):
        return Fault("shape", "no cell table")
    refs = read.get("refs") or []
    passing = read.get("passing") or []
    if not isinstance(refs, list) or not isinstance(passing, list):
        return Fault("shape", "refs or passing not a list")
    if any(not isinstance(r, dict) or not isinstance(r.get("quote"), str) for r in refs):
        return Fault("shape", "a ref with no quote")
    cells: dict[Key, Cell] = {}
    for raw in read["cells"]:
        if not isinstance(raw, dict):
            return Fault("shape", "a cell that is not a cell")
        pid, st, state, basis = _party_id(raw.get("party"), parties), raw.get("set"), raw.get("state"), raw.get("basis")
        quotes, ref = raw.get("quotes") or [], raw.get("ref")
        if pid is None or st not in ALL_SETS or state not in _BASES or basis not in _BASES[state]:
            return Fault("shape", f"a cell with an unknown party, set, state or basis: {raw.get('party')!r} {st!r}")
        if not isinstance(quotes, list) or any(not isinstance(q, str) for q in quotes):
            return Fault("shape", "quotes not a list of strings")
        if ref is not None and (not isinstance(ref, int) or isinstance(ref, bool) or not 0 <= ref < len(refs)):
            return Fault("shape", f"a ref index out of range: {ref!r}")
        if (pid, str(st)) in cells:
            return Fault("shape", f"two cells for one party and set: {st}")
        cells[(pid, str(st))] = Cell(pid, str(st), str(state), basis, tuple(quotes), ref)
    missing = [(str(p["id"]), st) for p in parties for st in ALL_SETS if (str(p["id"]), st) not in cells]
    if missing:
        return Fault("shape", f"{len(missing)} cells missing: the table is not total")
    return cells, refs, passing


def _check_a(cells: dict[Key, Cell], refs: list[dict[str, Any]], passing: list[Any], text: _Text) -> Fault | None:
    """(a) every quote is the firm's words; a refusal or limit quotes the firm."""
    quotes = [q for c in cells.values() for q in c.quotes] + [r["quote"] for r in refs]
    quotes += [e.get("quote") for e in passing if isinstance(e, dict)]
    bad = next((q for q in quotes if not text.spans(q)), None)
    if bad is not None:
        return Fault("a", f"not the firm's words: {str(bad)[:80]!r}")
    bare = next((c for c in cells.values() if c.state == NOT_MADE and c.basis != "not_asked" and not c.quotes), None)
    return Fault("a", f"{bare.set_type}: a refusal or limit with no quote") if bare else None


def _check_b(cells: dict[Key, Cell], names: tuple[str, ...], defaults: tuple[str, ...]) -> Fault | None:
    """(b) a named set is named in a quote; a usual set is a default one and a usual party's defaults are each made
    or closed; a refusal names that set or no set; a limit names a set, not this one."""
    for c in cells.values():
        named = [set(set_names.types(q, names)) for q in c.quotes]
        if c.state == MADE and c.basis == "named" and not any(c.set_type in n for n in named):
            return Fault("b", f"{c.set_type}: made by name, and no quote names it")
        if c.state == MADE and c.basis == "usual" and c.set_type not in defaults:
            return Fault("b", f"{c.set_type}: made as the usual, and not one of the usual sets")
        if c.basis == "refused" and c.state == NOT_MADE and not any(c.set_type in n or not n for n in named):
            return Fault("b", f"{c.set_type}: refused by words that name other sets only")
        if c.basis == "limited" and c.state == NOT_MADE and not any(n and c.set_type not in n for n in named):
            return Fault("b", f"{c.set_type}: limited by words that name no other set")
    usual = {c.party for c in cells.values() if c.state == MADE and c.basis == "usual"}
    for pid in usual:
        for st in defaults:
            c = cells[(pid, st)]
            if not (c.state in (MADE, UNSURE) or c.basis in ("refused", "limited")):
                return Fault("b", f"{st}: a party given the usual sets, with this one neither made nor closed")
    return None


#: Words that point at parties without naming them: a group ("all defendants", "both", "the others") or a kind of
#: party or a pronoun ("the company", "the individual", "her"). Vocabulary of reference, never a party's words.
_POINTS = re.compile(
    r"\b(?:all|both|each|every|everyone|everybody|either|neither|any|defendants|defs|others?|rest|remaining|three|two"
    r"|company|corporation|business|entity|individual|person|man|woman|he|she|him|her|they|them|it)\b",
    re.I,
)
#: Words that leave named parties out of a group ("everyone except Acme", "other than the driver", "not to Doe").
_LEAVES_OUT = re.compile(r"\b(?:except|excluding|other\s+than|but|not|without|skip|besides|aside\s+from)\b", re.I)


def _pointed(quote: str, parties: list[dict[str, Any]]) -> set[str] | Fault:
    """The parties a ref's own words point at by name or by a role word (its one verified holder). A role word with
    no verified holder, in words that name nobody, is a Fault: never guessed."""
    ids, _ = _ids_in(quote, parties)
    for role, rx in _ROLE_RE.items():
        if rx.search(quote):
            holders = {str(p["id"]) for p in parties if role in _roles(p)}
            if len(holders) == 1:
                ids |= holders
            elif not ids:
                return Fault("c", f"the {role}: no one party is verified in that role")
    return ids


def _check_c(cells: dict[Key, Cell], refs: list[dict[str, Any]], parties: list[dict[str, Any]]) -> Fault | None:
    """(c) each cited ref resolves, tells shared name words apart, and holds exactly the parties its words point at
    (by name or verified role), or the group they leave those out of; a party it holds beyond them needs a word that
    points without naming, unless the words point at no one and the ref holds every party. Only parties it holds
    cite it; a made cell cites a ref."""
    resolved = [_resolve(r.get("parties"), parties) for r in refs]
    citing: dict[int, set[str]] = {}
    for c in cells.values():
        if c.state == MADE and c.ref is None:
            return Fault("c", f"{c.set_type}: made, and no words say for whom")
        if c.ref is not None:
            citing.setdefault(c.ref, set()).add(c.party)
    everyone = {str(p["id"]) for p in parties}
    for i, who in citing.items():
        got, quote = resolved[i], str(refs[i]["quote"])
        if got is None:
            return Fault("c", f"a ref whose parties do not each pick one party: {quote[:80]!r}")
        if not who <= got:
            return Fault("c", f"a ref resolving to {sorted(got)}, cited by {sorted(who)}")
        shared = _ids_in(quote, parties)[1]
        for word, hit in shared.items():
            rest = hit - got
            if rest and not any(r == rest for j, r in enumerate(resolved) if j != i and j in citing):
                return Fault("c", f"a name word two parties share, not told apart: {word!r}")
        pointed = _pointed(quote, parties)
        if isinstance(pointed, Fault):
            return pointed
        if pointed and _LEAVES_OUT.search(quote) and got == everyone - pointed:
            continue  # the group less the parties its words leave out
        if pointed - got:
            return Fault("c", f"a ref whose words point at {sorted(pointed - got)}, not among its {sorted(got)}")
        reached = pointed.union(*shared.values())
        if not reached and got == everyone:
            continue  # words that point at no one reach every party
        if got - reached and not _POINTS.search(quote):
            return Fault("c", f"a ref holding {sorted(got - reached)}, whom its words do not point at")
    return None


def _check_d(cells: dict[Key, Cell], passing: list[Any], parties: list[dict[str, Any]], text: _Text) -> Fault | None:
    """(d) every party the words name has a quoted cell or a passing entry quoting its name."""
    named, _ = _ids_in(text.text, parties)
    quoted = {c.party for c in cells.values() if c.quotes}
    for e in passing:
        if isinstance(e, dict) and (pid := _party_id(e.get("party"), parties)):
            if pid in _ids_in(str(e.get("quote") or ""), parties)[0]:
                quoted.add(pid)
    left = sorted(named - quoted)
    return Fault("d", f"named by the firm and in no cell: {left}") if left else None


def _check_f(cells: dict[Key, Cell], names: tuple[str, ...], text: _Text) -> Fault | None:
    """(f) every set name lies inside a quote of a cell of its set type; no set-like word unread."""
    unread = set_names.residue(text.text, names)
    if unread:
        return Fault("f", f"a word that may name a set, unread: {unread[0]!r}")
    inside: dict[str, list[tuple[int, int]]] = {}
    for c in cells.values():
        inside.setdefault(c.set_type, []).extend(s for q in c.quotes for s in text.spans(q))
    for m in set_names.mentions(text.text, names):
        if not any(a <= m.start and m.end <= b for a, b in inside.get(m.set_type, [])):
            return Fault("f", f"{m.set_type}: named by the firm ({m.text!r}) outside every quote of that set")
    return None


def _as_usual(c: Cell, names: tuple[str, ...], defaults: tuple[str, ...]) -> Cell:
    """A usual set marked as named: made "by name" with quotes that name no set at all ("Send everything to Doe") is
    the usual ask, and is checked as one (its party then gets every usual set made or closed, check b)."""
    if c.state != MADE or c.basis != "named" or c.set_type not in defaults or not c.quotes:
        return c
    if any(c.set_type in set_names.types(q, names) for q in c.quotes):
        return c
    return Cell(c.party, c.set_type, c.state, "usual", c.quotes, c.ref)


def table(
    read: Any,
    words: str | tuple[str, ...],
    parties: list[dict[str, Any]],
    defaults: tuple[str, ...],
    *,
    answer_only: bool = False,
) -> Table | Fault:
    """One read verified against the firm's words (request, or (request, answer): quotes may come from either)
    and the eligible parties (dicts with id, name_as_printed, role/roles). ``defaults``: the firm's usual sets
    (propounded.default_sets(ready)). ``answer_only``: the request was verified in round one, so checks d and f
    account for the answer's own words. The Table, or the first Fault."""
    got = _shape(read, parties)
    if isinstance(got, Fault):
        return got
    cells, refs, passing = got
    text, names = _Text(words), tuple(str(p.get("name_as_printed") or "") for p in parties)
    cells = {k: _as_usual(c, names, tuple(defaults)) for k, c in cells.items()}
    scope = _Text(words[-1]) if answer_only and not isinstance(words, str) and len(words) > 1 else text
    for fault in (
        _check_a(cells, refs, passing, text),
        _check_b(cells, names, tuple(defaults)),
        _check_c(cells, refs, parties),
        _check_d(cells, passing, parties, scope),
        _check_f(cells, names, scope),
    ):
        if fault is not None:
            return fault
    return Table(cells)


# -- two reads ---------------------------------------------------------------------------------------------


def _compare(a: Table | Fault, b: Table | Fault, keys: list[Key]) -> tuple[dict[Key, str], set[Key]]:
    """(e) The cells two verified tables agree on (unsure never agrees), and the rest; all open when one failed."""
    if not isinstance(a, Table) or not isinstance(b, Table):
        return {}, set(keys)
    x, y = a.outcomes(), b.outcomes()
    agreed = {k: x[k] for k in keys if x[k] == y[k] and x[k] != OUT_UNSURE}
    return agreed, set(keys) - set(agreed)


def _tiebreak(tables: list[Table | Fault], keys: list[Key]) -> dict[Key, str] | None:
    """C's whole table equal to A's or B's whole table, both verified and nothing unsure; else None."""
    c = tables[2]
    if not TIEBREAK or not isinstance(c, Table):
        return None
    for x in tables[:2]:
        if isinstance(x, Table) and x.outcomes() == c.outcomes() and OUT_UNSURE not in c.outcomes().values():
            return {k: c.outcomes()[k] for k in keys}
    return None


def _made_of(outcomes: dict[Key, str], answered: frozenset[Key] = frozenset()) -> dict[Key, str]:
    """The made cells with their source: named, the usual (the form's usual as DEFAULT), or the answer's."""
    out: dict[Key, str] = {}
    for (pid, st), o in outcomes.items():
        if o == OUT_USUAL and st == FROGS:
            out[(pid, st)] = DEFAULT
        elif o in (OUT_NAMED, OUT_USUAL):
            out[(pid, st)] = ANSWER if (pid, st) in answered else NAMED if o == OUT_NAMED else GENERAL
    return out


def _merge(frozen: dict[Key, str], open_keys: frozenset[Key], answered: dict[Key, str]) -> dict[Key, str]:
    """Round one's frozen cells unchanged, each open cell from the answer round."""
    return {**{k: v for k, v in frozen.items() if k not in open_keys}, **{k: answered[k] for k in open_keys}}


def _faults_and_again(tables: list[Table | Fault]) -> tuple[list[Gap], tuple[int, ...]]:
    gaps = [
        Gap(None, f"read {i}: check {t.check}: {t.why}"[:300]) for i, t in enumerate(tables) if isinstance(t, Fault)
    ]
    return gaps, tuple(i for i, t in enumerate(tables) if isinstance(t, Fault) and t.check == "shape")


def _speaks_to_frozen(tables: list[Table | Fault], frozen: dict[Key, str], text: _Text) -> Gap | None:
    """Either answer read quoting the answer for a frozen cell, with another outcome: the answer changes what round
    one settled, which the answer round never does."""
    for t in tables[:2]:
        if not isinstance(t, Table):
            continue
        for k, o in frozen.items():
            c = t.cells.get(k)
            if c and _outcome(c) != o and any(text.only_in_last(q) for q in c.quotes):
                return Gap(k[1], f"{k[1]}: the answer speaks to a cell round one settled")
    return None


def _whole_question(made: dict[Key, str], opened: set[Key], stated: int | None) -> Gap | None:
    """Round one agreed, and still the question is who gets sets: no eligible party gets one, or the number given
    sets is not the number the request states. None when the reads disagree (their open cells are the question) or
    the decision stands."""
    if opened:
        return None
    if not made:
        return Gap(None, "the reads agree no eligible party gets a set")
    given = len({pid for pid, _ in made})
    if stated is not None and stated != given:
        return Gap(None, f"the request states {stated} parties; the reads give sets to {given}")
    return None


def settle(
    reads: list[Any],
    words: str | tuple[str, ...],
    parties: list[dict[str, Any]],
    defaults: tuple[str, ...],
    frozen: dict[Key, str] | None = None,
    open: frozenset[Key] | None = None,
    *,
    stated: int | None = None,
) -> Decision:
    """The decision from ``reads`` = [A, B], or [A, B, C] after the tiebreak. Round one: ``frozen`` and ``open``
    None. The answer round: the two answer reads over (request, answer); ``frozen`` cells never change, only
    ``open`` cells (None: every cell not frozen) come from the answer; an answer quote speaking to a frozen cell
    with another outcome holds. A read that is None or malformed is in ``again``. ``stated``: the number of parties
    the request says get sets (the papers read's quoted ``stated_count``). A question leaves open exactly the cells
    its answer can change: when the reads agree no party gets a set, or the parties given sets are not the number
    the request states, the question is who, and every cell is open."""
    reads = list(reads) + [None] * (2 - len(reads))
    text = _Text(words)
    tables = [table(r, words, parties, defaults, answer_only=bool(frozen)) for r in reads]
    keys = [(str(p["id"]), st) for p in parties for st in ALL_SETS]
    faults, again = _faults_and_again(tables)
    agreed, opened = _compare(tables[0], tables[1], keys)
    disagreed = bool(opened) and len(tables) < 3
    if opened and len(tables) >= 3:
        whole = _tiebreak(tables, keys)
        if whole is not None:
            agreed, opened = whole, set()
    mentioned = frozenset(set_names.types(text.text, tuple(str(p.get("name_as_printed") or "") for p in parties)))
    if frozen is None:
        made = _made_of(agreed) if not opened else {}
        gaps = [] if not opened else [*faults, *(Gap(st, f"{st}: the reads do not agree for {pid}") for pid, st in
                                                 sorted(opened) if not faults)]  # fmt: skip
        whole = _whole_question(made, opened, stated)
        if whole is not None:  # the question is about who gets anything: every cell is the answer's to change
            gaps, opened = [whole], set(keys)
        refused = {k for k, o in agreed.items() if o == OUT_NOT}
        return Decision(made if not whole else {}, refused, gaps[:20], mentioned, disagreed, again, agreed,
                        frozenset(opened))  # fmt: skip
    open_keys = frozenset(open) if open is not None else frozenset(set(keys) - set(frozen))
    held = _speaks_to_frozen(tables, frozen, text)
    # An answer round with a read that failed a check, and no third read to stand in, settles nothing: frozen cells
    # alone never settle an answer the code could not verify.
    unverified = bool(opened) and any(isinstance(t, Fault) for t in tables[:2])
    unsettled = sorted(open_keys & opened) or (sorted(opened) if unverified else [])
    if held or unsettled:
        gaps = [held] if held else [*faults, *(Gap(st, f"{st}: the answer does not settle it for {pid}")
                                                for pid, st in unsettled)]  # fmt: skip
        return Decision(gaps=gaps[:20], mentioned=mentioned, disagreed=disagreed and not held, again=again,
                        agreed=dict(frozen), open=open_keys)  # fmt: skip
    outcomes = _merge(frozen, open_keys, agreed)
    made = _made_of(outcomes, frozenset(open_keys))
    refused = {k for k, o in outcomes.items() if o == OUT_NOT}
    return Decision(made, refused, [], mentioned, False, again, outcomes, frozenset())


def from_cells(
    read: Any, words: str | tuple[str, ...], parties: list[dict[str, Any]], defaults: tuple[str, ...]
) -> Decision:
    """A Decision from one table already agreed elsewhere (the reply step's agreed table becoming the order's cells,
    never re-read): checks a, b, c, d, f applied once, no agreement step. A failed check or an unsure cell is a gap;
    bad shape sets ``again`` = (0,)."""
    t = table(read, words, parties, defaults)
    if isinstance(t, Fault):
        return Decision(gaps=[Gap(None, f"check {t.check}: {t.why}"[:300])], again=(0,) if t.check == "shape" else ())
    out = t.outcomes()
    unsure = sorted(k for k, o in out.items() if o == OUT_UNSURE)
    if unsure:
        return Decision(gaps=[Gap(st, f"{st}: unsure for {pid}") for pid, st in unsure],
                        agreed={k: o for k, o in out.items() if o != OUT_UNSURE}, open=frozenset(unsure))  # fmt: skip
    names = tuple(str(p.get("name_as_printed") or "") for p in parties)
    mentioned = frozenset(set_names.types(_Text(words).text, names))
    return Decision(_made_of(out), {k for k, o in out.items() if o == OUT_NOT}, [], mentioned, agreed=out)


# -- what order.json keeps ---------------------------------------------------------------------------------


def stored(decision: Decision) -> dict[str, Any]:
    """The decision's agreed and open cells as JSON for order.json:
    {"frozen": [{"party": id, "set": st, "outcome": OUT_*}], "open": [{"party": id, "set": st}]}."""
    frozen = {k: o for k, o in decision.agreed.items() if k not in decision.open}
    return {
        "frozen": [{"party": p, "set": s, "outcome": o} for (p, s), o in sorted(frozen.items())],
        "open": [{"party": p, "set": s} for p, s in sorted(decision.open)],
    }


def restored(saved: Any) -> tuple[dict[Key, str], frozenset[Key] | None]:
    """``stored`` read back as settle's (frozen, open). None or {} (a v6 job waiting on set_unclear): ({}, None),
    every cell open."""
    if not isinstance(saved, dict) or not saved.get("frozen") and not saved.get("open"):
        return {}, None
    outs = (OUT_NAMED, OUT_USUAL, OUT_NOT)
    frozen = {(str(e["party"]), str(e["set"])): str(e["outcome"]) for e in saved.get("frozen") or []
              if isinstance(e, dict) and e.get("outcome") in outs}  # fmt: skip
    opened = frozenset((str(e["party"]), str(e["set"])) for e in saved.get("open") or [] if isinstance(e, dict))
    return frozen, opened


# -- the decision as the order's lines ---------------------------------------------------------------------


def lines_of(decision: Decision, parties: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """The decision as (party id, set type, source), each party in the order's order, its Word sets then the form."""
    return [
        (str(p["id"]), st, decision.made[(str(p["id"]), st)])
        for p in parties
        for st in ALL_SETS
        if (str(p["id"]), st) in decision.made
    ]


def with_lines(made: dict[str, Any], decided: Decision, kind: str, matter: str) -> dict[str, Any]:
    """The order (records_contract.order) with the decision as its lines, one per party and set, each with its
    source; a planned party with no line moved to ``excluded`` as not requested, so the reply never names it.
    ``decided``: the Decision ``settle`` returns, as is (its made cells are the lines)."""
    parties = list(made.get("parties") or [])
    lines = [
        {"n": i, "kind": kind, "matter": matter, "to_party": pid, "set_type": st, "source": src}
        for i, (pid, st, src) in enumerate(lines_of(decided, parties), 1)
    ]
    kept = [p for p in parties if any(ln["to_party"] == p["id"] for ln in lines)]
    gone = [{"name": p["name_as_printed"], "reason": "not_requested"} for p in parties if p not in kept]
    ending = made.get("ending")
    if ending in (order.PLANNED, order.NOT_PLANNED):
        ending = order.NOT_PLANNED if len(kept) == 1 else order.PLANNED
    excluded = [*(made.get("excluded") or []), *gone]
    return {**made, "ending": ending, "lines": lines, "parties": kept, "excluded": excluded}


__all__ = [
    "ALL_SETS",
    "ANSWER",
    "DEFAULT",
    "GENERAL",
    "NAMED",
    "TIEBREAK",
    "Cell",
    "Decision",
    "Fault",
    "Gap",
    "Table",
    "flat",
    "from_cells",
    "lines_of",
    "restored",
    "settle",
    "stored",
    "table",
    "with_lines",
]
