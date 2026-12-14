"""Which sets each party gets: the one decision, made once, on the order step (design of #4611, section 2).

Why. Until now six places read "which sets" from the firm's words, each its own way, and they disagreed: the
index asked about a request the order would have planned, the drafter was told sets the order never planned,
and a request that refused a set ("but no RFAs this time") got it (2026-12-13 review of #4611). Now the order's
lines are the only home (documents/planned.py ``order_step`` writes them from this decision); every later step
reads the lines, never the words.

How. The planner declares, per set type the firm's words mention, who it is for and who it is not for, each with
the firm's own words (``order["read"]``: records_contract/order.py). Code accepts a claim only when its own
readers agree: the quote is in the words inside one sentence; it names that set by the one grammar of set
names (records_contract/set_names.py); no clause it touches is negated (a count or a limit is not negation:
"no more than 35"); and the parties the planner declares are the parties code reads from that set's own words.
A set is left out only when the planner declares it AND the narrow refusal reader finds a negator governing
that set or a party in its sentence ("no form rogs", "without the RFPs or RFAs", "except Acme"). A request
that names no Word set outside a negated clause gets the usual sets. Anything else (a set named and not
accounted for, a negated clause nothing settles, a set-like word the grammar cannot read, a name two parties
share) is a gap: the firm is asked the kind's one question, once (``set_unclear``), and its answer is settled
by the same reading (``settle_answer``). Nothing here is a list of client names or matters: parties come from
the order, set names from the grammar of the legal vocabulary.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.documents.propounded import FROGS, WORD_SETS, spelled
from records_contract import order, order_rules, set_clauses, set_names

ALL_SETS = (*WORD_SETS, FROGS)
#: Why a line is on the order: the firm named its set, it asked for discovery with no set named (the usual
#: sets), the form came with the usual sets because the library is ready for it, or the firm's answer to the
#: one question named it.
NAMED, GENERAL, DEFAULT, ANSWER = "named", "general", "default", "answer"
#: An agreed refusal (planner and code both read it) leaves the set out without asking (the lead's call).
REFUSALS_SETTLE = True

_ALL_WORD = re.compile(r"\b(?:all|both|each|every|everyone|everybody)\b|\bdefendants\b|\bparties\b", re.I)
_GENERAL = re.compile(
    r"\bdiscovery\b|\beverything\b|\bthe\s+usual\b|\bstandard\s+(?:set|sets|package|written)\b"
    r"|\ball\s+(?:the\s+)?sets\b|\bfull\s+set\b",
    re.I,
)
#: "just"/"only" directly before the answer's set list, or "nothing else": the answer replaces the request's sets.
_REPLACES = re.compile(r"\b(?:just|only)\s+(?:the\s+)?$", re.I)
_NOTHING_ELSE = re.compile(r"\bnothing\s+else\b|\bthat'?s\s+all\b", re.I)


@dataclass(frozen=True)
class Gap:
    """Why a set (or, with no set type, the whole question) is not settled."""

    set_type: str | None
    why: str


@dataclass
class Decision:
    """Each (party id, set type) made, with its source; each refused; and every gap that keeps it unsettled."""

    made: dict[tuple[str, str], str] = field(default_factory=dict)
    refused: set[tuple[str, str]] = field(default_factory=set)
    gaps: list[Gap] = field(default_factory=list)
    mentioned: frozenset[str] = frozenset()
    #: Two-read contract fields (settle): A and B disagreed or one failed a check, so a third read may settle it;
    #: reads to run again (bad shape); the agreed cells' outcomes (frozen at the question) and the open cells.
    disagreed: bool = False
    again: tuple[int, ...] = ()
    agreed: dict[tuple[str, str], str] = field(default_factory=dict)
    open: frozenset[tuple[str, str]] = frozenset()

    @property
    def settled(self) -> bool:
        return not self.gaps and bool(self.made)

    def opened(self) -> set[str]:
        return {g.set_type for g in self.gaps if g.set_type}


# -- the words ---------------------------------------------------------------------------------------------


def flat(raw: str) -> str:
    """The words as every reader here reads them: one line per paragraph, its spacing collapsed, its case kept
    (the grammar reads "FI" and "SI" in capitals only), a set type an earlier answer spelled as its code written
    as its name (propounded ``spelled``). Quotes are compared after set_names.norm (``Words.find``)."""
    paragraphs = re.split(r"\n\s*\n", spelled(str(raw or "")))
    return "\n".join(p for p in (" ".join(unicodedata.normalize("NFKC", x).split()) for x in paragraphs) if p)


def _compared(text: str) -> str:
    """The text as quotes are compared with it (set_names.norm, line by line), the same length so a place found
    in one is the place in the other; plain lower case where norm would change the length."""
    out = "\n".join(set_names.norm(line) for line in text.split("\n"))
    return out if len(out) == len(text) else text.lower()


negated = set_clauses.negated


class Words:
    """The words split into sentences and clauses, each with its place in the text."""

    def __init__(self, raw: str, names: tuple[str, ...]) -> None:
        self.text = flat(raw)
        self.compared = _compared(self.text)
        self.names = names
        self.found = [(m.start, m.end, m.set_type) for m in set_names.mentions(self.text, names)]
        self.sentences = set_clauses.sentences(self.text)

    def sentence(self, i: int) -> tuple[int, int]:
        return next((s for s in self.sentences if s[0] <= i <= s[1]), (0, len(self.text)))

    def clauses(self, a: int, b: int) -> list[tuple[int, int]]:
        return set_clauses.clauses(self.text, a, b)

    def clause(self, i: int) -> tuple[int, int]:
        s = self.sentence(i)
        return next((c for c in self.clauses(*s) if c[0] <= i <= c[1]), s)

    def at(self, span: tuple[int, int]) -> str:
        return self.text[span[0] : span[1]]

    def find(self, quote: Any) -> tuple[int, int] | None:
        q = set_names.norm(str(quote or ""))
        i = self.compared.find(q) if q else -1
        return None if i < 0 else (i, i + len(q))

    def in_sentence(self, a: int, b: int) -> list[tuple[int, int, str]]:
        return [m for m in self.found if a <= m[0] and m[1] <= b]


# -- parties -----------------------------------------------------------------------------------------------


def _role(p: dict[str, Any]) -> str | None:
    role = p.get("role")
    value = role.get("value") if isinstance(role, dict) else role
    return str(value) if value else None


def _roles(p: dict[str, Any]) -> set[str]:
    """Every verified role of a planned party (records_contract.order_rules ``roles``), its first role among them."""
    out = {str(r["value"]) for r in p.get("roles") or [] if isinstance(r, dict) and r.get("value")}
    return out | ({str(_role(p))} if _role(p) else set())


def _distinct(p: dict[str, Any]) -> frozenset[str]:
    """A party's distinctive words: those of its printed name that alone name it (records_contract.order ``same``)."""
    name = str(p["name_as_printed"])
    return frozenset(w for w in re.findall(r"[a-z0-9]+", name.lower()) if order.same(w, name))


def _ids_in(words: str, parties: list[dict[str, Any]]) -> tuple[set[str], bool, set[str]]:
    """(the parties the words pick out, whether an all-word is there, words two parties share unsettled). A
    party whose every distinctive word is there is named, unless another so named holds all its words ("John
    Smith Trucking" names the company, not JOHN SMITH); a word left over names the one party it fits."""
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
    unsettled = {w for w, hit in shared.items() if not hit & ids}
    for role in order_rules.ROLES:
        if not re.search(rf"\b{re.escape(role)}\b", words, re.I):
            continue
        holders = [str(p["id"]) for p in parties if role in _roles(p)]
        if len(holders) == 1:
            ids.add(holders[0])
        elif not ids:
            unsettled.add(f"the {role}")  # a role no party, or more than one, is verified to hold: never guessed
    if re.search(r"\bdefendant\b", words, re.I) and not ids:
        if len(parties) == 1:
            ids.add(str(parties[0]["id"]))
        else:
            unsettled.add("the defendant")  # one defendant of several, not said which
    return ids, bool(_ALL_WORD.search(words)), unsettled


def _reach(w: Words, span: tuple[int, int], parties: list[dict[str, Any]]) -> set[str] | str:
    """The parties the un-negated words of ``span`` reach: those named, else every planned party; a reason
    string when a name two parties share is left unsettled."""
    said = " ".join(w.at(c) for c in w.clauses(*span) if not negated(w.at(c)))
    ids, every, shared = _ids_in(said, parties)
    if shared and not every:
        return f"a name two parties share ({', '.join(sorted(shared))})"
    return ids if ids and not every else {str(p["id"]) for p in parties}


def _named_ids(value: Any, parties: list[dict[str, Any]]) -> set[str] | None:
    """The planner's declared parties as ids: "all", or names each picking exactly one planned party (by its
    printed name, records_contract.order ``only``, or by a role only one party holds); None when absent; a
    set holding "?" when a name picks none or two."""
    if isinstance(value, str) and value.strip().lower() == "all":
        return {str(p["id"]) for p in parties}
    if not isinstance(value, list) or not [v for v in value if str(v).strip()]:
        return None
    printed = {str(p["name_as_printed"]): str(p["id"]) for p in parties}
    out: set[str] = set()
    for name in (str(v).strip() for v in value if str(v).strip()):
        one = order.only(name, list(printed))
        roles = [str(p["id"]) for p in parties for r in _roles(p) if re.search(rf"\b{re.escape(r)}\b", name, re.I)]
        out.add(printed[one] if one else roles[0] if len(roles) == 1 else "?")
    return out


def named_in(answer: str, parties: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The planned parties the firm's answer names in words that are not negated (a printed name, or a role only
    one holds); every party for "both", "all"; none when it names nobody or a name two parties share."""
    w = Words(answer, ())
    said = " ".join(w.at(c) for s in w.sentences for c in w.clauses(*s) if not negated(w.at(c)))
    ids, every, shared = _ids_in(said, parties)
    if shared and not every:
        return []
    return list(parties) if every else [p for p in parties if str(p["id"]) in ids]


def _segment(
    w: Words, m: tuple[int, int, str], sent: tuple[int, int], parties: list[dict[str, Any]]
) -> tuple[int, int]:
    """A set mention's own words: it and the words after it up to the next set mention not joined to it by a
    list word ("RFAs and RFPs to both" share "to both"); with the words before it when its own name nobody."""
    end, last = sent[1], m[1]
    for x in (x for x in w.in_sentence(*sent) if x[0] >= m[1]):
        if w.text[last : x[0]].strip(" ,/&+").lower() in ("", "and", "or", "the", "and the", "or the"):
            last = max(last, x[1])
            continue
        end = x[0]
        break
    ids, every, shared = _ids_in(w.text[m[0] : end], parties)
    if ids or every or shared:
        return (m[0], end)
    before = [x for x in w.in_sentence(*sent) if x[1] <= m[0]]
    return (before[-1][1] if before else sent[0], end)


# -- refusals ----------------------------------------------------------------------------------------------


def refused(w: Words, m: tuple[int, int, str]) -> bool:
    """Whether a negator refuses this mention (records_contract.set_clauses ``refused``)."""
    return set_clauses.refused(w.text, m[0], m[1], w.names)


# -- the decision ------------------------------------------------------------------------------------------

Mention = tuple[int, int, str]


#: A gap about the usual sets: a general ask, or a request naming no set at all, whose parties are not settled. A
#: party-only answer settles it (``settle_answer``).
USUAL = "usual_sets"
#: The words of a general ask that only introduce the sets named next: "the following discovery", "discovery:".
_APPOSITIVE_BEFORE = re.compile(r"\bfollowing\s+$", re.I)
_APPOSITIVE_AFTER = re.compile(r"^\s*(?:[:(\-]|namely\b|i\.e\.)", re.I)
_ONLY_AFTER = re.compile(r"^\s+only\b", re.I)


@dataclass
class _Run:
    """One decision in the making: the words, the planned parties, and every cell read so far. A cell is one
    (party id, set type); ``marks`` holds what the words back it with ("for": an accepted claim; "not": an agreed
    refusal reaching every party; "not!": an agreed refusal or exception naming the party), ``usual`` the cells a
    general ask backs, ``limited`` the parties a "just"/"only" claim limits to the sets it names."""

    w: Words
    parties: list[dict[str, Any]]
    answer: bool
    open_sets: frozenset[str]
    marks: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    sources: dict[tuple[str, str], str] = field(default_factory=dict)
    usual: dict[tuple[str, str], str] = field(default_factory=dict)
    limited: set[str] = field(default_factory=set)
    covered: set[Mention] = field(default_factory=set)
    gaps: list[Gap] = field(default_factory=list)

    @property
    def everyone(self) -> set[str]:
        return {str(p["id"]) for p in self.parties}

    @property
    def party_only(self) -> bool:
        return self.answer and not self.w.found

    def gap(self, set_type: str | None, why: str) -> None:
        self.gaps.append(Gap(set_type, why[:300]))

    def mark(self, ids: set[str], set_type: str, how: str, source: str = NAMED) -> None:
        for pid in ids:
            self.marks.setdefault((pid, set_type), set()).add(how)
            if how == "for":
                self.sources[(pid, set_type)] = ANSWER if self.answer else source


def _list_end(w: Words, m: Mention, sent: tuple[int, int]) -> int:
    """Where the list a set mention heads ends ("RFAs and RFPs": after "RFPs")."""
    last = m[1]
    for x in (x for x in w.in_sentence(*sent) if x[0] >= m[1]):
        if w.text[last : x[0]].strip(" ,/&+").lower() not in ("", "and", "or", "the", "and the", "or the"):
            break
        last = max(last, x[1])
    return last


def _limits(w: Words, m: Mention, sent: tuple[int, int]) -> bool:
    """A claim's set list governed by "just"/"only" ("just RFAs to the owner", "RFAs only to Acme"): the parties it
    reaches get those sets and none of the usual ones. "FROGs to Acme only" limits who gets FROGs, not Acme's sets."""
    clause = w.clause(m[0])
    return bool(_REPLACES.search(w.text[clause[0] : m[0]])) or bool(_ONLY_AFTER.match(w.text[_list_end(w, m, sent) :]))


def _asked_for(run: _Run, st: str, entry: dict[str, Any]) -> None:
    """One declared claim that a set is wanted, accepted only when code's own readers agree (module doc)."""
    w = run.w
    declared = _named_ids(entry.get("for"), run.parties)
    at = w.find(entry.get("for_quote"))
    if at is None:
        return run.gap(st, f"{st}: the words asking for it are not the firm's words")
    sent = w.sentence(at[0])
    inside = [m for m in w.in_sentence(*at) if m[2] == st]
    if at[1] > sent[1] or (not inside and not run.party_only):
        return run.gap(st, f"{st}: the words quoted for it do not name it in one sentence")
    if any(negated(w.at(c)) for c in w.clauses(*sent) if c[0] < at[1] and at[0] < c[1]):
        return run.gap(st, f"{st}: asked for in words with a negation ({w.at(sent)!r})")
    want = _reach(w, _segment(w, inside[0], sent, run.parties) if inside else sent, run.parties)
    if isinstance(want, str):
        return run.gap(st, f"{st}: {want}")
    if declared is None or declared != want:
        return run.gap(st, f"{st}: declared for {sorted(declared or [])}, the words reach {sorted(want)}")
    run.mark(want, st, "for")
    if inside and _limits(w, inside[0], sent):
        run.limited |= want
    run.covered |= {m for m in w.in_sentence(*sent) if m[2] == st and not negated(w.at(w.clause(m[0])))}
    return None


def _excepted(w: Words, sent: tuple[int, int], parties: list[dict[str, Any]], skip: tuple[int, int] | None) -> set[str]:
    """The parties a negated clause of the sentence names with no set ("except Acme", "but not on Park")."""
    out: set[str] = set()
    for c in w.clauses(*sent):
        if c != skip and negated(w.at(c)) and not set_names.types(w.at(c), w.names):
            out |= _ids_in(w.at(c), parties)[0]
    return out


def _left_out(run: _Run, st: str, entry: dict[str, Any]) -> None:
    """One declared refusal, accepted only when the refusal reader finds a negator governing that set, or a
    party in a sentence naming it ("FROGs to all defendants except Acme")."""
    w = run.w
    declared = _named_ids(entry.get("not_for"), run.parties)
    at = w.find(entry.get("not_for_quote"))
    if at is None or declared is None or "?" in declared:
        return run.gap(st, f"{st}: left out by words that are not the firm's, or for no party it names")
    sent = w.sentence(at[0])
    hits = [m for m in w.in_sentence(*sent) if m[2] == st]
    if not hits and not (run.party_only and st in run.open_sets):
        return run.gap(st, f"{st}: left out by words that do not name it")
    gone = [m for m in hits if refused(w, m)]
    if gone and REFUSALS_SETTLE:
        clause = w.clause(gone[0][0])
        ids, every, _ = _ids_in(w.at(clause), run.parties)
        want = ids if ids and not every else run.everyone
        if declared != want or want & _excepted(w, sent, run.parties, clause):
            return run.gap(st, f"{st}: declared left out for {sorted(declared)}, the words for {sorted(want)}")
        run.mark(want, st, "not!" if ids and not every else "not")
        run.covered |= set(gone)
        return None
    excepted = _excepted(w, sent, run.parties, None)
    if REFUSALS_SETTLE and excepted and declared == excepted:
        return run.mark(excepted, st, "not!")
    return run.gap(st, f"{st}: left out by words code does not read as leaving it out ({w.at(sent)!r})")


def _unaccounted(run: _Run) -> None:
    """Every set the firm's words name that no accepted claim accounts for, and every set-like word the grammar
    cannot read, is a gap."""
    for word in set_names.residue(run.w.text, run.w.names):
        run.gap(None, f"a word that may name a set, unread: {word!r}")
    for m in run.w.found:
        if m not in run.covered:
            said = run.w.at(run.w.clause(m[0]))
            how = "in words with a negation nothing settled" if negated(said) else "and not planned"
            run.gap(m[2], f"{m[2]}: named by the firm {how} ({said!r})")


def _general_asks(w: Words) -> list[re.Match[str]]:
    """The general asks in the words ("the usual discovery", "send discovery to both", "standard/full set"): in a
    clause with no negation, and not words that only introduce the sets named next ("the following discovery:")."""
    out = []
    for g in _GENERAL.finditer(w.text):
        nxt = next((m[0] for m in w.found if m[0] >= g.end()), None)
        intro = nxt is not None and bool(_APPOSITIVE_AFTER.match(w.text[g.end() : nxt]))
        if not negated(w.at(w.clause(g.start()))) and not intro and not _APPOSITIVE_BEFORE.search(w.text[: g.start()]):
            out.append(g)
    return out


def _usual(run: _Run, general: Any, ready: bool) -> None:
    """The standing default: a general ask backs the default Word sets (the form with them only when the library
    is ready and the form is never mentioned) for every party it reaches, beside any set named; a request that
    names no set and asks nothing in general backs them for the parties it reaches. Where sets are named, a general
    ask counts only when the planner declares it and code finds it; the two differing is a gap, never a guess."""
    w = run.w
    if run.answer:
        return None
    found = _general_asks(w)
    general = general if isinstance(general, dict) else None
    at = w.find(general.get("quote")) if general else None
    said = at is not None and bool(_GENERAL.search(w.at(at))) and not negated(w.at(w.clause(at[0])))
    if w.found and bool(found) != said:
        return run.gap(USUAL, "the reads differ on whether the firm asks for discovery in general")
    if w.found and not found:
        return None  # sets are named and nothing is asked in general
    spans = [_segment(w, (g.start(), g.end(), ""), w.sentence(g.start()), run.parties) for g in found]
    reach: set[str] = set()
    for span in spans or ([w.sentence(at[0])] if at else [(0, len(w.text))]):
        got = _reach(w, span, run.parties)
        if isinstance(got, str):
            return run.gap(USUAL, f"the usual sets: {got}")
        reach |= got
    declared = _named_ids(general.get("for"), run.parties) if general else None
    if declared is not None and declared != reach:
        return run.gap(USUAL, f"the usual sets: declared for {sorted(declared)}, the words reach {sorted(reach)}")
    mentioned = {m[2] for m in w.found}
    for pid in reach:
        for st in (*WORD_SETS, *((FROGS,) if ready and FROGS not in mentioned else ())):
            run.usual[(pid, st)] = DEFAULT if st == FROGS else GENERAL
    return None


def _entries(read: Any) -> list[tuple[str, dict[str, Any]]]:
    sets = read.get("sets") if isinstance(read, dict) else None
    return [(str(e["set_type"]), e) for e in sets or [] if isinstance(e, dict) and e.get("set_type") in ALL_SETS]


def _cells(run: _Run) -> tuple[dict[tuple[str, str], str], set[tuple[str, str]]]:
    """Each cell's one decision: made by an accepted claim, refused by an agreed refusal (a party named in an
    exception beats "all"), else made by the standing default unless a "just"/"only" claim limits its party."""
    made: dict[tuple[str, str], str] = {}
    gone: set[tuple[str, str]] = set()
    for key in {*run.marks, *run.usual}:
        how = run.marks.get(key, set())
        if "for" in how and "not" in how and "not!" not in how:
            run.gap(key[1], f"{key[1]}: asked for and left out for the same party")
        elif "for" in how and "not!" not in how:
            made[key] = run.sources[key]
        elif how & {"not", "not!"}:
            gone.add(key)
        elif key[0] not in run.limited:
            made[key] = run.usual[key]
    return made, gone


def _every_party_decided(run: _Run, made: dict[tuple[str, str], str], gone: set[tuple[str, str]]) -> None:
    """The invariant: every party the request names (by name, or by a role it is verified to hold) ends with a set
    made or an agreed refusal; one with neither is a gap, never "not covered"."""
    named, _, _ = _ids_in(run.w.text, run.parties)
    decided = {pid for pid, _ in (*made, *gone)}
    for p in run.parties:
        if str(p["id"]) in named and str(p["id"]) not in decided:
            run.gap(None if run.w.found else USUAL, f"{p['name_as_printed']}: named, and no set is made or refused")


def decide(
    read: Any,
    raw: str,
    parties: list[dict[str, Any]],
    ready: bool,
    *,
    answer: bool = False,
    open_sets: frozenset[str] = frozenset(),
) -> Decision:
    """Which sets each planned party gets from one passage of the firm's words and the planner's declared read
    of it (``order["read"]``: sets, general). ``ready``: the firm's library holds its served form sets. With
    ``answer``, the passage is the firm's answer to the one question: no usual sets, and words that name no
    set may speak to the ``open_sets`` (``settle_answer``)."""
    names = tuple(str(p.get("name_as_printed") or "") for p in parties)
    run = _Run(Words(raw, names), parties, answer, open_sets)
    for st, entry in _entries(read):
        if _named_ids(entry.get("for"), parties) is not None:
            _asked_for(run, st, entry)
        if _named_ids(entry.get("not_for"), parties) is not None or entry.get("not_for_quote"):
            _left_out(run, st, entry)
    _unaccounted(run)
    _usual(run, read.get("general") if isinstance(read, dict) else None, ready)
    made, gone = _cells(run)
    if not answer:
        _every_party_decided(run, made, gone)
    return Decision(made, gone, run.gaps, frozenset(m[2] for m in run.w.found))


# -- the firm's answer to the one question -----------------------------------------------------------------


def _split(read: Any, answer: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The planner's one read of request and answer, each claim given to the passage its quote is in (the
    answer's when it is there)."""
    read = read if isinstance(read, dict) else {}
    aw = Words(answer, ())
    req: dict[str, Any] = {"sets": [], "general": None}
    ans: dict[str, Any] = {"sets": [], "general": None, "answer_mode": read.get("answer_mode")}
    for st, e in _entries(read):
        for who, quote in (("for", "for_quote"), ("not_for", "not_for_quote")):
            if e.get(who) in (None, "", []) and not e.get(quote):
                continue
            part = {"set_type": st, who: e.get(who), quote: e.get(quote)}
            (ans if aw.find(e.get(quote)) else req)["sets"].append(part)
    general = read.get("general")
    if isinstance(general, dict):
        (ans if aw.find(general.get("quote")) else req)["general"] = general
    return req, ans


def resolved(request: str, answer: str, parties: list[dict[str, Any]], names: Any = ()) -> list[dict[str, Any]]:
    """The parties after the firm's answer to which one a name means: of the parties a name two of them share fits
    (in the request, or ``names``: records_contract.order ``ambiguous``), only those the answer names stay; every
    other party stays as it was. Unchanged when the answer names none of them."""
    shared = set(_ids_in(flat(request), parties)[2]) | {str(n) for n in names or ()}
    sharers = {str(p["id"]) for p in parties for n in shared if order.same(n, str(p["name_as_printed"]))}
    picked = {str(p["id"]) for p in named_in(answer, parties)}
    if not sharers & picked:
        return parties
    return [p for p in parties if str(p["id"]) not in sharers or str(p["id"]) in picked]


def _replaces(raw: str) -> bool:
    """Code's own read that an answer replaces the request's sets: "just"/"only" directly before its set list,
    or "nothing else"."""
    w = Words(raw, ())
    first = w.found[0] if w.found else None
    return bool(_NOTHING_ELSE.search(w.text)) or (first is not None and bool(_REPLACES.search(w.text[: first[0]])))


def _changed(req: Decision, ans: Decision, st: str) -> bool:
    """The answer speaks to a set the request already settled for other parties than the request did ("RFAs to
    Acme alone" when the request gave them to both)."""
    said = {k[0] for k in ans.made if k[1] == st}
    return (bool(said) and said != {k[0] for k in req.made if k[1] == st}) or any(
        k in req.made for k in ans.refused if k[1] == st
    )


def settle_answer(read: Any, request: str, answer: str, parties: list[dict[str, Any]], ready: bool) -> Decision:
    """The request and the firm's answer to the one question, settled by the same reading (design section 3): an
    answer naming no set speaks to the open sets (named parties get them, unnamed do not; naming nobody settles
    nothing); one naming sets overrides only what it speaks to, and replaces the request's sets only when the
    planner declares it and code finds "just"/"only" before the list or "nothing else"."""
    if not Words(answer, ()).found:  # it answers who: a name two parties share resolves that name, nothing else
        narrowed = resolved(request, answer, parties)
        if len(narrowed) < len(parties):
            return settle_answer(read, request, answer, narrowed, ready)
    req_read, ans_read = _split(read, answer)
    req = decide(req_read, request, parties, ready)
    opened = frozenset(req.opened())
    ans = decide(ans_read, answer, parties, ready, answer=True, open_sets=opened)
    out = _merged(req, ans, ans_read, answer, parties, opened, ready)
    if not out.gaps and not _replaces(answer):  # the invariant holds after an answer too
        named, decided = _ids_in(flat(request), parties)[0], {pid for pid, _ in (*out.made, *out.refused)}
        out.gaps = [Gap(None, f"{p['name_as_printed']}: named, and no set is made or refused") for p in parties
                    if str(p["id"]) in named - decided]  # fmt: skip
    out.mentioned = req.mentioned | ans.mentioned
    return out


def _merged(
    req: Decision,
    ans: Decision,
    ans_read: dict[str, Any],
    answer: str,
    parties: list[dict[str, Any]],
    opened: frozenset[str],
    ready: bool,
) -> Decision:
    if ans.gaps:
        return Decision(gaps=ans.gaps)
    if not ans.mentioned:
        return _party_only(req, ans, answer, parties, opened, ready)
    if _replaces(answer) != (ans_read.get("answer_mode") == "replaces"):
        return Decision(gaps=[Gap(None, "the reads differ on whether the answer replaces the request's sets")])
    if _replaces(answer):
        return Decision(dict(ans.made), set(ans.refused))
    if any(_changed(req, ans, st) for st in {s for _, s in req.made} - opened):
        return Decision(gaps=[Gap(None, "the answer changes who gets a set the request settled, with no 'only'")])
    made = {k: v for k, v in req.made.items() if k[1] not in opened and k not in ans.refused}
    made.update(ans.made)
    left = opened - {s for _, s in (*ans.made, *ans.refused)} - ({USUAL} if ans.made else set())
    gaps = [Gap(st, f"{st}: the answer does not settle it") for st in sorted(left)]
    if any(g.set_type is None for g in req.gaps):
        gaps.append(Gap(None, "the request left a word unread or a party unsettled that the answer does not name"))
    return Decision(made, set(ans.refused), gaps or ([] if made else [Gap(None, "no set for any party")]))


def _party_only(
    req: Decision, ans: Decision, answer: str, parties: list[dict[str, Any]], opened: frozenset[str], ready: bool
) -> Decision:
    """An answer that names no set ("Jane Doe", "the driver", "both"): the open sets for the parties it names, the
    usual sets where the question was about them (``USUAL``); every other cell keeps the request's decision."""
    reach = {str(p["id"]) for p in named_in(answer, parties)}
    if reach and not req.gaps and req.made:
        return req  # it named who, and the request settles the rest (a name two parties shared: ``resolved``)
    if any(g.set_type is None for g in req.gaps) or not opened or not reach:
        return Decision(gaps=[Gap(None, "the answer names no set and settles no party")])
    made = {k: v for k, v in req.made.items() if k[1] not in opened}
    made.update({(pid, st): ANSWER for st in opened - {USUAL} for pid in reach})
    if USUAL in opened:
        form = (FROGS,) if ready and FROGS not in req.mentioned else ()
        made.update({(pid, st): ANSWER for st in WORD_SETS for pid in reach if (pid, st) not in req.refused})
        made.update({(pid, st): DEFAULT for st in form for pid in reach})
    made.update({k: v for k, v in ans.made.items() if k[1] in opened})
    return Decision(made, set(req.refused))



# == THE TWO-READ CONTRACT (tworeads design, PR #4611). Signatures fixed for builders 2 and 3; bodies follow. ==
#
# A read is the cell table one model writes (briefs/read_v5.txt for read A, briefs/sets_v1.txt for B and C):
#   {"refs": [{"quote": str, "parties": "all" | [name as printed, ...]}],
#    "cells": [{"party": name as printed, "set": set type, "state": "made"|"not_made"|"unsure",
#               "basis": "named"|"usual"|"refused"|"limited"|"not_asked"|None, "quotes": [str], "ref": int|None}],
#    "passing": [{"party": name as printed, "quote": str}]}
# Total: one cell per eligible party x each of ALL_SETS. Missing or malformed = Fault("shape") = run that read again.

#: On disagreement, or one read failing a check, a third blind read (sets:c) may settle it, only by matching A's or
#: B's whole table exactly.
TIEBREAK = True
MADE, NOT_MADE, UNSURE = "made", "not_made", "unsure"
#: A cell's outcome, as tables are compared and as order.json stores frozen cells.
OUT_NAMED, OUT_USUAL, OUT_NOT, OUT_UNSURE = "made:named", "made:usual", "not_made", "unsure"
Key = tuple[str, str]  # (party id, set type)


@dataclass(frozen=True)
class Cell:
    """One verified cell: the party's id (resolved from its printed name), the set type, state, basis, the
    firm's quotes and the index of the ref naming who."""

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
        raise NotImplementedError


@dataclass(frozen=True)
class Fault:
    """Why one read failed: ``check`` is "shape" (malformed or not total: run the read again, never the firm) or
    the failed check "a" (quote not verbatim), "b" (set not named / usual not default / usual party not whole),
    "c" (a ref does not resolve), "d" (a named party uncovered), "f" (a set name outside every quote, or unread)."""

    check: str
    why: str


def table(read: Any, words: str | tuple[str, ...], parties: list[dict[str, Any]], defaults: tuple[str, ...]) -> Table | Fault:
    """One read verified against the firm's words (request, or request and answer: quotes may come from either)
    and the eligible parties (dicts with id, name_as_printed, role/roles). ``defaults``: the firm's usual sets
    (propounded.default_sets(ready)). Returns the Table, or the first Fault."""
    raise NotImplementedError


def settle(
    reads: list[Any],
    words: str | tuple[str, ...],
    parties: list[dict[str, Any]],
    defaults: tuple[str, ...],
    frozen: dict[Key, str] | None = None,
    open: frozenset[Key] | None = None,  # noqa: A002 - the design's own word
) -> Decision:
    """The decision from ``reads`` = [A, B], or [A, B, C] after the tiebreak (C counts only when its whole table
    equals A's or B's and both pass every check). Round one: frozen and open are None. The answer round: reads
    are the two answer reads over request and answer; ``frozen`` (outcomes of round one's agreed cells) never
    change, only ``open`` cells are taken from the answer; an answer quote speaking to a frozen cell with another
    outcome holds. The Decision carries: made/refused/gaps (the lines and the question), ``disagreed`` (run
    sets:c, then call again with three reads), ``again`` (indexes of reads to run again for bad shape),
    ``agreed`` and ``open`` (store in order.json with ``stored``; pass back with ``restored``)."""
    raise NotImplementedError


def from_cells(
    read: Any, words: str | tuple[str, ...], parties: list[dict[str, Any]], defaults: tuple[str, ...]
) -> Decision:
    """A Decision from one table already agreed elsewhere (the reply step's agreed table becoming the order's
    cells, never re-read): checks a, b, c, d, f applied once, no agreement step. ``words`` are needed because
    checks a, d and f read them. A failed check is a gap (the question); bad shape sets ``again`` = (0,)."""
    raise NotImplementedError


def stored(decision: Decision) -> dict[str, Any]:
    """The decision's agreed and open cells as JSON for order.json:
    {"frozen": [{"party": id, "set": st, "outcome": OUT_*}], "open": [{"party": id, "set": st}]}."""
    raise NotImplementedError


def restored(saved: Any) -> tuple[dict[Key, str], frozenset[Key]]:
    """``stored`` read back as settle's (frozen, open). None or {} (a v6 job waiting on set_unclear): ({}, None),
    every cell open."""
    raise NotImplementedError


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
    "ANSWER",
    "DEFAULT",
    "GENERAL",
    "NAMED",
    "REFUSALS_SETTLE",
    "USUAL",
    "Cell",
    "Decision",
    "Fault",
    "from_cells",
    "TIEBREAK",
    "Table",
    "restored",
    "settle",
    "stored",
    "table",
    "Gap",
    "decide",
    "flat",
    "lines_of",
    "named_in",
    "resolved",
    "negated",
    "refused",
    "settle_answer",
    "with_lines",
]
