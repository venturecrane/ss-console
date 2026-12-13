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
from records_contract import order, set_names

ALL_SETS = (*WORD_SETS, FROGS)
#: Why a line is on the order: the firm named its set, it asked for discovery with no set named (the usual
#: sets), the form came with the usual sets because the library is ready for it, or the firm's answer to the
#: one question named it.
NAMED, GENERAL, DEFAULT, ANSWER = "named", "general", "default", "answer"
#: An agreed refusal (planner and code both read it) leaves the set out without asking (the lead's call).
REFUSALS_SETTLE = True

#: Count and limit words, taken out before negation is read ("no more than 35" refuses nothing).
_COUNTED = re.compile(
    r"\b(?:no|not)\s+(?:more|fewer|less|greater)\s+than\b|\bnot\s+to\s+exceed\b|\bno\s+(?:limit|cap|maximum)\b"
    r"|\bwithout\s+(?:a\s+|any\s+)?(?:limit|cap)\b|\bnot\s+(?:over|above|beyond|under)\b",
    re.I,
)
_NEG = re.compile(
    r"\b(?:no|not|never|without|except|excluding|exclude|skip|omit|minus|instead|rather|already|unless|neither"
    r"|nor)\b|n't\b|\bhold\s+off\b|\bleave\s+out\b|\bother\s+than\b|\bleft\s+out\b",
    re.I,
)
#: A negator directly governing a set mention (or the list it heads): "no", "without the", "skip the".
_REFUSE_BEFORE = re.compile(
    r"(?:\b(?:no|not|without|except(?:\s+for)?|excluding|skip|omit|minus|hold\s+off\s+on|leave\s+out|other\s+than"
    r"|(?:do\s+not|don't|no)\s+need|already\s+(?:served|sent|propounded|did|have))\s+(?:the\s+|any\s+|our\s+|more\s+)?)$",
    re.I,
)
#: "<set> already served" (only with "already" or "we"), "<set> are not needed".
_REFUSE_AFTER = re.compile(
    r"\s*(?:(?:(?:were|was|are|is|have\s+been|has\s+been)\s+)?already\s+(?:been\s+)?(?:served|sent|propounded|done|out)"
    r"|we\s+(?:already\s+)?(?:served|sent|propounded)|(?:are|is)\s+not\s+needed)\b",
    re.I,
)
#: A negated set that is the subject of a statement, not a refusal: "No FROGs were served", "No FROGs yet?".
_STATEMENT_AFTER = re.compile(r"\s*(?:were|was|are|is|have|has|had|went|yet|so\s+far)\b", re.I)
_LIST_JOIN = re.compile(r"(?:,|\bor\b|\band\b|/|&|\+)\s*$", re.I)
_ALL_WORD = re.compile(r"\b(?:all|both|each|every|everyone|everybody)\b|\bdefendants\b|\bparties\b", re.I)
_GENERAL = re.compile(
    r"\bdiscovery\b|\beverything\b|\bthe\s+usual\b|\bstandard\s+(?:set|sets|package|written)\b"
    r"|\ball\s+(?:the\s+)?sets\b|\bfull\s+set\b",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_CLAUSE = re.compile(
    r"\s*(?:,\s*(?=(?:but|except|no|not|without|excluding|exclude|minus|other|skip|omit|hold\s+off|leave\s+out|we\s+already|already)\b)"
    r"|\s(?=(?:but|except|excluding|without|however|minus)\b)|\s-\s|[()\[\]])\s*",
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


def negated(clause: str) -> bool:
    """A clause holds a negation, once count and limit words are taken out."""
    return bool(_NEG.search(_COUNTED.sub(" ", clause)))


class Words:
    """The words split into sentences and clauses, each with its place in the text."""

    def __init__(self, raw: str, names: tuple[str, ...]) -> None:
        self.text = flat(raw)
        self.compared = _compared(self.text)
        self.names = names
        self.found = [(m.start, m.end, m.set_type) for m in set_names.mentions(self.text, names)]
        self.sentences = _spans(self.text, _SENTENCE, 0, len(self.text))

    def sentence(self, i: int) -> tuple[int, int]:
        return next((s for s in self.sentences if s[0] <= i <= s[1]), (0, len(self.text)))

    def clauses(self, a: int, b: int) -> list[tuple[int, int]]:
        return _spans(self.text, _CLAUSE, a, b)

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


def _spans(text: str, split: re.Pattern[str], a: int, b: int) -> list[tuple[int, int]]:
    out, start = [], a
    for m in split.finditer(text, a, b):
        if text[start : m.start()].strip():
            out.append((start, m.start()))
        start = m.end()
    if text[start:b].strip():
        out.append((start, b))
    return out


# -- parties -----------------------------------------------------------------------------------------------


def _role(p: dict[str, Any]) -> str | None:
    role = p.get("role")
    value = role.get("value") if isinstance(role, dict) else role
    return str(value) if value else None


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
    for p in parties:
        role = _role(p)
        holders = [q for q in parties if _role(q) == role]
        if role and len(holders) == 1 and re.search(rf"\b{re.escape(role)}\b", words, re.I):
            ids.add(str(p["id"]))
    if len(parties) == 1 and re.search(r"\bdefendant\b", words, re.I):
        ids.add(str(parties[0]["id"]))
    return ids, bool(_ALL_WORD.search(words)), {w for w, hit in shared.items() if not hit & ids}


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
        roles = [
            str(p["id"]) for p in parties if _role(p) and re.search(rf"\b{re.escape(str(_role(p)))}\b", name, re.I)
        ]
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
    """Code's narrow refusal reader for one mention: a negator directly before it or the list it is in, or
    "already served" after it; never a negated set that is the subject of a statement ("No FROGs were served
    last time", "No FROGs yet?")."""
    c = w.clause(m[0])
    before, after = w.text[c[0] : m[0]], w.text[m[1] : c[1]]
    while (j := _LIST_JOIN.search(before)) is not None:
        head = before[: j.start()]
        earlier = [(m.start, m.end) for m in set_names.mentions(head, w.names)]
        if not earlier or head[earlier[-1][1] :].strip():
            break
        before = head[: earlier[-1][0]]
    if _REFUSE_AFTER.match(after):
        return True
    return bool(_REFUSE_BEFORE.search(before)) and not _STATEMENT_AFTER.match(after)


# -- the decision ------------------------------------------------------------------------------------------

Mention = tuple[int, int, str]


@dataclass
class _Run:
    """One decision in the making: the words, the planned parties, and what has been read so far."""

    w: Words
    parties: list[dict[str, Any]]
    answer: bool
    open_sets: frozenset[str]
    marks: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    sources: dict[tuple[str, str], str] = field(default_factory=dict)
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


def _asked_for(run: _Run, st: str, entry: dict[str, Any]) -> None:
    """One declared claim that a set is wanted, accepted only when code's own readers agree (module doc)."""
    w = run.w
    declared = _named_ids(entry.get("for"), run.parties)
    at = w.find(entry.get("for_quote"))
    if at is None:
        return run.gap(st, f"{st}: the words asking for it are not the firm's words")
    sent = w.sentence(at[0])
    inside = [m for m in w.in_sentence(*at) if m[2] == st]
    if at[1] > sent[1] or (not inside and not (run.party_only and st in run.open_sets)):
        return run.gap(st, f"{st}: the words quoted for it do not name it in one sentence")
    if any(negated(w.at(c)) for c in w.clauses(*sent) if c[0] < at[1] and at[0] < c[1]):
        return run.gap(st, f"{st}: asked for in words with a negation ({w.at(sent)!r})")
    want = _reach(w, _segment(w, inside[0], sent, run.parties) if inside else sent, run.parties)
    if isinstance(want, str):
        return run.gap(st, f"{st}: {want}")
    if declared is None or declared != want:
        return run.gap(st, f"{st}: declared for {sorted(declared or [])}, the words reach {sorted(want)}")
    run.mark(want, st, "for")
    run.covered |= {m for m in w.in_sentence(*sent) if m[2] == st and not negated(w.at(w.clause(m[0])))}
    return None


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
        ids, every, _ = _ids_in(w.at(w.clause(gone[0][0])), run.parties)
        want = ids if ids and not every else run.everyone
        if declared != want:
            return run.gap(st, f"{st}: declared left out for {sorted(declared)}, the words for {sorted(want)}")
        run.mark(want, st, "not!" if ids and not every else "not")
        run.covered |= set(gone)
        return None
    excepted: set[str] = set()
    for c in w.clauses(*sent):
        if negated(w.at(c)) and not set_names.types(w.at(c), w.names):
            excepted |= _ids_in(w.at(c), run.parties)[0]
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


def _affirmed(w: Words, set_types: tuple[str, ...]) -> bool:
    return any(m[2] in set_types and not negated(w.at(w.clause(m[0]))) for m in w.found)


def _usual(run: _Run, general: Any, ready: bool) -> None:
    """A request that names no Word set outside a negated clause gets the usual sets (the form with them only when
    the library is ready and the form is never mentioned). Named with the form alone, the usual sets come too
    only when the planner declares ``general`` and code finds a general word; the two differing is a gap."""
    w = run.w
    if run.answer or _affirmed(w, WORD_SETS):
        return None
    found = [g for g in _GENERAL.finditer(w.text) if not negated(w.at(w.clause(g.start())))]
    general = general if isinstance(general, dict) else None
    at = w.find(general.get("quote")) if general else None
    if _affirmed(w, (FROGS,)):
        said = at is not None and bool(_GENERAL.search(w.at(at))) and not negated(w.at(w.clause(at[0])))
        if bool(found) != said:
            return run.gap(None, "the form is named with no Word set, and the reads differ on the usual sets")
        if not said:
            return None
    want: set[str] | str = run.everyone
    if general is not None and general.get("for") not in (None, "", []):
        span = w.sentence(at[0]) if at else (w.sentence(found[0].start()) if found else (0, len(w.text)))
        want = _reach(w, span, run.parties)
        declared = _named_ids(general.get("for"), run.parties)
        if isinstance(want, str) or declared != want:
            return run.gap(None, f"the usual sets: declared for {sorted(declared or [])}, the words reach {want}")
    mentioned = {m[2] for m in w.found}
    for st in (*WORD_SETS, *((FROGS,) if ready else ())):
        if st not in mentioned:
            run.mark(set(want), st, "for", DEFAULT if st == FROGS else GENERAL)
    return None


def _entries(read: Any) -> list[tuple[str, dict[str, Any]]]:
    sets = read.get("sets") if isinstance(read, dict) else None
    return [(str(e["set_type"]), e) for e in sets or [] if isinstance(e, dict) and e.get("set_type") in ALL_SETS]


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
    made: dict[tuple[str, str], str] = {}
    gone: set[tuple[str, str]] = set()
    for key, how in run.marks.items():
        if how == {"for"}:
            made[key] = run.sources[key]
        elif "for" not in how or "not!" in how:
            gone.add(key)  # a refusal, or the party named in an exception beats "all"
        else:
            run.gap(key[1], f"{key[1]}: asked for and left out for the same party")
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
    req_read, ans_read = _split(read, answer)
    req = decide(req_read, request, parties, ready)
    opened = frozenset(req.opened())
    ans = decide(ans_read, answer, parties, ready, answer=True, open_sets=opened)
    out = _merged(req, ans, ans_read, answer, parties, opened)
    out.mentioned = req.mentioned | ans.mentioned
    return out


def _merged(
    req: Decision,
    ans: Decision,
    ans_read: dict[str, Any],
    answer: str,
    parties: list[dict[str, Any]],
    opened: frozenset[str],
) -> Decision:
    if ans.gaps:
        return Decision(gaps=ans.gaps)
    if not ans.mentioned:
        return _party_only(req, ans, answer, parties, opened)
    if _replaces(answer) != (ans_read.get("answer_mode") == "replaces"):
        return Decision(gaps=[Gap(None, "the reads differ on whether the answer replaces the request's sets")])
    if _replaces(answer):
        return Decision(dict(ans.made), set(ans.refused))
    if any(_changed(req, ans, st) for st in {s for _, s in req.made} - opened):
        return Decision(gaps=[Gap(None, "the answer changes who gets a set the request settled, with no 'only'")])
    made = {k: v for k, v in req.made.items() if k[1] not in opened and k not in ans.refused}
    made.update(ans.made)
    left = opened - {s for _, s in (*ans.made, *ans.refused)}
    gaps = [Gap(st, f"{st}: the answer does not settle it") for st in sorted(left)]
    if any(g.set_type is None for g in req.gaps):
        gaps.append(Gap(None, "the request left a word unread or a party unsettled that the answer does not name"))
    return Decision(made, set(ans.refused), gaps or ([] if made else [Gap(None, "no set for any party")]))


def _party_only(
    req: Decision, ans: Decision, answer: str, parties: list[dict[str, Any]], opened: frozenset[str]
) -> Decision:
    """An answer that names no set ("Jane Doe", "the driver", "both"): the open sets for the parties it names."""
    reach = {str(p["id"]) for p in named_in(answer, parties)}
    if reach and not req.gaps and req.made:
        return req  # it named who, and the request settles the rest (a scope name two parties shared: planned.py)
    if any(g.set_type is None for g in req.gaps) or not opened or not reach:
        return Decision(gaps=[Gap(None, "the answer names no set and settles no party")])
    made = {k: v for k, v in req.made.items() if k[1] not in opened}
    made.update({(pid, st): ANSWER for st in opened for pid in reach})
    made.update({k: v for k, v in ans.made.items() if k[1] in opened})
    return Decision(made, set(req.refused))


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
    source; a planned party with no line moved to ``excluded`` as not requested, so the reply never names it."""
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
    "Decision",
    "Gap",
    "decide",
    "flat",
    "lines_of",
    "named_in",
    "negated",
    "refused",
    "settle_answer",
    "with_lines",
]
