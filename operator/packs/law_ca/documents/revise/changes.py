"""A revision's changes: what the agent proposes, which of them code admits, the complete text each writes,
and code's own check of what each kind of change may do.

The agent's one paid run returns changes.json, one entry per change::

    {"changes": [{"quote": "<the request's own words for this change>", "file": "<delivered file name>",
                  "target": "item:7", "part": "objections", "kind": "shorten", "text": "<new text>",
                  "cites": ["<matter file name>", ...]}]}

``kind`` is ``replace`` (the part's complete new text), ``shorten`` (the part's complete new, shorter
text), ``add_sentence`` (only the sentences to add; code writes them after the part's own), ``caption_field``
(the field's new value, ``cites`` naming the pleading it was copied from), ``append_item`` (a new item at
the end: ``parts`` gives text for every part the last item has) or ``exhibit_add`` (``source``: the matter
file and pages; revise/exhibits.py cuts them).

ADMITTED (``admit``) only when the request named it (named.py): its quote is the request's own words; the
targets code reads in that quote are exactly the targets the changes carrying that quote touch (a caption
quote may leave a field as it is); the target is one unit of one delivered document; the part is one the
quote allows; every target code pinned from the whole request has its change; and every number the request
names sits inside an admitted change's quote. Anything else refuses the whole reply
(``revise_change_refused``): a revision files all its changes or none.

CHECKED by code (``mode_problem``): a shortened part is shorter and states no figure, date, citation or name
it did not; an added sentence keeps every sentence the part had, and each figure, date or capitalised name it
adds is in the request's quote or in a matter file the change cites; a caption value occurs in the pleading
the change cites. The separate checker's verdict per change (``verdicts``) is met, not_met,
more_than_asked, states_something_not_in_file or rule_broken; only met passes.

Mirrors the old drafting route's proven checks (runners/jobs/jobs/drafting/revise/checks.py ``_shorter`` and
``tokens``, the figures, numbers, dates, quotations and citations a shortened text may not add; and
drafting/paper/carry.py ``_mode_problem``, an add keeps every sentence of the part as it was).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.discovery import exhibits as labelling
from packs.law_ca.documents.revise import named, pairing
from packs.law_ca.documents.revise.apply import Change

CHANGE_REFUSED = "revise_change_refused"
CHECK_FAILED = "revise_check_failed"
UNPROVEN = "revise_unproven"

KINDS = ("replace", "shorten", "add_sentence", "caption_field", "append_item", "exhibit_add", "remove_unit")
ITEM_PARTS = ("request", "objections", "answer", "whole")
VERDICTS = ("met", "not_met", "more_than_asked", "states_something_not_in_file", "rule_broken")
#: The fields a change in changes.json may carry, and the only ones kept from it. Every other field a check
#: reads (the part as it was and as it is now, an appended item's context, a cut exhibit, the other asks of a
#: located unit) is written by code; one the model wrote under such a name would act as authority, so it is
#: dropped here (review of the located path, 2026-12-14: a model-written "also" passed an invented address as
#: the request's own words).
MODEL_FIELDS = (
    "quote", "file", "target", "part", "kind", "text", "parts", "cites",
    "source", "pages", "exhibit", "mode", "thing", "responses", "title",
)  # fmt: skip
#: The most changes one reply may carry: past it the reply is no targeted revision.
MAX_CHANGES = 200
SAY_MAX = 600


class Refused(Exception):
    """A reply code will not apply: held for SMD under ``code``, nothing filed."""

    def __init__(self, code: str, why: str, *, reask: bool = False) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why, self.reask = code, why, reask


@dataclass(frozen=True)
class Proposed:
    """One change as the agent proposed it, in a closed form."""

    n: int  # its place in the reply, from 1
    quote: str
    file: str
    target: str
    part: str
    kind: str
    text: str = ""
    parts: dict[str, str] | None = None
    cites: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict, compare=False)
    #: Where each line goes, set by code when it admits a located change (located.admit); never the model's.
    plan: Any = field(default=None, compare=False)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.file, self.target, self.part)


# ---- the reply ------------------------------------------------------------------------------------------


def _str(v: Any) -> str | None:
    return v if isinstance(v, str) else None


def parse(raw: Any) -> list[Proposed]:
    """changes.json in its closed form, or Refused."""
    got = raw.get("changes") if isinstance(raw, dict) else None
    if not isinstance(got, list) or not got:
        raise Refused(CHANGE_REFUSED, 'the reply is not {"changes": [...]} with at least one change')
    if len(got) > MAX_CHANGES:
        raise Refused(CHANGE_REFUSED, f"{len(got)} changes is no targeted revision")
    out: list[Proposed] = []
    for n, c in enumerate(got, 1):
        if not isinstance(c, dict):
            raise Refused(CHANGE_REFUSED, f"change {n} is not an object")
        kind = _str(c.get("kind"))
        if kind not in KINDS:
            raise Refused(CHANGE_REFUSED, f"change {n}: kind {c.get('kind')!r} is not one of {', '.join(KINDS)}")
        quote, file = _str(c.get("quote")) or "", _str(c.get("file")) or ""
        target, part = _str(c.get("target")) or "", _str(c.get("part")) or "whole"
        text = _str(c.get("text"))
        if not quote.strip() or not file:
            raise Refused(CHANGE_REFUSED, f"change {n}: no quote of the request, or no file")
        parts = c.get("parts")
        _closed(n, c, kind, part, text)
        if kind == "exhibit_add":
            target = named.EXHIBIT
        elif not target:
            raise Refused(CHANGE_REFUSED, f"change {n}: no target")
        if part not in (*ITEM_PARTS, "heading"):
            raise Refused(CHANGE_REFUSED, f"change {n}: part {part!r} is not one code writes")
        cites = c.get("cites")
        cited = tuple(x for x in cites if isinstance(x, str)) if isinstance(cites, list) else ()
        out.append(
            Proposed(
                n=n,
                quote=quote,
                file=file,
                target=target,
                part=part,
                kind=kind,
                text=text or "",
                parts={str(k): str(v) for k, v in parts.items()} if isinstance(parts, dict) else None,
                cites=cited,
                raw={k: c[k] for k in MODEL_FIELDS if k in c},
            )
        )
    return out


def _closed(n: int, c: dict[str, Any], kind: str, part: str, text: str | None) -> None:
    """What each kind of change must carry: an appended item its parts' text, an exhibit its source file and
    pages (and a new one the request's words for it and its responses), any other change its text."""
    parts = c.get("parts")
    if kind == "append_item":
        if not isinstance(parts, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in parts.items()):
            raise Refused(CHANGE_REFUSED, f"change {n}: an appended item gives text for each of its parts")
    elif kind == "exhibit_add":
        source = c.get("source")
        if not isinstance(source, dict) or not _str(source.get("file")) or not isinstance(source.get("pages"), list):
            raise Refused(CHANGE_REFUSED, f"change {n}: an exhibit names its source file and pages")
        if not c.get("exhibit") and (not _numbers(c.get("responses")) or not _str(c.get("thing"))):
            raise Refused(
                CHANGE_REFUSED,
                f"change {n}: a new exhibit names the request's words for it and the responses it is attached to",
                reask=True,
            )
    elif kind == "remove_unit":
        if (text or "").strip():
            raise Refused(CHANGE_REFUSED, f"change {n}: a removed paragraph carries no text")
    elif text is None or (not text.strip() and not (kind in ("replace", "shorten") and part == "objections")):
        # Only the objections may be left empty: "withdraw the objections to No. 7" (review 2026-12-07).
        raise Refused(CHANGE_REFUSED, f"change {n}: no text")


def _numbers(value: object) -> list[str]:
    """A list of item numbers ([3, "5", "12.1"]), as strings; [] when it is not one."""
    if not isinstance(value, list) or not value:
        return []
    out = [str(v) for v in value if isinstance(v, int | str) and not isinstance(v, bool)]
    if len(out) != len(value) or not all(re.fullmatch(r"\d+(?:\.\d+)?", x) for x in out):
        return []
    return out


# ---- admission ------------------------------------------------------------------------------------------


def _part_allowed(read_part: str, proposed: Proposed) -> bool:
    """A quote that names a part allows that part only; one that names the whole item allows any of its parts."""
    return read_part == "whole" or read_part == proposed.part


def _read(p: Proposed, request: str, docs: dict[str, Any]) -> list[named.Target]:
    """The targets code reads in a change's quote, or Refused when it reads none it can pin."""
    try:
        return named.read(p.quote, request, docs)
    except named.Unpinned as exc:
        raise Refused(CHANGE_REFUSED, f"change {p.n}: its quote names nothing code can pin ({exc.why})") from exc


def _admit_one(p: Proposed, request: str, docs: dict[str, Any]) -> None:
    """One change by itself: its quote is the request's own words, and its target is in its document (an
    exhibit change's quote asks for an exhibit of that document)."""
    if not named.in_request(p.quote, request):
        raise Refused(CHANGE_REFUSED, f"change {p.n}: its quote is not the request's own words")
    if p.kind == "remove_unit":  # only where every word of the paragraph is located (located.py ``admit``)
        raise Refused(CHANGE_REFUSED, f"change {p.n}: a paragraph is removed whole only for a located ask")
    if p.kind == "exhibit_add":
        if named.Target(p.file, named.EXHIBIT, "whole") not in _read(p, request, docs):
            raise Refused(CHANGE_REFUSED, f"change {p.n}: its quote asks for no exhibit of {p.file}")
        return
    units = docs.get(p.file)
    if units is None:
        raise Refused(CHANGE_REFUSED, f"change {p.n}: {p.file} is not a delivered document")
    if p.kind != "append_item" and units.unit(p.target) is None:
        raise Refused(CHANGE_REFUSED, f"change {p.n}: {p.file} has no {p.target}")
    # A caption field is changed only as a caption value, checked against the pleading it cites; a caption
    # value goes only into a caption field (review 2026-12-07: a "replace" of the case number skipped that).
    if p.target.startswith("caption:") != (p.kind == "caption_field"):
        raise Refused(CHANGE_REFUSED, f"change {p.n}: a caption field takes a caption_field change, and only it")


def _admit_quote(group: list[Proposed], request: str, docs: dict[str, Any]) -> None:
    """The changes that carry one quote touch exactly what code reads in it (a caption quote may leave a
    field as it is), each in a part the quote allows."""
    # An exhibit the quote also asks for is an exhibit change's to make, never one of these.
    read = [t for t in _read(group[0], request, docs) if t.unit != named.EXHIBIT]
    units_read = {(t.file, t.unit): t.part for t in read}
    may_keep = {(t.file, t.unit) for t in read if t.may_keep}
    for p in group:
        where = (p.file, p.target)
        if where not in units_read:
            raise Refused(CHANGE_REFUSED, f"change {p.n}: {p.target} of {p.file} is not what its quote names")
        if not _part_allowed(units_read[where], p):
            raise Refused(CHANGE_REFUSED, f"change {p.n}: its quote names the {units_read[where]}, not the {p.part}")
    touched = {(p.file, p.target) for p in group}
    caption = all(u.startswith("caption:") for _f, u in units_read)
    if (
        touched != set(units_read)
        and not (caption and touched <= set(units_read))
        and not (touched <= set(units_read) and set(units_read) - touched <= may_keep)
    ):
        left = sorted(f"{u} of {f}" for f, u in set(units_read) - touched)
        raise Refused(CHANGE_REFUSED, f"the quote {group[0].quote!r} also names {', '.join(left)}, left unchanged")


def _admit_coverage(proposed: list[Proposed], request: str, docs: dict[str, Any], pinned: list[named.Target]) -> None:
    """Every target the request names has its change, and every number it names sits inside a change's quote."""
    covered = {(p.file, named.EXHIBIT if p.kind == "exhibit_add" else p.target) for p in proposed}
    left = [
        t for t in pinned if (t.file, t.unit) not in covered and not t.unit.startswith("caption:") and not t.may_keep
    ]
    if left:
        raise Refused(CHANGE_REFUSED, f"the request names {left[0].unit} of {left[0].file}, and no change makes it")
    missed = named.uncovered(request, (p.quote for p in proposed), docs)
    if missed:
        raise Refused(CHANGE_REFUSED, missed[0])


def admit(proposed: list[Proposed], request: str, docs: dict[str, Any], pinned: list[named.Target]) -> list[Proposed]:
    """The proposed changes when every one is a change the request named, or Refused (module docstring)."""
    seen: set[tuple[str, str, str]] = set()
    by_quote: dict[str, list[Proposed]] = {}
    for p in proposed:
        if p.key in seen and p.kind != "exhibit_add":  # one request may attach several exhibits
            raise Refused(CHANGE_REFUSED, f"change {p.n}: a second change to {p.target} {p.part} of {p.file}")
        seen.add(p.key)
        _admit_one(p, request, docs)
        if p.kind != "exhibit_add":
            by_quote.setdefault(" ".join(named._words(p.quote)), []).append(p)
    for group in by_quote.values():
        _admit_quote(group, request, docs)
    try:
        pairing.check([p for p in proposed if p.kind == "exhibit_add" and pairing.is_new(p.raw)], docs)
    except pairing.Unpaired as exc:
        raise Refused(CHANGE_REFUSED, exc.why, reask=exc.reask) from exc
    _admit_coverage(proposed, request, docs, pinned)
    return proposed


# ---- the complete text each change writes ---------------------------------------------------------------


def before_text(p: Proposed, units: Any) -> str:
    """The part's text as delivered ("" for an appended item)."""
    if p.kind in ("append_item", "exhibit_add"):
        return ""
    unit = units.unit(p.target)  # a removed paragraph: its text as it was
    return str((unit.parts if unit is not None else {}).get(p.part, ""))


def compose(p: Proposed, units: Any) -> Change:
    """The change as apply.py writes it: the part's complete new text."""
    if p.kind == "append_item":
        return Change(p.target, "whole", "append_item", parts=dict(p.parts or {}))
    if p.kind == "remove_unit":
        return Change(p.target, "whole", "remove_unit")
    if p.kind == "add_sentence":
        old = before_text(p, units).rstrip()
        added = p.text.strip()
        return Change(p.target, p.part, "add_sentence", f"{old} {added}" if old else added, plan=p.plan)
    return Change(p.target, p.part, p.kind, p.text, plan=p.plan)


def after_text(p: Proposed, change: Change) -> str:
    if p.kind == "append_item":
        return "\n".join(f"{k}: {v}" for k, v in (change.parts or {}).items())
    return change.text


# ---- code's own check of each kind of change (mirrors checks._shorter/tokens, carry._mode_problem) ---------

_FIGURE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?")
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?(?![\w])")
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_DATE = re.compile(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:,\s*\d{{4}})?|\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b")
_QUOTE = re.compile(r"[\"“]([^\"“”\n]{12,})[\"”]")
_CITE = re.compile(
    r"§+\s*\d[\w.()-]*|\b\d+\s+(?:Cal\.|U\.S\.|F\.\s?\d?d|F\.\s?Supp\.|S\.\s?Ct\.)[\w. ]*?\s\d+"
    r"|\((?:Ex\.|Exh\.|Exhibit)\s*\d+[^()]*\)|\((?=[^()]*\bDep\.\s*\d+:\d+)[^()]*\)"
)
_NUMWORD = re.compile(
    r"(?i)\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|"
    r"thousand|million|dozen|several|multiple|numerous)\b"
)
#: A capitalised word mid-sentence that names no one: the parties' roles and the papers' own words.
_COMMON = frozenset(
    "plaintiff plaintiffs defendant defendants responding propounding party parties court request requests "
    "response responses interrogatory interrogatories special form production admission admissions document "
    "documents exhibit exhibits code section civil procedure california evidence answer objection objections "
    "i the a an and or of to in on for no nos set one two three dated attorney attorneys counsel "
    "monday tuesday wednesday thursday friday saturday sunday "
    "admit admits admitted deny denies denied without waiving".split()
)
#: Words a sentence opens with that name no one: the one fixed list of them (each checked not to be a
#: surname in practice). Any other capital at a sentence's start is a name unless the firm's papers, the part
#: or a cited file begin a sentence with it (``openers``).
_STARTERS = frozenset(
    "the a an this that these those he she they it its his her their we our you your on in at as to for from "
    "by with upon after before during when while if because since although however further furthermore "
    "additionally also moreover subject without notwithstanding pursuant per thus there here such each every "
    "all any no not yes state identify describe admit produce produced list explain provide give set please "
    "will see unknown none responding objection plaintiff defendant discovery investigation".split()
)
_SENTENCE = re.compile(
    r"(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bNo\.)(?<!\bMrs\.)(?<!\bv\.)(?<!\bInc\.)(?<!\bSt\.)"
    r"(?<=[.!?])\s+(?=[A-Z\"“(])|\n+"
)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text or "") if s.strip()]


def _bare(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.lower()))


def tokens(text: str) -> set[str]:
    """The figures, numbers, dates, quotations, citations and counts a text states."""
    t = text or ""
    out = {m.group(0).replace(" ", "") for m in _FIGURE.finditer(t)}
    out |= {m.group(0).rstrip(",") for m in _NUMBER.finditer(t)}
    out |= {" ".join(m.group(0).split()) for m in _DATE.finditer(t)}
    out |= {m.group(1).strip().lower() for m in _QUOTE.finditer(t)}
    out |= {" ".join(m.group(0).split()) for m in _CITE.finditer(t)}
    out |= {f"#{m.group(1).lower()}" for m in _NUMWORD.finditer(t)}
    return out


def openers(*texts: str) -> frozenset[str]:
    """The words some texts begin a sentence with, in lower case: a word the firm's papers already open a
    sentence with is an ordinary word there, never a new name."""
    out = set()
    for t in texts:
        for s in sentences(t or ""):
            first = re.match(r"[\"“(]*([A-Za-z][a-zA-Z'’-]*)", s.strip())
            if first:
                out.add(first.group(1).lower())
    return frozenset(out)


def names(text: str, ordinary: frozenset[str] = frozenset()) -> set[str]:
    """The capitalised words a text uses that are not the papers' common words: names. A capital at the
    start of a sentence is a name unless it is one of the response openers (``_STARTERS``) or a word the
    firm's papers, the part or a cited matter file themselves begin a sentence with (``ordinary``, from
    ``openers``): "Produced as Exhibit C." and "Will supplement." open with ordinary words; "Garcia treated
    Plaintiff" and "Mason treated Plaintiff" open with names, though a long document writes "mason" somewhere
    (review 2026-12-07, last reads). A two-word name ("Mesa Clinic") is held by its second word."""
    out: set[str] = set()
    for s in sentences(text):
        for m in re.finditer(r"\b[A-Z][a-zA-Z'’-]+", s):
            low = m.group(0).lower()
            if low in _COMMON or (m.start() == 0 and (low in _STARTERS or low in ordinary)):
                continue
            out.add(m.group(0))
    return out


def _words_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def _known(tok: str, *sources: str) -> bool:
    low = tok.lower()
    return any(low in (s or "").lower() or tok in tokens(s or "") for s in sources)


def _named(name: str, *sources: str) -> bool:
    """Whether a source already names ``name``: the same capitalised word, standing as a word."""
    pattern = re.compile(rf"(?<![\w'’-]){re.escape(name)}(?![\w'’-])")
    return any(pattern.search(s or "") for s in sources)


def facts_problem(
    added: str, quote: str, before: str, cited: Iterable[str], ordinary: frozenset[str] = frozenset()
) -> str:
    """A figure, date, citation or name ``added`` states that is in neither the quote, the part as it was,
    nor a cited matter file's text."""
    texts = [quote, before, *cited]
    ordinary = ordinary | openers(*texts)
    # An exhibit's label is code's (implied.py labels a new one, ``unknown_label`` holds one no exhibit has):
    # "Exhibit 3" states no figure (review of #4446, 2026-12-08: a numbered new exhibit failed its check).
    added = labelling.unreferenced(added)
    for tok in sorted(tokens(added)):
        if not _known(tok, *texts):
            return f"it adds {tok!r}, which neither the request nor a cited matter file states"
    for name in sorted(names(added, ordinary)):
        if not _named(name, *texts):
            return f"it adds the name {name!r}, which neither the request nor a cited matter file states"
    return ""


def _shorter_problem(kind: str, before: str, after: str, ordinary: frozenset[str]) -> str:
    """A shortened part is shorter and states nothing it did not; a removed paragraph leaves no words."""
    if kind == "remove_unit":
        return "" if not after.strip() else "a removed paragraph still has words"
    if _words_count(after) >= _words_count(before):
        return f"not shorter ({_words_count(after)} words, was {_words_count(before)})"
    new = tokens(after) - tokens(before)
    if new:
        return f"a shortened text states {sorted(new)[0]!r}, which the part did not"
    fresh = {n for n in names(after, ordinary | openers(before)) if not _named(n, before)}
    if fresh:
        return f"a shortened text names {sorted(fresh)[0]!r}, which the part did not"
    return ""


def mode_problem(
    p: Proposed,
    before: str,
    after: str,
    cited_text: Callable[[str], str | None],
    context: str = "",
    ordinary: frozenset[str] = frozenset(),
    also: Iterable[str] = (),
) -> str:
    """Why ``after`` breaks what ``p.kind`` allows of ``before``; "" when it keeps it.

    ``also``: the other quotes of the request a located change makes (located.quotes_at), built by code from
    the request's verified words, never read from the change itself.

    ``cited_text(file)`` is a cited matter file's text, or None when the file is not on the matter or code
    cannot read it. ``context``: for an appended item, the last item it follows, whose words (the firm's own
    objections, the parties' names) a new item may use. ``ordinary``: the words the firm's delivered papers
    begin sentences with (``openers``), which a sentence may open with without naming anyone."""
    cited = [t for t in (cited_text(f) for f in p.cites) if t is not None]
    unknown = [f for f in p.cites if cited_text(f) is None]
    # A located change (revise/located.py) also makes the other asks located in its unit: their words count.
    quote = " ".join([p.quote, *also])
    if p.kind in ("shorten", "remove_unit"):
        return _shorter_problem(p.kind, before, after, ordinary)
    if p.kind == "add_sentence":
        kept = {_bare(s) for s in sentences(after)}
        for s in sentences(before):
            if _bare(s) not in kept and _bare(s) not in _bare(after):
                return "an added sentence would lose a sentence the part had"
        if unknown:
            return f"it cites {unknown[0]!r}, which is no matter file code can read"
        return facts_problem(p.text, quote, before, cited, ordinary)
    if p.kind == "caption_field":
        if not p.cites:
            return "a caption value names no pleading it was copied from"
        if unknown:
            return f"the caption value's pleading {unknown[0]!r} is no matter file code can read"
        flat = " ".join(after.split()).lower()
        if not any(flat in " ".join(t.split()).lower() for t in cited):
            return "the caption value does not occur in the pleading it cites"
        return ""
    if p.kind in ("append_item", "replace"):
        if unknown:
            return f"it cites {unknown[0]!r}, which is no matter file code can read"
        # What a replace adds is held to the same rule as an added sentence: its figures, dates and names
        # are the request's, the part's own, or a cited matter file's (review 2026-12-07).
        return facts_problem(after, quote, before or context, cited, ordinary)
    return ""


# ---- the checker's verdicts -----------------------------------------------------------------------------


REQUEST_VERDICTS = ("complete", "missing")


def request_verdict(raw: Any) -> dict[str, str] | None:
    """The checker's verdict on the request as a whole: whether every change it asks for is made by some
    change (``complete``) or one is not (``missing``); None when it gave neither."""
    got = raw.get("request") if isinstance(raw, dict) else None
    if not isinstance(got, dict) or got.get("verdict") not in REQUEST_VERDICTS:
        return None
    say = got.get("say")
    return {"verdict": str(got["verdict"]), "say": " ".join(say.split())[:SAY_MAX] if isinstance(say, str) else ""}


def verdicts(raw: Any, ids: Iterable[int]) -> dict[int, dict[str, str]] | None:
    """The checker's verdict for each change id, or None when the check is unusable (not every id has one
    of the five verdicts)."""
    got = raw.get("changes") if isinstance(raw, dict) else None
    if not isinstance(got, list):
        return None
    out: dict[int, dict[str, str]] = {}
    for row in got:
        if not isinstance(row, dict) or type(row.get("id")) is not int or row.get("verdict") not in VERDICTS:
            continue
        say = row.get("say")
        out[row["id"]] = {
            "verdict": str(row["verdict"]),
            "say": " ".join(say.split())[:SAY_MAX] if isinstance(say, str) else "",
        }
    want = set(ids)
    return out if want <= set(out) else None


def as_json(p: Proposed) -> dict[str, Any]:
    """A change as a step result keeps it (and as the next run reads it)."""
    out = dict(p.raw)
    out.update(n=p.n, quote=p.quote, file=p.file, target=p.target, part=p.part, kind=p.kind, text=p.text)
    if p.parts is not None:
        out["parts"] = dict(p.parts)
    out["cites"] = list(p.cites)
    return out


def from_json(d: dict[str, Any]) -> Proposed:
    return Proposed(
        n=int(d["n"]),
        quote=str(d["quote"]),
        file=str(d["file"]),
        target=str(d["target"]),
        part=str(d["part"]),
        kind=str(d["kind"]),
        text=str(d.get("text") or ""),
        parts=dict(d["parts"]) if isinstance(d.get("parts"), dict) else None,
        cites=tuple(d.get("cites") or ()),
        raw=dict(d),
    )


__all__ = [
    "CHANGE_REFUSED",
    "CHECK_FAILED",
    "KINDS",
    "Proposed",
    "Refused",
    "UNPROVEN",
    "VERDICTS",
    "admit",
    "after_text",
    "as_json",
    "before_text",
    "compose",
    "facts_problem",
    "from_json",
    "mode_problem",
    "names",
    "parse",
    "sentences",
    "tokens",
    "request_verdict",
    "verdicts",
]
