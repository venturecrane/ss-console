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

* the read (``set_units.read_base``): both read as the same numbered
  responses, proven to write back element for element; a base the lane
  cannot read is held (``lane_unread``), a revision it cannot read refused;
* the rule stop (``rules_uncoded.before_spend``): a set carrying a firm rule
  no code applies yet is held ``rule_uncoded``, as the lane holds it; a seat
  whose rules are on and a job that never froze them is held
  ``rules_unread``;
* the request match (``instructions.py``'s code half): every response number
  the email's own lines name sits inside a quoted ask
  (``instructions.uncovered``); every number an edited ask names is changed,
  and no ask that names a number is declared as needing no change
  (``ask_partly_done``); a response changes only when an ask names it or the
  change only adds the firm's rule words (``response_unasked``);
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
  values. That reader is a paid call on the firm's audit model; it runs only
  after every code check passed.
"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable

from ... import firm_wording
from .. import rules_uncoded
from ..outcome import DraftingFailed
from ..paper import carry, target as tg
from ..revise import instructions as ins_mod, numbers as num, rules as rules_mod, set_units as su
from ..rulebook import book as book_mod, hook as rule_hook, stage as rule_stage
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
    frozen rules), the email's own words and the asks the agent quoted."""

    cls: str
    set_type: str | None
    firm: Any
    data: Path
    request: str
    edited: tuple[str, ...]
    declared: tuple[str, ...] = ()


def supported(kind: str) -> bool:
    return kind in KINDS


def _read(path: Path, work: Path, set_type: str | None) -> tuple[str, tg.Document]:
    work.mkdir(parents=True, exist_ok=True)
    return su.read_base(path, work, set_type)


def _rules(job: Job) -> list[dict[str, Any]]:
    """The job's frozen rules; held when the seat's rules are on and this job froze none."""
    if firm_wording.record(job.data) is None:
        if firm_wording.switched_on():
            raise Held("rules_unread", "the firm's rules were never read for this job; SMD finishes it")
        return []
    return firm_wording.frozen(job.data)


def _uncoded(job: Job, set_type: str) -> None:
    planned = SimpleNamespace(data=job.data, firm=job.firm, units=lambda: [SimpleNamespace(variant=set_type)])
    try:
        rules_uncoded.before_spend(planned)
    except DraftingFailed as exc:
        raise Held("rule_uncoded", str(exc)[:300]) from None


def _named(quotes: Iterable[str], numbers: list[str]) -> set[str]:
    """The response numbers the quotes name, a series ``N.*`` as each N.k the document has."""
    out: set[str] = set()
    for q in quotes:
        for n in num.numbers_in(q):
            out |= {x for x in numbers if x.startswith(n[:-1])} if n.endswith(".*") else {n}
    return out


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
    return [w for r in rules for p in rules_mod.phrases(r) if (w := _words(p))]


def _match(job: Job, a: tg.Document, b: tg.Document, phrases: list[list[str]]) -> tuple[set[str], list[Reason]]:
    """(the responses a change may touch, the request-match refusals)."""
    an, bn = a.by_number(), b.by_number()
    changed = {n for n in an if n in bn and tg.plain(a.text_of(an[n])) != tg.plain(b.text_of(bn[n]))}
    why = [Reason("ask_uncovered", None, x) for x in ins_mod.uncovered(job.request, [*job.edited, *job.declared])]
    named = _named(job.edited, list(an))
    for n in sorted(named - set(an), key=str):
        why.append(Reason("ask_not_in_document", None, f"an edited ask names response {n}, which this document lacks"))
    named &= set(an)
    for q in job.declared:
        if _named([q], list(an)):
            why.append(Reason("ask_partly_done", None, f"an ask naming responses is declared unchanged: {q[:120]!r}"))
    for n in sorted(named - changed):
        why.append(Reason("ask_partly_done", None, f"response {n} is named by an edited ask and did not change"))
    allowed = named | {n for n in changed if _rule_only(a.text_of(an[n]), b.text_of(bn[n]), phrases)}
    for n in sorted(changed - allowed):
        why.append(Reason("response_unasked", None, f"response {n} changed and no ask names it"))
    return allowed, why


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


def _stage_off(b: tg.Document, rules: list[dict[str, Any]], ask: Ask) -> list[str]:
    """What ``revise/rules.py`` would still write into the revision."""
    try:
        values, _conflicts = rules_mod.ask_values(rules, b, ask)
    except rules_mod.ValuesRefused as exc:
        raise Held("rule_unchecked", f"the rules could not be read against the revision: {exc}"[:300]) from None
    return rules_mod.apply(b, values)[1]


def _stage_on(job: Job, new_md: str, set_type: str, ask: Ask) -> list[str]:
    """What the firm-rules stage would still make in the revision."""
    sj = StageJob(data=job.data, firm=job.firm, ask=ask, log=lambda _m: None, request_text="", mode="revise")
    doc = StageDoc(key="finisher", md=new_md, doc_type=set_type or job.cls, hint=job.set_type)
    try:
        res = rule_stage.run(sj, doc)
    except DraftingFailed as exc:
        code = str(exc).split(":", 1)[0]
        raise Held(code if code.startswith("rule_") else "rule_unchecked", str(exc)[:300]) from None
    missing = [x.item for x in res.left if x.reason == rule_hook.PHRASE_MISSING]
    if missing:
        raise Held(
            "objection_not_in_book",
            f"responses {', '.join(missing)}: a rule asks an objection the book has no words for",
        )
    return [f"{x.item} ({x.source})" for x in res.applied]


def _applied(job: Job, b: tg.Document, new_md: str, rules: list[dict[str, Any]], ask: Ask | None) -> list[Reason]:
    """The rules in force, read against the revision, would change nothing."""
    set_type = b.set_type or job.set_type or ""
    if rule_hook.enabled(job.firm, "revise"):
        if ask is None:
            raise Held("rule_unchecked", "no model call to read the rules against the revision")
        left = _stage_on(job, new_md, set_type, ask)
    else:
        unit = firm_wording.covering(rules, job.cls, job.set_type or b.set_type or None)
        if not unit:
            return []
        if ask is None:
            raise Held("rule_unchecked", "no model call to read the rules against the revision")
        left = _stage_off(b, unit, ask)
    return [Reason("rule_not_applied", None, f"a rule in force still applies to {x}") for x in left]


def check(base: bytes, revised: bytes, job: Job, work: Path, ask: Ask | None) -> list[Reason]:
    """The lane's refusals of the revision ([] when it passes them all);
    ``Held`` when no round can make it deliverable. Code checks first; the
    rules' reading (``ask``, paid) only when every one passes."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    paths = (work / "base.docx", work / "revised.docx", work)
    paths[0].write_bytes(base)
    paths[1].write_bytes(revised)
    try:
        base_md, a = _read(paths[0], work / "read-base", job.set_type)
    except (su.BaseUnproven, tg.ResponsesUnread) as exc:
        raise Held("lane_unread", f"the filed document does not read as the lane reads it: {exc}"[:300]) from None
    try:
        new_md, b = _read(paths[1], work / "read-revised", job.set_type)
    except (su.BaseUnproven, tg.ResponsesUnread) as exc:
        return [Reason("lane_unread", None, f"the revision no longer reads as numbered responses: {exc}"[:300])]
    set_type = a.set_type or job.set_type or ""
    rules = _rules(job)
    _uncoded(job, set_type)
    phrases = _phrases(rules)
    allowed, why = _match(job, a, b, phrases)
    why += _kept_rules(a, b, phrases)
    why += _prove(job, paths, (base_md, new_md), allowed, _firm_words(job, rules, set_type))
    if why:
        return why
    return _applied(job, b, new_md, rules, ask)


def rehearse(
    base: bytes,
    revised: bytes,
    request: str,
    *,
    cls: str = "discovery_response",
    firm: Any = None,
    data: Path | None = None,
) -> dict[str, Any]:
    """The $0 replay's reading (``replay --wrong``): the lane's checks on a
    revision with every own line of the email taken as an edited ask and no
    model call, so a rule the reader would have to read is ``rule_unchecked``.
    ``firm``: the firm's inputs (the book and the format; none, neither is
    checked); ``data``: a job data dir holding its frozen rules (none, no rules)."""
    with tempfile.TemporaryDirectory() as tmp:
        if data is None:
            data = Path(tmp) / "data"
            data.mkdir()
            (data / firm_wording.FILE).write_text('{"kind": "%s", "rules": []}' % cls, encoding="utf-8")
        own = asks_mod.own_lines(request)
        job = Job(cls, None, firm or SimpleNamespace(data={}), data, "\n".join(own), tuple(own))
        try:
            why = check(base, revised, job, Path(tmp) / "lane", None)
        except Held as exc:
            return {"held": exc.code}
    return {"refused": sorted({r.code for r in why})} if why else {"accepted": True}


__all__ = ["KINDS", "Held", "Job", "check", "rehearse", "supported"]
