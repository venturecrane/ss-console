"""Falsify a merge: prove the merged entries carry everything the clusters did.

The merge (model or code) is union-only by contract: every citation survives,
every paragraph survives unless it is a same-file duplicate, every cluster
becomes exactly one entry. The only check was once a WARNING that counted
date lines, and a merge that lost 34 clusters printed a line nobody read and
the document shipped without them. This is the hard version, arithmetic over
the two texts, so no step can satisfy it by claiming success.

Four checks, four exit codes, all reported before exiting:
  3  a citation present in the clusters is absent from the merged output
  4  distinct (normalized text, citation) paragraphs out < in minus the
     collapses the contract allows: a same-citation `yields_to` pair, or a
     paragraph every sentence of which is gone from its entry and `carried`
     by a surviving sentence that bears its citation
  5  merged entries != clusters in
  6  a fact (a list item with its label, else a sentence) no surviving
     sentence that bears its citation carries whole, a list a citation no
     longer holds in order, or a citation that now covers a sentence it never
     stated (`restated_lost`, `merge_lost`)

Checks 4 and 6 never call `restates`, the rule the code collapse drops by:
they read only the two texts, with the falsifier's own sentence cut, list
parse and equivalence table (`merge_lost`), so a collapse that loses a fact
cannot pass by crediting itself (2026-12-02: a paragraph count cannot see a
sentence dropped from a paragraph that survives). The merge stage also runs
it once more over every final entry (`merge.final_pass`), undoing every drop
of an entry it refuses before exit 6 is ever reached.

The heading menu comes from the firm config (`format.subsections`), the same
list the map prompt is filled from, so the falsifier and the prompt agree on
what a heading line is.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from ..medchron.update import values as V
from ..medchron.update.entry_lines import line_sentences
from ..text_rules import ENTRY_START as ENTRY_SPLIT
from . import merge_words as W

CLUSTER_HEAD = re.compile(r"^##### CLUSTER (\d{4}-\d{2}-\d{2}) \| (.*?) \((\d+) fragments?\)\s*$")
CLUSTER_SPLIT = re.compile(r"(?m)^(?=##### CLUSTER )")
DATE_LINE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})\s*(\(.*\))?\s*$")
# Every citation shape assemble can leave behind: exhibit with pages, exhibit
# without pages, and an unresolved (FILE: ...) no exhibit number claimed.
CITE = re.compile(r"\((?:Exhibit \d+(?: - p\. [0-9,\s\-]+)?|FILE:[^()]*)\)")
CONTINUE = re.compile(r"(?m)^\[entry may continue in next chunk\]\s*$")
CITE_END = re.compile(CITE.pattern + r"\.?\s*$")


@dataclass(frozen=True)
class Headings:
    canon: tuple[str, ...]

    @classmethod
    def from_config(cls, cfg: Any) -> "Headings":
        return cls(tuple(str(h) for h in (cfg.get("format", "subsections") or [])))

    def index(self, h: str) -> int:
        return self.canon.index(h)

    def canon_heading(self, line: str) -> str | None:
        s = re.sub(r"\s+", " ", line.strip().rstrip(":")).lower().replace(" and ", " & ")
        for h in self.canon:
            if re.sub(r"\s+", " ", h.lower()) == s:
                return h
        return None

    def is_structural(self, line: str) -> bool:
        if DATE_LINE.match(line) or self.canon_heading(line):
            return True
        return "|" in line and not CITE.search(line) and self.canon_heading(line.rpartition("|")[2]) is not None


def norm_cite(c: str) -> str:
    return re.sub(r"\s+", " ", c.strip())


def norm_text(t: str) -> str:
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip().lower().rstrip(" .")


def split_cited(joined: str) -> tuple[str, str]:
    cites = [norm_cite(c) for c in CITE.findall(joined)]
    prose = CITE.sub("", joined)
    prose = re.sub(r"\s+([.,;:])", r"\1", prose)
    prose = re.sub(r"\s+", " ", prose).strip()
    return prose, " ".join(cites)


def paragraphs(block: str, hd: Headings) -> list[tuple[str, str]]:
    """(prose, citation) pairs: a paragraph is a run of non-blank lines ending
    with a citation; uncited prose that never meets one comes back with
    citation "" so a caller can count it as a parse failure."""
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    for raw in block.splitlines():
        line = raw.strip()
        if not line:
            if buf:
                out.append((" ".join(buf), ""))
                buf = []
            continue
        if not buf and hd.is_structural(line):
            continue
        buf.append(line)
        if CITE_END.search(line):
            out.append(split_cited(" ".join(buf)))
            buf = []
    if buf:
        out.append((" ".join(buf), ""))
    return out


def parse_clusters(text: str) -> list[dict[str, Any]]:
    clusters = []
    for block in CLUSTER_SPLIT.split(text.strip()):
        if not block.strip():
            continue
        head, _, body = block.partition("\n")
        m = CLUSTER_HEAD.match(head.strip())
        if not m:
            clusters.append(
                {"date": None, "key": None, "n": 0, "head": head.strip(), "body": body, "fragments": [body.strip()]}
            )
            continue
        body = CONTINUE.sub("", body)
        frags = [f.strip() for f in body.split("---FRAGMENT-BREAK---")]
        clusters.append(
            {
                "date": m.group(1),
                "key": m.group(2),
                "n": int(m.group(3)),
                "head": head.strip(),
                "body": body,
                "fragments": [f for f in frags if f],
            }
        )
    return clusters


def parse_entries(text: str) -> list[dict[str, str]]:
    entries = []
    for e in ENTRY_SPLIT.split(text.strip()):
        e = e.strip()
        if not e or not DATE_LINE.match(e.splitlines()[0]):
            continue
        lines = e.splitlines()
        entries.append(
            {"date_line": lines[0].strip(), "provider_line": lines[1].strip() if len(lines) > 1 else "", "body": e}
        )
    return entries


def distinct_paragraphs(block: str, hd: Headings) -> set[tuple[str, str]]:
    return {(norm_text(p), c) for p, c in paragraphs(block, hd) if c}


# ---- THE ONE RULE for what code may collapse -------------------------------------
# Held here, in the falsifier, because the falsifier is the reader that must agree
# with it. `merge.merge_cluster` imports `yields_to` for its code merge, and
# `containment_collapses` below credits exactly what `yields_to` drops, so the
# floor the falsifier enforces and the collapse code performs cannot drift.
#
# 2026-09-15: they had drifted. The router sent a cluster to the model BECAUSE
# it held a same-citation reworded pair, the prompt licensed the model to
# collapse it, and this function credited only substring containment -- so a
# compliant model was refused for "losing" a paragraph, every retry could only
# repeat that, and a client's chronology failed at $62. Twenty-nine of fifty-five
# routed clusters on that matter were routed for that reason alone. The five
# inspected were the same boilerplate sentence with its commas moved.
NUMBER = re.compile(r"\d+(?:[./:\-]\d+)*")
WORD = re.compile(r"[a-z0-9]+")
#: The only words two sentences may differ by and still be ONE sentence with
#: its punctuation and connectives moved. Closed and deliberately small: a word
#: not listed here is a content word, and a content-word difference keeps both
#: sentences. Negations, laterality and qualifiers are content words on purpose
#: ("no", "not", "left", "right", "active", "passive" are never in this set).
FUNCTION_WORDS = frozenset(
    "a an the of and with in on at to for or by as is was were are be from that this these those it its".split()
)


def tokens(prose: str) -> set[str]:
    return set(WORD.findall(prose.lower()))


def jaccard(a: set, b: set) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def same_fact(a: str, b: str) -> bool:
    """Two same-citation sentences that are ONE sentence reworded: identical
    number set and identical CONTENT-WORD set; only function words may differ.

    This is the rule code can state truthfully. The first draft guarded on
    numbers alone (plus token Jaccard >= 0.8) and was measured against the 47
    same-citation pairs on a real matter before it shipped: only 3 had identical
    content words. The other 44 differed by "active" vs "passive" range of
    motion, "positive", "bilateral", "spinal" vs "spines" -- clinically distinct
    findings that a number-only guard would have deleted from a legal record,
    silently, 44 times. Laterality and negation are the same class: "left" vs
    "right", "no" vs a bare finding. A word not in FUNCTION_WORDS keeps both
    sentences; that is the safe direction, and it is what "fidelity over
    reconciliation" means. Exact repeats are not this function's business: the
    caller's set already absorbed them.
    """
    if a == b:
        return False
    if set(NUMBER.findall(a)) != set(NUMBER.findall(b)):
        return False
    return (tokens(a) ^ tokens(b)) <= FUNCTION_WORDS


def yields_to(t: str, o: str) -> bool:
    """`t` is dropped in favour of `o` (both normalised, same citation).

    Either `t` is a run of `o`'s WHOLE words, or the two are `same_fact` and
    `t` is the shorter (ties broken by text, so a chain of three collapses to
    exactly one and both callers agree which one). Either way only with the
    same negation (counted per class), hedge and time words and numbers.

    2026-12-02 (bug review, item 1): this was a raw substring test, so "No
    fracture." yielded to "No fractures seen." (mid-word) and "Fracture."
    to "No fracture."; the sentence falsifier then refused a job main passed.
    """
    if t == o:
        return False
    if W.negation_counts(t) != W.negation_counts(o) or W.markers(t) != W.markers(o):
        return False
    if V.fact_numbers(t) != V.fact_numbers(o):
        return False
    if _run_in(WORD.findall(t), WORD.findall(o)):
        return True
    return same_fact(t, o) and (len(t), t) < (len(o), o)


def yield_credited(pairs: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """The paragraphs a same-citation `yields_to` pair lets go (the model
    path's credit; the code merge drops by `restates`, credited below by
    `carried`)."""
    by_cite: dict[str, list[str]] = {}
    for text, cite in pairs:
        by_cite.setdefault(cite, []).append(text)
    return {(t, c) for c, texts in by_cite.items() for t in texts if any(yields_to(t, o) for o in texts)}


def containment_collapses(pairs: set[tuple[str, str]]) -> int:
    """How many paragraphs a same-citation `yields_to` pair is CREDITED for
    dropping.

    Pools by citation only, while `merge_cluster` collapses per heading. That
    asymmetry is deliberate and safe-direction: the floor here can only be at
    or below what a merge actually emits, never above it, so a cross-heading
    pair kept can never be reported as lost. It is named so nobody "fixes" it
    into a fourth private definition.
    """
    return len(yield_credited(pairs))


# ---- sentences: the one parse the collapse and its falsifier share ---------------
# A parse, not a decision: both sides cut a paragraph the same way, and only the
# collapse decides (`restates`) while the falsifier measures (`missing`).
FILE_CITE = re.compile(r"\(FILE:")
#: A piece ending in a title or Latin abbreviation, or a single initial, is not
#: a sentence end: "Seen by Dr. Smith." is one sentence, never "Seen by Dr."
#: and "Smith." (a piece the collapse could otherwise drop alone).
_ABBREV = re.compile(
    r"(?:\b(?:dr|mr|mrs|ms|st|jr|sr|vs|etc|approx|pt|dx|ddx|fx|hx|rx|sx|tx|e\.g|i\.e)|(?<![a-z])[a-z])\.$", re.I
)


def raw_paragraphs(block: str, hd: Headings) -> list[str]:
    """Every cited paragraph of a block, as written (citations inline), its
    lines joined by one space: the paragraphs `paragraphs` splits."""
    out: list[str] = []
    buf: list[str] = []
    for raw in block.splitlines():
        line = raw.strip()
        if not line:
            buf = []
            continue
        if not buf and hd.is_structural(line):
            continue
        buf.append(line)
        if CITE_END.search(line):
            out.append(" ".join(buf))
            buf = []
    return out


def _clean(prose: str) -> str:
    prose = re.sub(r"\s+([.,;:])", r"\1", prose)
    return re.sub(r"\s+", " ", prose).strip()


@dataclass(frozen=True)
class Span:
    """One sentence of a paragraph: its place in the paragraph text
    (`start`..`end`, its own citations included), its prose without
    citations, its own citations and its effective citations."""

    start: int
    end: int
    prose: str
    own: tuple[str, ...]
    cites: tuple[str, ...]


def unit_spans(raw: str) -> list[Span]:
    """`units`, with where each sentence sits in `raw`. Line breaks in `raw`
    read as spaces, so a paragraph's lines parse as the joined paragraph."""
    flat = raw.replace("\n", " ")
    if FILE_CITE.search(flat):
        prose, cite = split_cited(flat)
        cs = tuple(norm_cite(c) for c in CITE.findall(flat))
        return [Span(0, len(raw), prose, cs, cs)]
    pieces: list[list[Any]] = []  # [start, end, prose, own]
    cur = 0
    for sent in line_sentences(flat):
        i = flat.find(sent, cur)
        if i < 0:
            return []
        cur = i + len(sent)
        own = [norm_cite(c) for c in CITE.findall(sent)]
        prose = _clean(CITE.sub("", sent))
        if pieces and not pieces[-1][3] and (_ABBREV.search(pieces[-1][2]) or prose[:1].islower()):
            pieces[-1][1:] = [cur, pieces[-1][2] + " " + prose, own]
            continue
        pieces.append([i, cur, prose, own])
    out: list[Span] = []
    pending: list[list[Any]] = []
    for pc in pieces:
        pending.append(pc)
        if pc[3]:
            out += [Span(q[0], q[1], q[2], tuple(q[3]), tuple(pc[3])) for q in pending]
            pending = []
    return out + [Span(q[0], q[1], q[2], (), ()) for q in pending]


def units(raw: str) -> list[tuple[str, list[str]]]:
    """(sentence prose without citations, its effective citations) per
    sentence of one paragraph. A sentence with no citation of its own is
    covered by the next citation in its paragraph, which is how a reader
    attributes it. A paragraph with a file-name citation is one unit: its
    ", p." would read as sentence ends."""
    return [(u.prose, list(u.cites)) for u in unit_spans(raw)]


# ---- THE RULE for what the code collapse may drop across citations ---------------
# 2026-12-02 (chron-visit-once): a window is at most 12 pages of one file, so a
# visit printed in two exhibits, or read in two windows, was written once per
# window and the merge kept every copy: 47% of a delivered chronology's words
# restated its own visit. `restates` drops a sentence another sentence of the
# same entry and heading already states. Every guard keeps the sentence: the
# safe direction on a legal record.
NEGATION = frozenset("no not nor non none never neither without deny denies denied denying cannot unable".split())
LATERALITY = frozenset("left right bilateral bilaterally unilateral ipsilateral contralateral lt rt".split())
#: Words that change what a finding says about the patient (its polarity, its
#: certainty, or whose and when it is): two sentences must carry the same ones.
QUALIFIERS = frozenset(
    (
        "positive negative normal abnormal present absent increased decreased elevated reduced improved "
        "improving worsened worsening worse better unremarkable intact impaired stable unstable resolved "
        "unchanged history hx prior previous previously past family possible probable suspected likely rule ruled "
        "unlikely excluded exclude considered consider concern questionable doubtful versus vs differential ddx query"
    ).split()
)
#: Words that join or negate findings: "patient or caregiver" is not "patient
#: and caregiver" (2026-12-02, rehearsal 3). The alternatives and negations
#: must be carried equally often: a survivor saying "ice or heat" states
#: neither alone. "and" lists: a sentence may name fewer of a list's items
#: (the answer key's "low back pain" in "neck pain and low back pain"), never
#: an "and" the survivor lacks.
CONNECTIVES = frozenset("or nor either neither not without".split())
CLINICAL_REFUSED = "clinical-refused"
TIER_ONE = ("equal", "same_fact", "contained")
TIER_TWO = "copy"


def negations(norm: str) -> Counter[str]:
    """Negation counted per class (`merge_words.negation_counts`): "denies"
    and "denied" are one class, so equal; "no X" and "no X, no Y" are not."""
    return W.negation_counts(norm)


def sides(toks: list[str]) -> set[tuple[str, str]]:
    """(laterality word, the next content word) pairs, so "left effusion,
    right normal" never equals "right effusion, left normal"."""
    out: set[tuple[str, str]] = set()
    for i, w in enumerate(toks):
        if w in LATERALITY:
            nxt = next((x for x in toks[i + 1 :] if x not in FUNCTION_WORDS and x not in LATERALITY), "")
            out.add((w, nxt))
    return out


def content_words(norm: str) -> set[str]:
    return set(WORD.findall(norm)) - FUNCTION_WORDS


def _run_in(b: list[str], a: list[str]) -> bool:
    n = len(b)
    return 0 < n < len(a) and any(a[i : i + n] == b for i in range(len(a) - n + 1))


def in_order(b: list[str] | tuple[str, ...], a: list[str] | tuple[str, ...]) -> bool:
    """Every word of `b` but its function words, in `b`'s order, within `a`:
    "denies neck pain, reports headache" is not in "reports neck pain,
    denies headache", though every word is."""
    it = iter(a)
    return all(w in it for w in b if w not in FUNCTION_WORDS)


def _guards(nb: str, na: str, tb: list[str], ta: list[str]) -> bool:
    """Every guard a drop needs, in every tier: the same negation (counted per
    class), laterality pairs, qualifier, hedge and time words, numbers and
    times (`values.fact_numbers`) and connectives; no "and" the survivor lacks."""
    if W.negation_counts(nb) != W.negation_counts(na) or sides(tb) != sides(ta):
        return False
    if set(tb) & QUALIFIERS != set(ta) & QUALIFIERS or W.markers(nb) != W.markers(na):
        return False
    if V.fact_numbers(nb) != V.fact_numbers(na):
        return False
    if Counter(w for w in tb if w in CONNECTIVES) != Counter(w for w in ta if w in CONNECTIVES):
        return False
    return tb.count("and") <= ta.count("and")


def _tier(nb: str, na: str, raw_b: str, same_source: bool, across: bool, block: bool) -> str | None:
    tb, ta = W.WORD.findall(nb), W.WORD.findall(na)
    cb = set(tb) - FUNCTION_WORDS
    if not cb or not _guards(nb, na, tb, ta):
        return None
    # A dose, vital or lab, and an action, drop across pages only between
    # whole-page copies: a matched block never stands in for them (2026-12-02,
    # second review: one flowsheet block at 08:00 and at 14:00 is two readings).
    lifted = same_source
    clinical = bool(V.clinical_values(raw_b))
    if W.negation_counts(nb):
        # a negated sentence drops only onto the same words and punctuation:
        # "No fever, chills." is not "No fever; reports chills today."
        if nb != na:
            return None
        if across and W.events(tb) and not lifted:
            return None
        if clinical and not lifted:
            return CLINICAL_REFUSED
        return TIER_TWO if clinical else "equal"
    if across and W.events(tb) and not lifted:
        return None  # one action stated on two pages that are no copies: two events
    extras_bare = set(ta) - set(tb) <= FUNCTION_WORDS
    bare = not across or same_source or extras_bare
    shape = (
        "equal"
        if nb == na
        else "same_fact"
        if not across and same_fact(nb, na)
        else "contained"
        if bare and _run_in(tb, ta)
        else None
    )
    if clinical and not lifted:
        return CLINICAL_REFUSED if shape else None
    if shape and not clinical:
        return shape
    if (same_source or block) and cb <= set(ta) and (not across or in_order(tb, ta)) and (same_source or extras_bare):
        return TIER_TWO
    return None


def restates_tier(b: str, a: str, same_source: bool, *, across: bool = False, block: bool = False) -> str | None:
    """Why sentence `b` may be dropped for sentence `a` (a TIER_ONE shape or
    TIER_TWO), CLINICAL_REFUSED when only the clinical-values rule keeps it,
    else None. `same_source`: every page b's paragraph cites has an identical
    page-text partner among a's (the caller decides that from page text).
    `block` (`merge_block.same_block`, the caller's): the two sentences sit in
    one matched block of text printed once in each exhibit.

    Both sentences are compared after the equivalence table
    (`merge_words.canon`). Guards on every drop: `_guards`. Tier 1: equal, or
    `same_fact`, or b a run of a's WHOLE tokens. Tier 2 (same_source or
    block): every content word of b is in a; under `block` alone only onto a
    survivor whose extra words are function words (no citation over-claim). A
    dose, vital or lab drops only between whole-page copies (`same_source`),
    never under `block`: "Morphine 4 mg IV given" on two pages that differ is
    two administrations; so does a sentence stating an action
    (`merge_words.EVENTS`) across pages. A negated sentence drops only onto
    its equal.

    `across` (the collapse's call for two sentences citing different pages):
    no `same_fact` (a bag of words: "denies neck pain, reports headache" is
    not "reports neck pain, denies headache"); off copies, b contained only in
    a survivor whose extra words are function words ("Rib fracture." is not
    "Rib fracture unlikely on CT."); a tier-2 drop keeps b's word order.
    """
    nb, _ = W.canon(norm_text(CITE.sub("", b)))
    na, _ = W.canon(norm_text(CITE.sub("", a)))
    return _tier(nb, na, CITE.sub("", b), same_source, across, block)


def relies_on_table(b: str, a: str, same_source: bool, *, across: bool = False, block: bool = False) -> bool:
    """True when `b` drops onto `a` only because of the equivalence table:
    with the table it drops, compared as written it does not."""
    t = restates_tier(b, a, same_source, across=across, block=block)
    if t in (None, CLINICAL_REFUSED):
        return False
    raw = _tier(norm_text(CITE.sub("", b)), norm_text(CITE.sub("", a)), CITE.sub("", b), same_source, across, block)
    return raw in (None, CLINICAL_REFUSED)


def restates(b: str, a: str, same_source: bool) -> bool:
    """True when sentence `b` may be dropped because sentence `a` states it."""
    t = restates_tier(b, a, same_source)
    return t is not None and t != CLINICAL_REFUSED


def restated_lost(
    clusters_text: str, merged_text: str, hd: Headings, *, code: Collection[int] | None = None
) -> list[str]:
    """One line per sentence of the clusters whose numbers, content words or
    negation no surviving sentence of its entry bearing its citation carries;
    [] when nothing was lost. The independent falsifier (`merge_lost`)."""
    from . import merge_lost as ML  # merge_lost reads this module's parse

    return ML.restated_lost(clusters_text, merged_text, hd, code=code)


def check(
    clusters_text: str, merged_text: str, hd: Headings, *, code: Collection[int] | None = None
) -> tuple[int, list[str]]:
    """(rc, report). rc 0 = the merge is not falsified.

    `code`: the clusters (1-based, in order) whose entry the code collapse
    wrote; None is every cluster. A cluster the model merged is checked as
    before the collapse existed (checks 3 to 5, same-citation credit only):
    check 6 and its word order hold the code's drops, never the model's
    wording (2026-12-02)."""
    from . import merge_lost as ML

    clusters = parse_clusters(clusters_text)
    entries = parse_entries(merged_text)
    rep: list[str] = []
    rc = 0
    cites_in = {norm_cite(x) for c in clusters for x in CITE.findall(c["body"])}
    cites_out = {norm_cite(x) for e in entries for x in CITE.findall(e["body"])}
    lost = sorted(cites_in - cites_out)
    rep.append(f"citations: {len(cites_in)} in, {len(cites_out)} out, {len(lost)} lost")
    rep.extend(f"   LOST {x}" for x in lost[:20])
    if lost:
        rc = rc or 3
    n_in = n_collapse = 0
    for i, (c, ents) in enumerate(zip(clusters, ML.paired(clusters, entries)), 1):
        pairs = distinct_paragraphs(c["body"], hd)
        n_in += len(pairs)
        if code is not None and i not in code:
            n_collapse += containment_collapses(pairs)
            continue
        n_collapse += ML.carried_collapses(c, [u for e in ents for u in ML.block_units(e["body"], hd)], hd)
    n_out = sum(len(distinct_paragraphs(e["body"], hd)) for e in entries)
    floor = n_in - n_collapse
    rep.append(
        f"paragraphs: {n_in} distinct in, {n_collapse} same-cite containment collapse(s) allowed, "
        f"floor {floor}, {n_out} out"
    )
    if n_out < floor:
        rep.append(f"   LOST {floor - n_out} paragraph(s)")
        rc = rc or 4
    rep.append(f"entries: {len(clusters)} clusters in, {len(entries)} out")
    if len(entries) != len(clusters):
        rc = rc or 5
    gone = ML.restated_lost(clusters_text, merged_text, hd, code=code)
    rep.append(f"restated sentences: {len(gone)} lost")
    rep.extend(f"   {x}" for x in gone[:20])
    if gone:
        rc = rc or 6
    rep.append("merge falsifier: " + ("PASS" if rc == 0 else f"FAIL (exit {rc})"))
    return rc, rep
