"""The finder's per-paper holds and evidence rules (the ``find`` stage's third half).

WHY (2026-11-30). One paper the finder could not settle (a read that did not
check, a kind outside the list, two papers under one label, a hand draft of one
set) stopped the WHOLE job: every other served set on the matter waited for
SMD. Now such a paper is HELD: it is written to ``served.json`` as a set SMD
drafts (``served.held``, its reason a plain sentence the attorney reads), the
job drafts the rest. The reply lists a held served set to our client as being
prepared by us; a held paper that may not be one (``REVIEW``: our own paper,
another case's, a scan, a kind we do not draft) as reviewed before any response.
Only job-wide conditions still stop: nothing found (``served_none``), too much
to read (``served_many`` and the dollar cap), amended responses
(``served_amended``), and a job whose every set is held (``all_held``: never a
job with nothing to draft; it stops with the first hold's own code).

The evidence rules, each by code before or after the one read:

* a SET line that disagrees with the title ("SET TWO" over "SET NUMBER: One")
  is resolved in a fixed order: requests numbered from above 1 (so not Set
  One), a set of the same kind from the same party already holding the other
  number, the file name; resolved, it is drafted with an attorney note quoting
  both lines; unresolved, held (``contradiction``, ``settle``);
* a bare role word as the responding party ("Plaintiff") is our client only
  when our side has exactly one party and that role (``confirm``);
* a paper whose case number differs from the matter's after normalising
  (punctuation and leading zeros dropped) AND names no party of record is held,
  never dropped (``foreign``);
* a first page shaped like a served set that code cannot read as one (a party
  line outside ``served_slice.PARTY_WORDS``, or a discovery title over a SET
  number) is held, not skipped (``unread_paper``);
* a found set's proof of service naming a set not in the file, or a Set Two
  numbered on from a Set One not in the file, is an attorney note (``unserved_notes``).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable

from . import parties, served_formset as formset, served_papers as papers
from .outcome import DraftingFailed
from .served import FIRM, OPERATOR, OTHER, SET_TYPES, SMD, ServedSet
from .served_docs import Doc, load
from .served_page import norm, on_page, response_type, set_numbers, title_type
from .served_slice import ASKING, PARTY_SHAPED, PARTY_WORDS, RESPONDING

# ---- the reasons, each a sentence the attorney reads -----------------------------------------

_SMD = "so SMD is preparing these responses."
READ = "The Operator could not read this paper's set number, parties and request count, " + _SMD
CHECK = (
    "What the Operator read from this paper (its kind of set, set number, parties or date served) is not printed "
    "on the paper itself, " + _SMD
)
NOT_OURS = "The paper does not show our client as the party who must respond, so SMD checks it before any response."
NAMED_OTHER = "The paper names another party, not our client, as the party who must respond, so SMD checks it first."
GENERIC = (
    'The paper names the responding party only as "{word}", and the record does not show exactly one {role} on '
    "our side, so SMD confirms who must respond."
)
UNNUMBERED = "The requests in this paper are not numbered as one unbroken run that matches their count, " + _SMD
FORM = (
    "The set number or asking party on this form is drawn, not typed, and nothing else in the file settles it, " + _SMD
)
FORM_COUNT = "The boxes checked on this form are drawn, not typed, and the Operator could not read them, " + _SMD
OTHER_KIND = "This paper is a kind of discovery the Operator does not draft responses to, " + _SMD
TWO = "Two different papers in the matter file are both {label} from {party}, so SMD checks which one was served."
UNPROVEN = (
    'Another paper under the same title ("{name}") carries its proof of service and is being answered; this one '
    "carries none, so SMD checks it before any response."
)
UNPAIRED = (
    'A served response of ours ("{name}") is in the matter file and the Operator cannot tell which set it answers, so SMD '
    "checks whether this set is already answered."
)
UNDATED = (
    'A response of ours to this set ("{name}") is in the matter file with no date the Operator can compare, so SMD '
    "checks whether this set is already answered."
)
LOOSE = "The Operator could not tell what this paper is, so SMD is reviewing it."
HAND_DRAFT = (
    "A draft of these responses the Operator did not prepare is already in the matter file ({names}), so SMD "
    "revises that draft rather than starting another."
)
FOREIGN = (
    "This paper carries another case's number ({theirs}; this matter's is {ours}) and names no party of record, "
    "so SMD checks it before any response."
)
SET_TWICE = "The paper names two different set numbers ({lines}) and nothing in the file settles which, " + _SMD
UNKNOWN_HEADER = 'The first page carries a party heading the Operator does not recognise ("{line}"), so SMD reviews it.'
TITLE_ONLY = (
    'The first page reads as a served set ("{line}") but the Operator could not read it as one, so SMD reviews it.'
)
SCAN = "This paper has no readable text (a scan), so SMD reviews it and prepares any responses it needs."

#: Whether a held set is told to the firm: its reply line ("being prepared by us",
#: "We are reviewing ...") and its attorney-notes line. Off (owner's call pending,
#: 2026-12-02): the other sets deliver with the delivery lines only, and a held set
#: is SMD's alone: its row stays in the delivered record marked ``firm: false``
#: (``served.FIRM``), so SMD's owed list still names it (``job_notes.owed_sets``,
#: the ``served_owed`` page and work health's ``smd_owed_open``), and in
#: ``found-report.json``.
TELL_FIRM = False


def firm_row(held: bool) -> dict[str, bool]:
    """The outcome row's mark for a held set the firm is not told of."""
    return {FIRM: False} if held and not TELL_FIRM else {}


def hold_notes(keep: list[ServedSet], docs: dict) -> list[str]:
    """The attorney-notes line of each held set; none while ``TELL_FIRM`` is off."""
    if not TELL_FIRM:
        return []
    return [note_line(docs[s.source].name if s.source in docs else s.label, s.held) for s in keep if s.held]


#: The holds whose paper may not be a set served on our client: the firm reply says we
#: are reviewing it before any response (``served.review_line``), never that we are
#: preparing responses. Every other hold is a served set to our client code could not
#: settle, and the reply says it is being prepared by us.
REVIEW = (
    NOT_OURS,
    NAMED_OTHER,
    UNPAIRED,
    UNDATED,
    LOOSE,
    OTHER_KIND,
    FOREIGN,
    UNKNOWN_HEADER,
    TITLE_ONLY,
    SCAN,
    UNPROVEN,
)
PREPARED = (READ, CHECK, UNNUMBERED, FORM, FORM_COUNT, SET_TWICE, GENERIC, TWO, HAND_DRAFT)


def _fixed(template: str) -> str:
    """A reason's fixed opening: the whole sentence, or the words before its first blank."""
    return template.split("{", 1)[0]


def reviewing(reason: str) -> bool:
    """Whether a hold's reason is one of ``REVIEW`` (matched on each reason's fixed opening)."""
    return any(reason.startswith(_fixed(t)) for t in REVIEW)


def review_row(s: ServedSet) -> dict[str, str]:
    """The outcome row's extra keys for a held paper that may not be a set served
    on our client: the reply says "We are reviewing <paper> before any response:
    <reason>" (``served.reply_lines``), never that we are preparing responses."""
    if not (s.held and reviewing(s.held)):
        return {}
    what = f'"{s.paper}"' if s.paper else s.label.removeprefix("Responses to ")  # a hand row names no file
    return {"review": what, "reason": s.held}


class Stop(DraftingFailed):
    """A finder stop: ``<code>: <why>`` (``served.FIND_STOPS``). ``plain``: the
    attorney's sentence when the stop is about one paper and is held instead."""

    def __init__(self, code: str, why: str, plain: str = "") -> None:
        super().__init__(f"{code}: {why}; stopped before any large spend")
        self.code, self.why, self.plain = code, why, plain


# ---- a held paper as a set SMD drafts --------------------------------------------------------


def paper_set(
    d: Doc, kind: str | None, reason: str, number: int = 0, asking: str = "", answering: str = ""
) -> ServedSet:
    """A held paper as ``served.json`` carries it: what code read off its first
    page (kind, the one set number, the party lines), the rest left out."""
    k = kind if kind in SET_TYPES else OTHER
    nums = sorted(page_sets(d))
    return ServedSet(
        k, number or (nums[0] if len(nums) == 1 else 0), asking or _value(ASKING, d.first),
        answering or _value(RESPONDING, d.first), None, "", SMD,
        other_label=f'the paper "{d.name}"' if k == OTHER else "", source=d.id, held=reason, paper=d.name,
    )  # fmt: skip


def hold(s: ServedSet, reason: str, paper: str = "") -> ServedSet:
    """A set already read, held for SMD (its first reason kept), with its paper's file name."""
    return replace(s, drafted_by=SMD, held=s.held or reason, paper=s.paper or paper)


def _value(rx: re.Pattern[str], text: str) -> str:
    m = rx.search(text)
    return m.group(1).strip(" \t|") if m else ""


def all_held(
    keep: list[ServedSet], why: dict[str, tuple[str, str]], form_by_operator: bool = False
) -> tuple[str, str] | None:
    """(code, why) when every set left to draft is held: the first hold's own
    code (``why``: source -> (code, detail)); None while the Operator drafts one.
    With the firm's form switch on, a form held only for its count is the box
    read's to settle next (``forms/read_stage.read_found``), so it is not yet
    held; a job whose only set that read cannot settle stops there."""
    held = [s for s in keep if s.held]
    if not held or any(s.drafted_by == OPERATOR and not s.prior_draft for s in keep):
        return None
    if form_by_operator and any(s.held == FORM_COUNT for s in held):
        return None
    code = why.get(held[0].source, ("served_ambiguous", ""))[0]
    detail = "; ".join(f"{s.label}: {s.held}" + (f" ({why[s.source][1]})" if why.get(s.source, ("", ""))[1] else "")
                       for s in held)  # fmt: skip
    if all(s.held == NAMED_OTHER for s in held):  # every paper's RESPONDING line names only others
        return "served_none", f"no served set found for our client: every set names another responding party ({detail})"
    return code, detail


# ---- set numbers: the SET lines and the title's ---------------------------------------------

_TITLE_SET = re.compile(r"(?i),?\s\bSET\s+(?:NO\.?\s*|NUMBER\s*)?:?\s*([A-Za-z]+|\d+)\b")


def set_lines(text: str) -> list[tuple[str, int]]:
    """Every line that names the paper's set number, with the number: a SET
    line (its value on it or the next line) and a title line ("..., SET TWO")."""
    lines = text.splitlines()
    out: list[tuple[str, int]] = []
    for i, ln in enumerate(lines):
        up = ln.upper()
        if re.match(r"^[ \t]*SET\b", up):
            nxt = next((x for x in lines[i + 1 :] if x.strip()), "")
            got = set_numbers(ln + "\n" + nxt)
            shown = ln.strip() if re.search(r"\w\s*$", ln.split(":", 1)[-1]) else f"{ln.strip()} {nxt.strip()}"
            out += [(shown, got[0])] if got else []
        elif title_type(up):
            m = _TITLE_SET.search(ln)
            n = papers.set_number(m.group(1)) if m else None
            out += [(ln.strip(), n)] if n else []
    return out


def page_sets(d: Doc) -> set[int]:
    """Every set number the paper prints: its SET lines and its title's."""
    return set(set_numbers(d.text)) | {n for _l, n in set_lines(d.first)}


def contradiction(d: Doc) -> tuple[list[int], list[str]] | None:
    """(the numbers, the lines naming them) when the first page names two set numbers."""
    got = set_lines(d.first)
    nums = sorted({n for _l, n in got})
    return (nums, [ln for ln, _n in got]) if len(nums) > 1 else None


def by_first(nums: list[int], found: list[int]) -> int | None:
    """Rule 1: requests numbered from above 1 are not Set One."""
    above = [n for n in nums if n > 1]
    return above[0] if found and found[0] > 1 and len(above) == 1 else None


_NAME_SET = re.compile(r"(?i)\bSet[\s_-]+(?:No\.?\s*)?([A-Za-z]+|\d+)\b")


def settle(nums: list[int], taken: Iterable[int], name: str) -> tuple[int, str] | None:
    """Rules 2 and 3: a sibling (same kind, same asking party) holding all but
    one of the numbers, else the file name; None: held."""
    left = [n for n in nums if n not in set(taken)]
    if len(left) == 1 and len(left) < len(nums):
        return left[0], "a set of the same kind from the same party in the file already holds the other number"
    m = _NAME_SET.search(re.sub(r"_", " ", name or ""))
    n = papers.set_number(m.group(1)) if m else None
    return (n, "the file name") if n in nums else None


def twice_note(name: str, lines: list[str], label: str, how: str) -> str:
    quoted = " and ".join(f'"{ln}"' for ln in lines)
    return f'"{name}": the paper names two set numbers ({quoted}); it is answered as {label}, by {how}.'


# ---- a bare role word as the responding party ------------------------------------------------

_BARE_ROLE = re.compile(r"(?i)^\W*(?:the\s+)?(plaintiff|defendant)s?\W*$")


def bare_role(value: str) -> str:
    m = _BARE_ROLE.match(value or "")
    return m.group(1).lower() if m else ""


def confirm(value: str, clients: list[str], our_role: str) -> str:
    """Our client, when ``value`` is a bare role word, our side has exactly one
    party, and the record's party lines give our side that role; "" otherwise."""
    role, one = bare_role(value), formset.answering(clients)
    return one if role and one and our_role == role else ""


def generic_reason(value: str) -> str:
    role = bare_role(value)
    return GENERIC.format(word=value.strip(), role=role) if role else ""


# ---- a paper from another case ---------------------------------------------------------------

_CASE_NO = re.compile(r"(?i:\bcase\s+(?:no|number)\b\.?\s*:?\s*)([A-Z0-9][A-Z0-9./-]*(?:[ ][0-9][0-9./-]*)?)")


def case_key(number: str) -> str:
    """A case number with its punctuation and each digit run's leading zeros dropped."""
    return "-".join(str(int(t)) if t.isdigit() else t.upper() for t in re.findall(r"[A-Za-z]+|\d+", number or ""))


def case_numbers(text: str) -> dict[str, str]:
    """The case numbers a page prints: normalised -> as printed."""
    return {case_key(m.group(1)): m.group(1) for m in _CASE_NO.finditer(text or "") if re.search(r"\d", m.group(1))}


def matter_cases(data: Path, docs: list[Doc]) -> dict[str, str]:
    """The matter's case number (normalised -> as printed): the caption record's,
    and the one the file's papers print most (strictly most; a tie names none)."""
    cap = load(Path(data) / "caption.json", {})
    field = ((cap.get("fields") or {}).get("case_number") or {}) if isinstance(cap, dict) else {}
    rec = field.get("value") if isinstance(field, dict) else None
    out = {case_key(str(rec)): str(rec)} if rec else {}
    printed = {k: v for d in docs for k, v in case_numbers(d.first).items()}
    seen = Counter(k for d in docs for k in case_numbers(d.first))
    top = seen.most_common(2)
    if top and (len(top) == 1 or top[0][1] > top[1][1]):
        out.setdefault(top[0][0], printed[top[0][0]])
    return out


def foreign(d: Doc, matter: dict[str, str], names: list[str]) -> str:
    """The hold reason when the paper is from another case; "" otherwise. Never
    on the number alone: a paper naming any party of record is this matter's."""
    nums = case_numbers(d.first)
    if not nums or not matter or set(nums) & set(matter) or any(on_page(n, d.text) for n in names if n.strip()):
        return ""
    return FOREIGN.format(theirs=", ".join(nums.values()), ours=", ".join(matter.values()))


#: Words of a party's name that say nothing about which party it is.
_NAME_FILLER = {
    "INC",
    "LLC",
    "LLP",
    "LTD",
    "CORP",
    "CORPORATION",
    "COMPANY",
    "THE",
    "AND",
    "DOES",
    "DBA",
    "AKA",
    "TRUST",
}


def _digits(key: str) -> tuple[str, ...]:
    return tuple(t for t in key.split("-") if t.isdigit())


def unrelated(nums: Iterable[str], matter: Iterable[str]) -> bool:
    """Every case number on the paper differs from every one of the matter's in its
    digit runs, neither a leading part of the other ("30-2025-0141" and
    "30-2025-0141-CU-PA" are one case, printed short)."""
    ours = [_digits(k) for k in matter]
    for k in nums:
        theirs = _digits(k)
        if any(theirs[: len(o)] == o[: len(theirs)] for o in ours):
            return False
    return bool(ours)


def name_words(names: list[str]) -> set[str]:
    """The words of the parties' names that could name one of them (three letters or more)."""
    return {w for n in names for w in re.findall(r"[A-Z]{3,}", n.upper())} - _NAME_FILLER


def _certain(d: Doc, matter: dict[str, str], names: list[str], words: set[str]) -> bool:
    if not foreign(d, matter, names) or not unrelated(case_numbers(d.first), matter):
        return False
    return not words & set(re.findall(r"[A-Z]+", d.pages.get(1, "").upper()))  # page 1: the caption and party lines


def set_aside_foreign(f: Any, got: Any, data: Path, names: list[str]) -> None:
    """Another case's paper is set aside only on positive evidence (2026-12-02,
    3 requests): its case numbers are unrelated to the matter's (:func:`unrelated`)
    AND no word of any party's name is on its first page (the caption and the
    propounding and responding lines). Then it is not a candidate,
    not a hold and never in the firm's reply, only a row in the finder's report.
    A served paper :func:`foreign` names on less (a number printed with another
    suffix, an abbreviated name) stays a visible hold (``FOREIGN``), never dropped."""
    matter = matter_cases(data, list(f.docs.values()))
    words = name_words(names)
    gone = {d.id for d in f.docs.values() if _certain(d, matter, names, words)}
    for d in (d for d in f.docs.values() if d.id in gone):
        theirs, ours = ", ".join(case_numbers(d.first).values()), ", ".join(matter.values())
        f.note(d, "other_case", False, f"another case's paper ({theirs}; the matter's is {ours}; it names no party "
               "of record): not a candidate, not read")  # fmt: skip
        f.settled.add(d.id)
    got.served = [x for x in got.served if x[0].id not in gone]
    got.responses = [x for x in got.responses if x[0].id not in gone]
    got.unpaired = [x for x in got.unpaired if x[0].id not in gone]
    got.unread = [x for x in got.unread if x[0].id not in gone]
    got.others = [d for d in got.others if d.id not in gone]
    for d, kind in list(got.served):  # less certain: held, visible; the other sets still draft
        why = foreign(d, matter, names)
        if why:
            got.served.remove((d, kind))
            f.add_held(d, kind, why, "served_ambiguous", "its case number is not this matter's")


# ---- a first page shaped like a served set that code cannot read ------------------------------

_KNOWN = {w for ws in PARTY_WORDS.values() for w in ws}
_NOT_A_SET = re.compile(
    r"\b(?:MOTION|NOTICE|DECLARATION|MEMORANDUM|ORDER|STIPULATION|SEPARATE\s+STATEMENT|SUBPOENA|DEPOSITION)\b"
)
_ANSWER = re.compile(r"\b(?:RESPONSES?|ANSWERS?|OBJECTIONS?)\b|^\s*RE\s*:")


def _caps(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def unread_paper(d: Doc) -> tuple[str | None, str] | None:
    """(its kind or None, the hold reason) for a paper code classified as none
    whose first page reads as a served set; None for any other paper."""
    head = d.first
    if papers.ours_written(d.name, d.folder) or response_type(head):
        return None
    titles = [ln.strip() for ln in head.splitlines() if len(ln.strip()) <= 160 and _caps(ln)]
    if any(_NOT_A_SET.search(t) for t in titles):
        return None
    kind = title_type(head.upper())
    for m in PARTY_SHAPED.finditer(head):
        if m.group(1).split()[0] not in _KNOWN and (set_numbers(head) or kind):
            return kind, UNKNOWN_HEADER.format(line=head[m.start() : head.find("\n", m.end())].strip()[:120])
    for t in titles:
        if title_type(t) and _TITLE_SET.search(t) and not _ANSWER.search(t):
            return title_type(t), TITLE_ONLY.format(line=t[:120])
    return None


# ---- notes: what the found papers show is missing --------------------------------------------

_PROOF = re.compile(r"(?i)\bPROOF\s+OF\s+(?:ELECTRONIC\s+)?SERVICE\b")


def unserved_notes(keep: list[ServedSet], also: list[ServedSet], docs: dict[str, Doc]) -> list[str]:
    """Attorney notes: a set a found set's proof of service lists that is not in
    the file, and a Set Two or later numbered on from an earlier set not in it."""
    have = {(s.set_type, s.set_number) for s in [*keep, *also]}
    out: list[str] = []
    for s in keep:
        d = docs.get(s.source)
        proof = _PROOF.search(d.text) if d else None
        tail, name = (d.text[proof.end() :], d.name) if d is not None and proof is not None else ("", "")
        for ln in tail.splitlines():
            kind, m = title_type(ln.upper()), _TITLE_SET.search(ln)
            n = papers.set_number(m.group(1)) if m else None
            if kind and n and (kind, n) not in have and not response_type(ln.upper()):
                out.append(f'The proof of service on "{name}" lists {SET_TYPES[kind][0]}, Set {n}: served with '
                           "these, not in the matter file, so not answered here.")  # fmt: skip
                have.add((kind, n))
        if s.set_number > 1 and s.first_number > 1 and (s.set_type, 1) not in have:
            out.append(f"{s.label.removeprefix('Responses to ')} continues an earlier set's numbering (its requests "
                       f"start at No. {s.first_number}), and Set One is not in the matter file.")  # fmt: skip
    return list(dict.fromkeys(out))


def note_line(name: str, reason: str) -> str:
    return f'"{name}": held for SMD. {reason}'


# ---- after every read: two set numbers on one paper, two papers under one label ----------------


def two_numbers(f: Any, kept: list) -> list:
    """A paper whose title and SET line name two set numbers: settled by its
    numbering (``read_set``), else a sibling holding the other, else its file
    name, with an attorney note quoting both lines; otherwise held."""
    out = []
    for i, s, when, d, extra in kept:
        two = extra.get("two_set_numbers")
        if two and not s.held:
            how = two["settled_by"]
            if not how:
                taken = [x[1].set_number for x in kept if x[1] is not s and not x[4].get("two_set_numbers")
                         and x[1].set_type == s.set_type and parties.same(x[1].propounding_party, s.propounding_party)]  # fmt: skip
                got = settle(two["numbers"], taken, d.name)
                if got is None:
                    lines = " and ".join(f'"{ln}"' for ln in two["lines"])
                    s = f.held(s, SET_TWICE.format(lines=lines), "served_ambiguous", "two set numbers")
                else:
                    s, how = replace(s, set_number=got[0]), got[1]
            if how:
                f.notes.append(twice_note(d.name, two["lines"], s.label, how))
        out.append((i, s, when, d, extra))
    return out


def one_label(f: Any, kept: list) -> list:
    """Two different papers under one label (type, number, asking party, and
    the same responding party: co-plaintiffs each served a set are two sets):
    settled where the papers themselves decide it (:func:`settle_label`), else
    both held."""
    keys = _label_keys([s for _i, s, *_r in kept])
    gone: set[str] = set()
    verdict: dict[str, str] = {}
    for k in {k for k in keys if k is not None and keys.count(k) > 1}:
        g, v = settle_label(f, [x for x, kk in zip(kept, keys) if kk == k])
        gone, verdict = gone | g, {**verdict, **v}
    out = []
    for (i, s, when, d, extra), k in zip(kept, keys):
        twins = [x[3] for x, kk in zip(kept, keys) if k is not None and kk == k and x[3].id not in gone]
        if d.id in gone:
            continue
        if verdict.get(d.id) == _UNPROVEN:
            served_twin = next(t.name for t in twins if verdict.get(t.id) == _SERVED)
            s = f.held(s, UNPROVEN.format(name=served_twin), "served_ambiguous",
                       f"no proof of service; {served_twin!r} under the same label carries one")  # fmt: skip
        elif len(twins) > 1 and d.id not in verdict:
            names = " and ".join(repr(t.name) for t in twins)
            s = f.held(s, TWO.format(label=s.label.removeprefix("Responses to "), party=s.propounding_party),
                       "served_ambiguous", f"{names} are both {s.label} from {s.propounding_party}")  # fmt: skip
        out.append((i, s, when, d, extra))
    return out


def _label_keys(sets: list) -> list[tuple[str, int, str, int] | None]:
    """Each unheld set's label key: (type, number, asking party, its responding
    party's group, ``parties.same`` against the first of each group)."""
    firsts: list[str] = []
    out: list[tuple[str, int, str, int] | None] = []
    for s in sets:
        if s.held:
            out.append(None)
            continue
        g = next((n for n, r in enumerate(firsts) if parties.same(r, s.responding_party)), None)
        if g is None:
            firsts.append(s.responding_party)
            g = len(firsts) - 1
        out.append((s.set_type, s.set_number, norm(s.propounding_party), g))
    return out


_SERVED, _UNPROVEN = "served", "unproven"


def settle_label(f: Any, group: list) -> tuple[set[str], dict[str, str]]:
    """Papers under one label that the papers themselves settle: (the ids of
    copies dropped, each paper's verdict). The same requests word for word are
    one set, an unfolded copy (``served_fold``): the discovery folder's is kept.
    A group has one responding party (``one_label``), so co-plaintiffs each
    served the same requests are never copies of each other.
    Else exactly one paper carries a proof of service and was served no earlier
    than any other: it is the set, and each other is held for SMD (``UNPROVEN``).
    Anything else settles nothing, and every paper is held (``TWO``)."""
    from .served import numbered
    from .served_fold import _home_rank

    # A form carries no request text: its boxes are the $0 pixel read's (``served_papers.form_signature``).
    form = group[0][1].set_type == "form_interrogatories"
    reqs = [papers.form_signature(x[3].path) if form else numbered(x[1].request_text) for x in group]
    if reqs[0] and all(r == reqs[0] for r in reqs):
        keep = min(group, key=lambda x: _home_rank(x[3]))[3]
        for d in (x[3] for x in group if x[3] is not keep):
            keep.copies.append(f"{d.folder}/{d.name}")
            f.settled.add(d.id)
            for r in (r for r in f.rows if r.get("id") == d.id and r.get("kind") == "served"):
                same = "the same checked boxes" if form else "the same requests word for word"
                r.update(kept=False, verdict="copy", why=f"a copy of {keep.name!r}: {same}")
        return {x[3].id for x in group if x[3] is not keep}, {}
    proved = [x for x in group if papers.has_proof(x[3].text)]
    whens = [x[2] for x in group]
    if len(proved) != 1 or not all(isinstance(w, str) and w for w in whens) or proved[0][2] < max(whens):
        return set(), {}
    return set(), {x[3].id: _SERVED if x is proved[0] else _UNPROVEN for x in group}
