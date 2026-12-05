"""The revise lane's own checks, run on the finisher's revision before the
reader and before anything is filed.

WHY (2026-12-03). The gate (``accept.py``) proves the mechanics of the
agent's rows and that no fact is made up, and judged nothing else: which
responses a request may touch was "the model's choice", an objection the
agent wrote was any sentence, a restated request or the closing could be
reworded, a rule the firm had in force could be left off or taken out. The
hold-only reader was the one content check. In rehearsal the finisher
accepted 7 to 15 of 22 revisions known to be wrong, and it was switched off
(#4305). A delivery the lane makes of the same kind passes the checks below;
a finished one now passes the same, and when it cannot, it is refused (a
second round for the agent) or held, and SMD finishes it by hand as before.

WHICH KINDS. A revision of a filed set of discovery responses
(``revise_discovery_response``: the lane is ``revise/set_run.ReviseSetRun``)
is the only kind whose lane checks are wired here. Every other kind is held
``no_lane_checks`` before the agent reads anything (``finish.inputs``): the
finisher never files a kind whose lane checks it cannot run.

THE CHECKS, each the lane's own code on the base as filed and the revision:

* :func:`preflight`, at pull time before any spend and again at finish (the
  rules can change): the base read (``set_units.read_base``) as numbered
  responses proven to write back element for element, else held
  ``lane_unread``; a set carrying a firm rule no code applies yet held
  ``rule_uncoded``, as the lane holds it (``rules_uncoded.before_spend``); a
  seat whose rules are on and a job that never froze them held
  ``rules_unread``;
* the revision's read: it reads as the same numbered responses, else refused;
* the request match (``instructions.py``'s code half), on the asks code
  froze at pull time (``asks.read``): every response number the email's
  own lines name sits inside an ask (``instructions.uncovered``); every number
  an ask names is changed (``ask_partly_done``), a series as each response of
  it the document has; a response changes only when an ask names it, or when
  the change only adds a rule's words that the rules' reader puts in that
  response, a rule of that set type (else ``response_unasked``);
* the change's proof (``carry.prove``): the responses numbered as filed and
  each request restated as filed, nothing outside the responses changed
  (``region_change``), an objection added only in the firm's own words, no part
  holding a tracked change touched, no format finding of a kind the filed file
  did not have; the same format and part fingerprints read again on the
  finisher's own file, the one that is filed;
* the rules: no rule's words a response carried are taken out
  (``rule_removed``), and the rules in force read against the revision by the
  lane's own reader change nothing (``rule_not_applied``): the firm-rules
  stage when the firm has it on for revisions, else ``revise/rules.py``'s
  values (a rule the firm gave no words for set aside, as ``set_run._rules``
  does). That reader is a paid call on the firm's audit model; it runs only
  after every code check passed. Every rule read here is the set type's
  (``firm_wording.covering``).
"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable

from ... import firm_wording
from .. import rules_uncoded
from ..outcome import DraftingFailed
from ..paper import carry, target as tg
from ..revise import instructions as ins_mod, numbers as num, rules as rules_mod, set_units as su
from ..rulebook import book as book_mod, hook as rule_hook, left_notes, stage as rule_stage
from ..rulebook.types import ITEM_WORD, SET_DOC, StageDoc, StageJob
from . import asks as asks_mod
from .edits import Reason

#: The kinds whose lane checks run here; every other kind is never finished.
KINDS = frozenset({"revise_discovery_response"})
Ask = Callable[[str, str, str, int], str]
_WORD = re.compile(r"\w+")


class Held(Exception):
    """A revision no round of the agent's can make deliverable: held, nothing filed."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


@dataclass(frozen=True)
class Job:
    """What the checks read of the job: its class, the set type it was
    delivered as (None: read from the headings), the firm, its data dir (the
    frozen rules), the email's own words and the asks code froze for it."""

    cls: str
    set_type: str | None
    firm: Any
    data: Path
    request: str
    asks: tuple[asks_mod.Ask, ...] = ()
    rules: tuple[dict[str, Any], ...] | None = None


@dataclass(frozen=True)
class Pre:
    """The base as :func:`preflight` read it: its work dir (``base.docx`` in
    it), its markdown and document, its set type and the rules of that type."""

    work: Path
    base: bytes
    md: str
    doc: tg.Document
    set_type: str
    rules: list[dict[str, Any]]

    @property
    def dotted(self) -> frozenset[str]:
        """The dotted response numbers the base has (``numbers.mentions(known=)``)."""
        return frozenset(n for n in self.doc.by_number() if "." in str(n))


def supported(kind: str) -> bool:
    return kind in KINDS


def _read(path: Path, work: Path, set_type: str | None) -> tuple[str, tg.Document]:
    work.mkdir(parents=True, exist_ok=True)
    return su.read_base(path, work, set_type)


def _rules(job: Job, set_type: str | None) -> list[dict[str, Any]]:
    """The job's frozen rules for this set type (``rules_for``); held when the
    seat's rules are on and this job froze none. ``job.rules`` (a rehearsal's)
    stands in for a frozen file."""
    if job.rules is not None:
        return firm_wording.covering(list(job.rules), job.cls, set_type)
    if firm_wording.record(job.data) is None:  # only whether it froze at all
        if firm_wording.switched_on():
            raise Held("rules_unread", "the firm's rules were never read for this job; SMD finishes it")
        return []
    return firm_wording.rules_for(job.data, set_type)


def _uncoded(job: Job, set_type: str) -> None:
    planned = SimpleNamespace(data=job.data, firm=job.firm, units=lambda: [SimpleNamespace(variant=set_type)])
    try:
        rules_uncoded.before_spend(planned)
    except DraftingFailed as exc:
        raise Held("rule_uncoded", str(exc)[:300]) from None


def _named(asks: Iterable[asks_mod.Ask], numbers: list[str]) -> tuple[set[str], list[str]]:
    """(the response numbers the asks name, each series ``N.*`` as each N.k
    the document has; the series that name none of its responses)."""
    out: set[str] = set()
    empty: list[str] = []
    for a in asks:
        for n in a.numbers:
            head = num.series_head(n)
            if head is None:
                out.add(n)
                continue
            got = {x for x in numbers if x.startswith(f"{head}.")}
            out |= got
            if not got:
                empty.append(n)
    return out, empty


def _words(text: str) -> list[str]:
    return _WORD.findall(book_mod.fold(tg.plain(text)))


def _strip(words: list[str], phrases: list[list[str]]) -> tuple[list[str], int]:
    """``words`` with every run of a phrase's words taken out, and how many were."""
    out: list[str] = []
    hits, i = 0, 0
    while i < len(words):
        p = next((p for p in phrases if p and words[i : i + len(p)] == p), None)
        if p is None:
            out.append(words[i])
            i += 1
        else:
            hits, i = hits + 1, i + len(p)
    return out, hits


def _rule_only(old: str, new: str, phrases: list[list[str]]) -> bool:
    """The change only adds the firm's rule words: every other word as it was."""
    a, had = _strip(_words(old), phrases)
    b, has = _strip(_words(new), phrases)
    return a == b and has > had


def _phrases(rules: list[dict[str, Any]]) -> list[list[str]]:
    """The rules' own words, each as its word list (the rules are the set type's: ``covering``)."""
    return [w for r in rules for p in rules_mod.phrases(r) if (w := _words(p))]


def _changed(a: tg.Document, b: tg.Document) -> set[str]:
    """The response numbers both documents have whose text differs."""
    an, bn = a.by_number(), b.by_number()
    return {n for n in an if n in bn and tg.plain(a.text_of(an[n])) != tg.plain(b.text_of(bn[n]))}


def changed(base: bytes, revised: bytes) -> set[str]:
    """The responses ``revised`` changes from ``base``, as the lane reads both
    (the rehearsal's revert step, ``replay._reverts``)."""
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        (w / "a.docx").write_bytes(base)
        (w / "b.docx").write_bytes(revised)
        _ma, a = _read(w / "a.docx", w / "ra", None)
        _mb, b = _read(w / "b.docx", w / "rb", None)
    return _changed(a, b)


def _match(
    job: Job, a: tg.Document, b: tg.Document, phrases: list[list[str]]
) -> tuple[set[str], set[str], list[Reason]]:
    """(the responses the asks name, those changed only by adding rule words,
    the request-match refusals). A rule-words-only change stands only where
    the rules' reader puts those words (``_applied``)."""
    an, bn = a.by_number(), b.by_number()
    changed = _changed(a, b)
    known = frozenset(n for n in an if "." in str(n))
    why = [Reason("ask_uncovered", None, x) for x in ins_mod.uncovered(job.request, [x.quote for x in job.asks], known)]
    named, empty = _named(job.asks, list(an))
    for n in sorted({*empty, *(named - set(an))}, key=str):
        why.append(Reason("ask_not_in_document", None, f"an ask names response {n}, which this document lacks"))
    named &= set(an)
    for n in sorted(named - changed):
        why.append(Reason("ask_partly_done", None, f"response {n} is named by an ask and did not change"))
    extra = {n for n in changed - named if _rule_only(a.text_of(an[n]), b.text_of(bn[n]), phrases)}
    for n in sorted(changed - named - extra):
        why.append(Reason("response_unasked", None, f"response {n} changed and no ask names it"))
    return named, extra, why


def _kept_rules(a: tg.Document, b: tg.Document, phrases: list[list[str]]) -> list[Reason]:
    """No rule's words a response carried taken out of it."""
    an, bn = a.by_number(), b.by_number()
    why = []
    for n, r in an.items():
        if n not in bn:
            continue
        _a, had = _strip(_words(a.text_of(r)), phrases)
        _b, has = _strip(_words(b.text_of(bn[n])), phrases)
        if has < had:
            why.append(Reason("rule_removed", None, f"response {n} lost the firm's rule words it carried"))
    return why


def _firm_words(job: Job, rules: list[dict[str, Any]], set_type: str) -> carry.Firm:
    """The words a change may add as an objection (``book_run.firm_words``)."""
    said = frozenset(book_mod.bare(p) for r in rules for p in rules_mod.phrases(r))
    return carry.Firm(book_mod.load(job.firm), said, ITEM_WORD.get(SET_DOC.get(set_type, ""), ""))


def _fmt(job: Job) -> dict[str, Any] | None:
    fmt = (getattr(job.firm, "data", None) or {}).get("format")
    return copy.deepcopy(fmt) if isinstance(fmt, dict) else None


def _prove(
    job: Job, paths: tuple[Path, Path, Path], mds: tuple[str, str], allowed: set[str], firm: carry.Firm
) -> list[Reason]:
    """``carry.prove`` on the lane's remake of the revision, then its file
    checks on the finisher's own file (the one filed)."""
    base, revised, work = paths
    revised_parts = carry.read_filed(base).revised
    try:
        rec = carry.prove(
            mds[0], base, mds[1], work / "lane.docx", allowed, index_ok=False, cls=job.cls, fmt=_fmt(job),
            set_type=job.set_type, revised=revised_parts, firm=firm,
        )  # fmt: skip
        carry._untouched(base, revised, set(rec["changed"]), False)  # the lane's part check, on the file filed
    except su.Refused as exc:
        return [Reason(exc.code, None, exc.why[:300])]
    except tg.Held as exc:
        return [Reason(exc.reason, None, exc.why[:300])]
    except ValueError as exc:
        return [Reason("revise_layout_lost", None, str(exc)[:300])]
    fmt = _fmt(job)
    new = su.new_findings(base, revised, job.cls, fmt) if fmt is not None else []
    return [Reason("format_check", None, "the revision brings in: " + "; ".join(new)[:300])] if new else []


def _stage_off(b: tg.Document, rules: list[dict[str, Any]], ask: Ask) -> tuple[list[rules_mod.Value], list[str]]:
    """(where ``revise/rules.py``'s reader puts the rules' words in the
    revision, what it would still write there)."""
    try:
        values, _conflicts = rules_mod.ask_values(rules, b, ask)
    except rules_mod.ValuesRefused as exc:
        raise Held("rule_unchecked", f"the rules could not be read against the revision: {exc}"[:300]) from None
    return values, rules_mod.apply(b, values)[1]


#: The key the base as filed is staged under (``_applied``): read, never held on.
BASE_KEY = "finisher-base"


def _stage(job: Job, md: str, set_type: str, ask: Ask, key: str) -> list[tuple[str, str]]:
    """(response, rule source) for each change the firm-rules stage would make in ``md``."""
    sj = StageJob(data=job.data, firm=job.firm, ask=ask, log=lambda _m: None, request_text="", mode="revise")
    doc = StageDoc(key=key, md=md, doc_type=set_type or job.cls, hint=job.set_type)
    try:
        res = rule_stage.run(sj, doc)
    except DraftingFailed as exc:
        code = str(exc).split(":", 1)[0]
        raise Held(code if code.startswith("rule_") else "rule_unchecked", str(exc)[:300]) from None
    # The stage no longer stops on these (rule keeper R1): it leaves them for a
    # notes line. The finisher writes no notes, so a fault of ours still stops it,
    # under the code it stopped with before.
    defect = next((x.reason for x in res.left if x.reason in left_notes.DEFECTS), None)
    if defect:
        code = "rule_unmet" if defect.startswith("rule_unmet") else "rule_unchecked"
        raise Held(code, f"{defect}: the firm-rules stage could not check {key}"[:300])
    # On the revision only (the base as filed is read for what it already holds,
    # never stopped on, review N3): an objection with no book words stops as it
    # did before R1, and a sentence a firm rule would cut that says more (new).
    # The makers' other reasons left pass, as before R1.
    if key != BASE_KEY:
        missing = [x.item for x in res.left if x.reason == rule_hook.PHRASE_MISSING]
        if missing:
            raise Held(
                "objection_not_in_book",
                f"responses {', '.join(missing)}: a rule asks an objection the book has no words for",
            )
        shared = [x.item for x in res.left if x.reason == left_notes.SHARED]
        if shared:
            raise Held("rule_unmet", f"responses {', '.join(shared)}: a firm rule would cut a sentence that says more")
    return [(x.item, x.source) for x in res.applied]


def _no_model() -> Held:
    return Held("rule_unchecked", "no model call to read the rules against the revision")


def _applied(
    job: Job, docs: tuple[tg.Document, tg.Document], mds: tuple[str, str], rules: list[dict[str, Any]],
    extra: set[str], ask: Ask | None,
) -> list[Reason]:  # fmt: skip
    """The rules in force (the set type's), read against the revision, would
    change nothing; and a response changed only by adding rule words (``extra``)
    is one the rules' reader puts exactly those words in, else ``response_unasked``."""
    a, b = docs
    an, bn = a.by_number(), b.by_number()
    set_type = b.set_type or job.set_type or ""
    if rule_hook.enabled(job.firm, "revise"):
        if ask is None:
            raise _no_model()
        left = [f"{n} ({s})" for n, s in _stage(job, mds[1], set_type, ask, "finisher")]
        # Where the stage writes on the set as filed is where a rule's words belong.
        placed = {n for n, _s in _stage(job, mds[0], set_type, ask, BASE_KEY)} if extra else set()
        ok = extra & placed
    else:
        # As the lane: a rule the firm gave no words for is set aside (``set_run._rules``).
        unit = rules_mod.writable(rules)[0]
        if unit and ask is None:
            raise _no_model()
        values, left = _stage_off(b, unit, ask) if unit and ask is not None else ([], [])
        ok = {
            n
            for n in extra
            if _rule_only(
                a.text_of(an[n]), b.text_of(bn[n]), [w for v in values if v.request == n if (w := _words(v.phrase))]
            )
        }
    why = [
        Reason("response_unasked", None, f"response {n} gained rule words no rule in force puts there")
        for n in sorted(extra - ok)
    ]
    return why + [Reason("rule_not_applied", None, f"a rule in force still applies to {x}") for x in left]


def preflight(base: bytes, job: Job, work: Path) -> Pre:
    """The base read as the lane reads it, the job's rules for its set type,
    and the uncoded-rule stop: ``Held`` (``lane_unread``, ``rules_unread``,
    ``rule_uncoded``) before any model is paid. ``finish.inputs`` runs it at
    pull time; ``finish`` again before the checks (the rules can change)."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / "base.docx").write_bytes(base)
    try:
        md, a = _read(work / "base.docx", work / "read-base", job.set_type)
    except (su.BaseUnproven, tg.ResponsesUnread) as exc:
        raise Held("lane_unread", f"the filed document does not read as the lane reads it: {exc}"[:300]) from None
    set_type = a.set_type or job.set_type or ""
    scoped = _rules(job, set_type or None)
    _uncoded(job, set_type)
    return Pre(work, base, md, a, set_type, scoped)


def check(pre: Pre, revised: bytes, job: Job, ask: Ask | None) -> list[Reason]:
    """The lane's refusals of the revision against the base :func:`preflight`
    read ([] when it passes them all); ``Held`` when no round can make it
    deliverable. Code checks first; the rules' reading (``ask``, paid) only
    when every one passes."""
    work = pre.work
    paths = (work / "base.docx", work / "revised.docx", work)
    paths[1].write_bytes(revised)
    shutil.rmtree(work / "read-revised", ignore_errors=True)
    try:
        new_md, b = _read(paths[1], work / "read-revised", job.set_type)
    except (su.BaseUnproven, tg.ResponsesUnread) as exc:
        return [Reason("lane_unread", None, f"the revision no longer reads as numbered responses: {exc}"[:300])]
    a, phrases = pre.doc, _phrases(pre.rules)
    named, extra, why = _match(job, a, b, phrases)
    why += _kept_rules(a, b, phrases)
    why += _prove(job, paths, (pre.md, new_md), named | extra, _firm_words(job, pre.rules, pre.set_type))
    if why:
        return why
    return _applied(job, (a, b), (pre.md, new_md), pre.rules, extra, ask)


def rehearse(
    base: bytes,
    revised: bytes,
    request: str,
    raw_asks: Any,
    *,
    cls: str = "discovery_response",
    firm: Any = None,
    data: Path | None = None,
) -> dict[str, Any]:
    """The $0 replay's reading (``replay --wrong``): a hand answer key in the
    revise lane's reading shape (``raw_asks``: ``{"items": [...]}``, as
    ``revise/instructions.py``'s model answers) checked by the lane's own
    ``instructions.check`` and made the asks as at pull time (``asks.answered``),
    then the lane's checks on the revision with no model call, so a rule the
    reader would have to read is held ``rule_unchecked``.
    ``named``: the responses the asks name (the rehearsal reverts each).
    ``firm``: the firm's inputs (the book and the format; none, neither is
    checked); ``data``: a job data dir holding its frozen rules (none, no rules)."""
    with tempfile.TemporaryDirectory() as tmp:
        rules: tuple[dict[str, Any], ...] | None = None
        if data is None:
            data, rules = Path(tmp) / "data", ()
            data.mkdir()
        own = asks_mod.own_lines(request)
        job = Job(cls, None, firm or SimpleNamespace(data={}), data, "\n".join(own), (), rules)
        try:
            pre = preflight(base, job, Path(tmp) / "lane")
            book = book_mod.load(firm) if firm is not None else None
            got = asks_mod.answered(raw_asks, request, asks_mod.docs_of(data, pre), book)
            job = replace(job, asks=tuple(got))
            named = sorted(_named(job.asks, list(pre.doc.by_number()))[0] & set(pre.doc.by_number()), key=str)
            why = check(pre, revised, job, None)
        except (Held, asks_mod.Hold) as exc:
            return {"held": exc.code}
    return {"refused": sorted({r.code for r in why}), "named": named} if why else {"accepted": True, "named": named}


__all__ = ["KINDS", "Held", "Job", "Pre", "check", "preflight", "rehearse", "supported"]
