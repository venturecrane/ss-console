"""Who a request serves, read from the request and verified against a caption: the shared party rules.

Ported whole from the drafting job (operator/runners/jobs/jobs/drafting/parties.py, 2026-12-09) so the
request planner and the drafting job read parties by one set of rules in one home: ``resolve``,
``named_in``, ``near_misses``, the scope patterns (``_EVERY``, ``_DEFENSE``, ``_ONLY``, ``_BARE_ONLY``) and
the surname-first rule. The drafting job imports these from here; what writes a party into a set
(``bind``) and what reads a job's own files stays with the job. Stdlib only, by this package's rule.

**The design: the request names the parties, the caption verifies them.** A
court's caption prints its defendants in one string, segmented any number of
ways ("<District>, City of X, State of CA, and DOES 1 - 100": is "City of X" a
party, or where the District is?). Three rehearsals on the real file showed a
grammar for that string always guesses wrong somewhere, so code never decides
a caption's segmentation on its own. It cuts every caption value into pieces
at commas, semicolons and "and", and takes each piece and each run of up to
three adjacent pieces, as printed, as a CANDIDATE name. A party is a candidate
the attorney's request prints (case-insensitive, whole words; the longest
wins). A single piece also matches when the request's spelling carries up to
two extra words among its words, in order ("Northfield Joint Union High
School District" names the caption's "Northfield Joint Union School
District"); one phrase that could be two caption parties stops. A capitalized
phrase carrying half or more of an unnamed party's words is a near miss and
stops, quoting both spellings: a party is never dropped silently. A caption's
person printed surname first ("DOE, JANE": two pieces joined by one comma) is
also named by the request's given-first spelling ("Jane Doe"), the same whole
words, with one middle name or initial printed on one side only (2026-11-23: a
request named four individuals given name first, the caption printed each
surname first, no name matched and the paid job stopped); the party planned is
the caption's printed form. So the request decides the split: "City of X" named in the request is
its own party even inside the District's value.

* Two or more distinct names in the request: one unit per (named party, set).
* A "to X only" line (the attorney's words, or SMD's hand line on a
  re-submitted job: the envelope's only free text is ``request_text``) narrows
  the plan to exactly those names, even one.
* "all / each / both defendants", or "to the defense" when the request names
  no party (never "the defense's expert", "defense counsel" or "on the defense
  of immunity"), uses the caption's parties only when every value splits
  cleanly into whole parties (``entities``: no qualifier such as "City of X"
  or "State of CA" after a name); else it stops. "To the defense" when our
  client is a defendant on the caption is our own side: it stops too.
* Two names in the request that are one caption span, a scope name that is no
  candidate, or a request naming none of several defendants: stop
  (``party_unknown``, SMD alerted). Never a guess.
* A shorter spelling of one caption party ("<Name> School District" for
  "<Name> City School District") names it; a second party phrase in the same
  sending list that names no caption party stops (``party_phrase.py``).
* One name, or none, with one defendant on the caption: no parties are
  planned, and the job drafts exactly as it always did.

"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import person_name
from .party_words import Undecided, _entity, _ENTITY, _noise, _tokens, _words_all, entities  # the caption's words

#: Words that never identify a party on their own.
_STOP = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())
#: Every defendant, in so many words.
_EVERY = re.compile(
    r"(?i)\b(?:both|all|each|every)\s+(?:of\s+the\s+)?(?:named\s+)?(?:defendants?|responding\s+parties|parties)\b"
    r"|\b(?:to|on|upon)\s+(?:the\s+)?defendants\b"
)
#: "Send to the defense" (2026-11-19: a request in these words ran 32 minutes,
#: paid, then failed party_unknown). Every defendant only in a sending phrase
#: ("to / on / upon the defense") and only when the request names no party
#: (``resolve``); never "on the defense of immunity", "the defense's expert",
#: "the defense counsel", "the defense firm", "the defense has refused".
_DEFENSE = re.compile(
    r"(?i)\b(?:to|on|upon)\s+the\s+defen[cs]e\b"
    r"(?!\s*['’]s?\b|\s+(?:counsel|attorneys?|experts?|lawyers?|firm|team|of|in|has|have|is|was|will|would|"
    r"case|side|table|theory|position|argument)\b)"
)
#: A line limiting the parties ("to the School District only", "only to the City").
_ONLY = re.compile(
    r"(?i)\bto\s+(?P<a>(?:[^.;\n]|\.(?=\S)|\.(?=\s+only\b))+?)\s+only\b|\bonly\s+(?:to|on|upon)\s+(?P<b>[^.;\n]+)"
)
#: "<party> only", the clause before it (SMD's hand line: "SMD: <party> only").
_BARE_ONLY = re.compile(r"(?P<c>[^.;:\n]+?)\s+only\b", re.I)


_SEP = re.compile(r"[;,]|\band\b", re.I)
_RUN = 3  # a candidate spans at most this many adjacent pieces
_EXTRA = 2  # words a request's spelling of a name may carry that the caption's lacks
#: Words a near miss never counts ("the City of", "and").
_DETERMINERS = frozenset("the of a an and to for at in on by".split())


class PartyUnknown(ValueError):
    """The request's parties cannot be read from it and the caption with certainty."""


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(s).lower()) if w not in _STOP]


def _within(inner: list[str], outer: list[str]) -> tuple[int, int] | None:
    """Where ``inner``'s words all appear in order inside ``outer`` with at most
    ``_EXTRA`` extra words among them ("Northfield Joint Union School District"
    inside "Northfield Joint Union High School District"): (first, last) index
    in ``outer``, or None."""
    if not inner:
        return None
    for i, w in enumerate(outer):
        if w != inner[0]:
            continue
        k, extra, j = 1, 0, i
        while k < len(inner) and extra <= _EXTRA:
            j += 1
            if j >= len(outer):
                break
            if outer[j] == inner[k]:
                k += 1
            else:
                extra += 1
        if k == len(inner) and extra <= _EXTRA:
            return i, j
    return None


def same(a: str, b: str) -> bool:
    """One party in two spellings: one's words inside the other's (``_within``)."""
    x, y = _words(a), _words(b)
    return bool(x and y) and (_within(x, y) is not None or _within(y, x) is not None)


# ---- the caption's candidates ------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    value: int  # which caption value
    start: int  # its span in that value
    end: int
    text: str  # as printed
    pieces: int = 1  # adjacent pieces it spans: a run is matched exactly, a piece by ``_within``


def _pieces(value: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for m in [*_SEP.finditer(value), None]:
        end = m.start() if m else len(value)
        seg = value[pos:end]
        if seg.strip():
            lead = len(seg) - len(seg.lstrip())
            spans.append((pos + lead, pos + len(seg.rstrip())))
        pos = m.end() if m else len(value)
    return spans


def candidates(values: list[str]) -> list[Candidate]:
    """Every name the caption values could print: each piece, and each run of
    up to three adjacent pieces, as printed; never a fictitious entry, a
    description or a suffix alone."""
    out: list[Candidate] = []
    for vi, v in enumerate(values):
        sp = _pieces(v)
        for i in range(len(sp)):
            for j in range(i, min(i + _RUN, len(sp))):
                a, b = sp[i][0], sp[j][1]
                text = v[a:b]
                if any(_noise(v[x:y]) for x, y in (sp[i], sp[j])) or not _entity(text):
                    continue
                out.append(Candidate(vi, a, b, text, j - i + 1))
    return out


def _pattern(text: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in text.split()]
    return re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(words) + r"(?![A-Za-z0-9])", re.I)


def _surname_first(name: str) -> tuple[str, str] | None:
    """A person printed "SURNAME, GIVEN [MIDDLE]" (two pieces joined by one
    comma, one to three words each, no entity or suffix word): (given, surname)
    as printed; None for any other name."""
    sp = _pieces(name)
    if len(sp) != 2 or name[sp[0][1] : sp[1][0]].strip() != ",":
        return None
    sur, giv = (name[a:b] for a, b in sp)
    s_words, g_words = _words_all(sur), _words_all(giv)
    if not (0 < len(s_words) <= 3 and 0 < len(g_words) <= 3):
        return None
    if any(w in _ENTITY or w in _STOP for w in s_words + g_words):
        return None
    return giv, sur


def _given_first_hits(text: str, c: Candidate) -> list[tuple[int, int, Candidate]]:
    """Where ``text`` names the caption's surname-first person ``c`` given name first."""
    got = _surname_first(c.text)
    if got is None:
        return []
    toks = _tokens(text)
    found = person_name.spans([t for t, _a, _b in toks], _words_all(got[0]), _words_all(got[1]), _DETERMINERS)
    return [(toks[i][1], toks[j][2], c) for i, j in found]


def _hits(text: str, c: Candidate) -> list[tuple[int, int, Candidate]]:
    """Where ``text`` names ``c``: a run of pieces word for word (a surname-first
    person also given name first), a single piece also with up to ``_EXTRA``
    extra words in the request's spelling."""
    if c.pieces > 1:
        exact = [(m.start(), m.end(), c) for m in _pattern(c.text).finditer(text or "")]
        return exact + _given_first_hits(text, c)
    toks, mine, out = _tokens(text), [t for t, _a, _b in _tokens(c.text)], []
    words = [t for t, _a, _b in toks]
    at = 0
    while at < len(words):
        got = _within(mine, words[at:])
        if got is None:
            break
        i, j = at + got[0], at + got[1]
        out.append((toks[i][1], toks[j][2], c))
        at = j + 1
    return out


def _related(a: Candidate, b: Candidate) -> bool:
    return a.value == b.value and a.start < b.end and b.start < a.end


def named_in(text: str, cands: list[Candidate]) -> list[Candidate]:
    """The candidates ``text`` names, longest first where they overlap, in
    the order the text names them; one per span of the text. One phrase of
    the text naming two unrelated candidates stops (``PartyUnknown``). A
    short reference ("to the school district") names a party only as its
    unique tail (``party_tail.py``), a shorter spelling ("to the <Name> School
    District") only as ``party_phrase.py`` allows."""
    from . import party_phrase, party_tail  # they import this module's helpers

    hits = [h for c in cands for h in _hits(text, c)] + party_tail.hits(text, cands) + party_phrase.hits(text, cands)
    hits.sort(key=lambda h: (-(h[1] - h[0]), h[0]))
    taken: list[tuple[int, int, Candidate]] = []
    for h in hits:
        over = [t for t in taken if h[0] < t[1] and t[0] < h[1]]
        if over and not all(_related(h[2], t[2]) for t in over):
            raise PartyUnknown(
                f'the request\'s "{text[h[0] : h[1]][:80]}" could be "{h[2].text}" or "{over[0][2].text}" on the caption'
            )
        if not over:
            taken.append(h)
    out: list[Candidate] = []
    for _s, _e, c in sorted(taken, key=lambda h: h[0]):
        if not any(o.text.lower() == c.text.lower() for o in out):
            out.append(c)
    return out


def near_misses(text: str, cands: list[Candidate], named: list[Candidate]) -> None:
    """``PartyUnknown`` when a phrase of ``text`` outside every name found
    carries half or more of a caption party's distinctive words without naming
    it: a spelling code could not match, never planned around (2026-11-05)."""
    rest = text or ""
    for c in named:
        for a, b, _c in _hits(rest, c):
            rest = rest[:a] + " " * (b - a) + rest[b:]
    # A phrase's capitalized words: a name is capitalized; "the city's records" is not one.
    phrases = [
        {m.group(0).lower() for m in re.finditer(r"\b[A-Z0-9][A-Za-z0-9']*", p)}
        for p in re.split(r"[.;,\n]|\band\b", rest)
    ]
    for c in cands:
        if c.pieces > 1 or _JURISDICTION.match(c.text) or any(_related(c, n) for n in named):
            continue  # a pure jurisdiction ("State of CA") qualifies a party; it is never chased
        mine = set(_words_all(c.text)) - _DETERMINERS
        for ph in phrases:
            shared = sum(w in ph for w in mine)
            if shared >= 2 and 2 * shared > len(mine):
                raise PartyUnknown(
                    f'the request may mean "{c.text}" but does not name it as the caption does (a phrase carries '
                    + ", ".join(sorted(w for w in mine if w in ph))
                    + ")"
                )


#: A caption piece that is a jurisdiction and nothing more ("State of CA", "County of X").
_JURISDICTION = re.compile(r"(?i)^(?:the\s+)?(?:state|county|city|commonwealth|territory)\s+of\s+[A-Za-z.' ]{1,40}$")
#: A sign-off line: what follows is the signature, not the request.
_SIGN_OFF = re.compile(r"(?i)^\s*(?:thanks|thank\s+you|regards|best(?:\s+regards)?|sincerely)\b[\s,.!]*$")
#: A line of only a person's name (one to three capitalized words, no party word).
_NAME_LINE = re.compile(r"^\s*[A-Z][a-z'.-]+(?:\s+[A-Z][a-z'.-]+){0,2}\s*$")
_STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK "
    "OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
_STATE_NAMES = (
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|"
    "Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|"
    "Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|"
    "Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
    "West Virginia|Wisconsin|Wyoming"
)
#: An address line: a ZIP after a state ("CA 95555", "California 95555"), or a street word and a
#: five-digit number on one line. A bare five-digit number ("Case No. 34567") is not an address.
_ZIP = re.compile(r"\b(?:" + "|".join(_STATES) + "|" + _STATE_NAMES + r")\.?,?\s+\d{5}(?:-\d{4})?\b")
_STREET = re.compile(r"(?i)\b(?:st|ave|blvd|rd|suite|ste)\b\.?")
_FIVE = re.compile(r"\b\d{5}(?:-\d{4})?\b")


def _address(ln: str) -> bool:
    return bool(_ZIP.search(ln) or (_STREET.search(ln) and _FIVE.search(ln)))


_PHONE = re.compile(r"(?i)\b(?:tel|phone|fax|facsimile)\b|\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b")
#: Words that START a new block after a signature: SMD's hand line, a requester's added words.
_BLOCK = re.compile(r"(?i)^\s*[\[(]?\s*(?:SMD\b|Added by .+ in the same email thread:)")


def request_body(text: str) -> str:
    """The request without its signature or quoted reply: after a sign-off line
    (or a line of only a name) nothing is read until SMD's hand line or the
    requester's added words begin a new block; a quoted ("> ") line, and a line
    carrying a ZIP code or a phone or fax number, is never read. The firm's
    address ("..., CA 95555") is not a party."""
    out, signed = [], False
    for ln in (text or "").splitlines():
        if _BLOCK.match(ln):
            signed = False
        elif _SIGN_OFF.match(ln) or (
            # a name alone signs off only after the request said something ("Christa" opening it does not)
            any(x.strip() for x in out) and _NAME_LINE.match(ln) and not any(w.lower() in _ENTITY for w in ln.split())
        ):
            signed = True
        if signed or ln.lstrip().startswith(">") or _address(ln) or _PHONE.search(ln):
            continue
        out.append(ln)
    return "\n".join(out)


def _distinct(names: list[Candidate]) -> list[str]:
    """Each name as printed; two names that are one caption span stop."""
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if a.value == b.value and a.start < b.end and b.start < a.end:
                raise PartyUnknown(f'the request names "{a.text}" and "{b.text}", which are one party on the caption')
    return [c.text for c in names]


# ---- a caption that splits cleanly into whole parties --------------------------------------


def split(value: str, record: tuple[str, ...] = ()) -> list[str]:
    """``entities``; for a value it cannot split, the matter record's
    other-side parties, when the record decides it: each record party found
    is a candidate the value prints (the same words, an aka / dba either way),
    and every other piece of the value is a fictitious entry, a description or
    a suffix. A piece no record party covers, a jurisdiction included ("City of
    X" may be a party of its own: 2026-11-05), leaves it ``Undecided``: a
    party the record lacks is never dropped, and whether "<District>, City of
    X" is one party or two is the record's to say (2026-11-24: "the caption
    cannot be split", a request to every defendant stopped)."""
    try:
        return entities(value)
    except Undecided:
        if not record:
            raise
        cands = candidates([value])
        found = []
        for name in record:
            hit = [c for c in cands if _one_party(c.text, name)]
            if not hit:
                continue
            found.append(max(hit, key=lambda c: c.end - c.start))
        if not found or any(x.start < y.end and y.start < x.end for i, x in enumerate(found) for y in found[i + 1 :]):
            raise
        for a, b in _pieces(value):
            piece = value[a:b]
            inside = any(c.start <= a and b <= c.end for c in found)
            if not (inside or _noise(piece)):
                raise
        return [c.text for c in sorted(found, key=lambda c: c.start)]


#: One party under two names, in so many words ("Smith aka Smyth", "Smith dba Smith Plumbing").
_ALIAS = re.compile(
    r"(?i)\s+(?:a\.?k\.?a\.?|f\.?k\.?a\.?|d\.?b\.?a\.?|also\s+known\s+as|formerly\s+known\s+as|doing\s+business\s+as)\s+"
)


def _aliases(name: str) -> frozenset[str]:
    """A caption party's names, normalized: itself, or each side of an aka / dba."""
    return frozenset(" ".join(_words(part)) for part in _ALIAS.split(name) if _words(part))


def _one_party(a: str, b: str) -> bool:
    """Two caption entries that are one party: the same name exactly (after
    normalizing case, punctuation and suffix words), or names an aka / dba
    joins. Never one name inside another (2026-11-19: "<A> <B> <X> <Surname>"
    and "<X> <Surname>" are two defendants, and were read as one)."""
    return bool(_aliases(a) & _aliases(b))


def _whole(values: list[str], record: tuple[str, ...] = ()) -> list[str]:
    """Every party the values name when each splits cleanly (``split``); ``PartyUnknown`` quoting one that does not."""
    out: list[str] = []
    for v in values:
        try:
            out += [e for e in split(v, record) if not any(_one_party(e, o) for o in out)]
        except Undecided as exc:
            raise PartyUnknown(f"the request serves every defendant, but the caption cannot be split: {exc}") from None
    return out


def _caption_count(values: list[str], record: tuple[str, ...] = ()) -> int:
    """How many distinct parties the caption's other side names (DOES excluded,
    an aka / dba pair once): the count an every-defendant plan must reach."""
    seen: list[frozenset[str]] = []
    for v in values:
        for e in split(v, record):
            names = _aliases(e)
            if names and not any(names & s for s in seen):
                seen.append(names)
    return len(seen)


def _scope(request: str, cands: list[Candidate]) -> list[Candidate] | None:
    """The names a "to X only" line limits the request to; None when it has none."""
    got: list[Candidate] = []
    lines = [m.group("a") or m.group("b") or "" for m in _ONLY.finditer(request or "")]
    for chunk in lines:
        found = named_in(f"to {chunk}", cands)  # "to the School District only": a short reference, too
        if not found and re.search(r"\b[A-Z][A-Za-z]", chunk) and not _EVERY.search(f"to {chunk}"):
            raise PartyUnknown(
                f'the request limits its sets to "{chunk.strip()[:80]}", which is no party on the caption'
            )
        got += [c for c in found if c not in got]
    # "<party> only" with no "to": a scope only when it names a caption party.
    for m in _BARE_ONLY.finditer(request or ""):
        got += [c for c in named_in(m.group("c"), cands) if c not in got]
    return got or None


@dataclass(frozen=True)
class Resolved:
    planned: list[str]  # the parties units are planned for ([]: no parties, today's plan)
    known: list[str]  # every party the request and caption name (what ``bind`` swaps away)


def resolve(request: str, values: list[str], ours_defend: bool = False, record: tuple[str, ...] = ()) -> Resolved:
    """Who the request serves (module docstring, the rules in order).
    ``ours_defend``: our client is a defendant on the caption, so "the
    defense" is our own side and stops for SMD. ``record``: the matter
    record's other-side parties, which decide a caption value code cannot
    split (``split``)."""
    from . import party_phrase

    request = request_body(request)
    cands = candidates(values)
    found = named_in(request, cands)
    near_misses(request, cands, found)
    found += party_phrase.unnamed(request, cands, found)  # never fewer parties than the request names
    named = _distinct(found)
    scoped = _scope(request, cands)
    if scoped is not None:
        return Resolved(_distinct(scoped), named)
    if len(named) >= 2:
        return Resolved(named, named)
    try:
        whole = [e for v in values for e in split(v, record)]
        several = len(whole) >= 2
    except Undecided:
        whole, several = [], True
    defense = not named and bool(_DEFENSE.search(request or ""))
    if defense and ours_defend:
        raise PartyUnknown('the request is "to the defense", but our client is a defendant on this caption')
    if defense or _EVERY.search(request or ""):
        if named and not several:
            return Resolved([], named)
        every = _whole(values, record)
        if len(every) < 2 and re.search(r"(?i)\b(?:both|all|each|every)\b", request or ""):
            raise PartyUnknown(f"the request serves every defendant, but the caption names {len(every)}")
        distinct = _caption_count(values, record)
        if len(every) < distinct:
            # The backstop: an every-defendant plan never drafts to fewer parties
            # than the caption names, and never to none of several.
            raise PartyUnknown(
                f"the request serves every defendant: the caption names {distinct}, the plan found {len(every)}"
            )
        return Resolved(every if len(every) >= 2 else [], every)
    if named:
        return Resolved(named if several else [], named)
    if several:
        listed = "; ".join(values)[:300]
        raise PartyUnknown(f"the request names none of the caption's defendants ({listed}) by name")
    return Resolved([], whole)
