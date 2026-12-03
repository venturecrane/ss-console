"""Write the named units of a document: a change's writer, a first draft's prompt pieces.

WHY (2026-12-02, one path, step 3a). A change asking for an answer written or
rewritten from the matter's records ("fill in No. 7 from the records", "make
No. 3 a plain denial") had no writer: the change lane could only paste stock
sentences, while a first draft was written by ``compose.Drafter`` with the
house style, the firm's rules and the record. This is that writer, on fewer
units. The model returns the words of ONE named unit; code decides everything
else:

* **Which units.** Only the ids the caller names as touched, each with a
  non-blank instruction. An untouched unit is never sent, and its text comes
  back byte for byte.
* **What is writable.** A unit's ``fixed`` head (its label, the restated
  request) is code's: it is shown as context and carried as filed, never
  written. The model returns only the words after it.
* **The same pieces as a first draft.** The system block is
  ``Drafter.compose_system`` (house style, the firm's rules the lane attached,
  skeleton, compose prompt, exemplars), the context is the drafter's own
  (the attorney's request, never a source of facts), and the records are the
  unit's pack in the digest's framing (``response_scope.touched_pack``).
* **The same check.** The free checks a first draft's audit runs before any
  model reads it (``demand/draft.mechanical_checks``: every quotation
  verbatim in the record, no unfilled marker; a strict class's quotation
  tails, ``quote_tail``), the compose refusal (``render.needs_attorney``),
  and no unit's opening written into the words as a line of its own; then,
  only when those pass, the first draft's model audit (``Drafter.audit_system``)
  over the unit's own records.
* **How many calls.** One write and its audit, and at most one repair and its
  audit, per touched unit, each ONE call: an answer that reaches
  ``UNIT_OUTPUT_TOKENS`` is refused, never continued. Then a hold: ``check_failed``. Before any call, a unit with no
  records in scope holds ``unread`` or ``over_cap``
  (``response_scope.hold_reason``) and the writer is not called for it.
* **The price.** Before the first call the run's worst case (every unit not
  already saved written, audited, repaired and audited again, the repair
  carrying a refused answer at its ceiling) is priced as the change lane prices (``revise/run._project``:
  ``FIXED_USD`` plus characters at the firm's rate) and checked through the
  job's own ``limits.check_before_paid`` against what the job has spent. Over
  it, every touched unit holds ``over_cap`` and nothing is spent. A resume
  prices only the calls it has not saved.

What a held unit means for the filed file (nothing filed, one ending for SMD)
is the change job's; this returns the texts and the closed reasons, and keeps
its record in ``units-written-<digest of the asks>.json``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from ..demand import draft as d
from ..demand.summarize import sha
from ..limits import LimitHold, Limits
from . import compose, quote_tail, render, response_scope
from .compose import Drafter
from ..demand.gapaudit import output_max
from .response_cost import OUT_CHARS_PER_TOKEN

UNREAD, OVER_CAP, CHECK_FAILED = response_scope.UNREAD_HOLD, response_scope.OVER_CAP_HOLD, "check_failed"
#: The one hold a change ends in (nothing filed, SMD's desk) has these closed
#: reasons; ``check_failed`` is the fifth, the writer's, routed like the others.
HOLD_REASONS = ("region_change", "structure_change", UNREAD, OVER_CAP, CHECK_FAILED)
#: The reasons this writer can hold a touched unit for.
HOLDS = (UNREAD, OVER_CAP, CHECK_FAILED)
#: Model calls one touched unit may spend: one write and its audit, one
#: repair and its audit.
CALLS_PER_UNIT = 4
#: One unit's answer ceiling. Decided, not measured: the longest hand-drafted
#: special interrogatory set ran 17.8K characters for 22 answers
#: (``response_cost``), so one answer is far under it. Reaching it refuses
#: the answer; it is never continued, so one call is one call.
UNIT_OUTPUT_TOKENS = 16_000
#: A unit's opening shorter than this is not looked for in another unit's
#: words ("Response:" would match everywhere).
HEAD_MIN = 12
#: The findings list's labels beyond the passages it quotes. Decided, not
#: measured: a generous bound on the labels of a refused unit's findings.
FINDINGS_CHARS = 8_000
STAGE = "the change's unit writes"

UNIT_WRITE = (
    "UNIT WRITE. The document is already filed. Only the unit below changes; every other unit stays exactly as "
    "filed and is not shown. Write this unit's words as the attorney's instruction for it asks, every fact from the "
    "record digest. Output only the words that follow the unit's fixed opening, complete, and nothing else: not the "
    "opening, no heading, no other unit, no notes."
)
UNIT_REPAIR = (
    "UNIT REPAIR. The words below were written for this unit and refused by the check for exactly these reasons:\n"
    "{reasons}\n\nOutput the unit's words corrected for these findings, complete, and nothing else: not the "
    "opening, no heading, no other unit, no notes. No new fact; every fact from the record digest."
)
#: The changed answer's audit: the first draft's audit prompt and system block
#: (``Drafter.audit_system``) over the unit's own records, the unit's fixed
#: opening shown as context, its new words under audit.
AUDIT_HEAD = "## SECTION UNDER AUDIT: "
AUDIT_FRAME = "=== CONTEXT, NOT UNDER AUDIT (report no row for it) ===\n"
AUDIT_UNDER = "\n=== THE ANSWER UNDER AUDIT ===\n\n"
AUDIT_UNFINISHED = "the audit of the written answer did not finish"
NO_RECORDS = "THE RECORD DIGEST: none. This instruction is carried out from the unit's own words; add no fact."
CEILING = "the answer reached its length ceiling and was not finished"


@dataclass(frozen=True)
class Part:
    """One unit of the document as it sits now. ``fixed`` is the head of
    ``text`` that code carries byte for byte; the rest is writable."""

    id: str
    text: str
    fixed: str = ""

    def __post_init__(self) -> None:
        if not self.text.startswith(self.fixed):
            raise ValueError(f"unit {self.id!r}: its fixed opening is not the start of its text")

    @property
    def body(self) -> str:
        return self.text[len(self.fixed) :]


@dataclass
class Written:
    """Every unit's text in order (an untouched or held unit's as given), the
    touched units held with their closed reason, and the model calls paid."""

    texts: dict[str, str]
    touched: tuple[str, ...] = ()
    held: dict[str, str] = field(default_factory=dict)
    findings: dict[str, list[str]] = field(default_factory=dict)
    calls: int = 0
    #: The job limit's own words when the price held the run, else "".
    limit: str = ""

    @property
    def written(self) -> list[str]:
        """The touched units whose new words passed the check, in order."""
        return [k for k in self.texts if k in self.touched and k not in self.held]


@dataclass(frozen=True)
class Ask:
    """One touched unit's write: the part, the instruction, its records text."""

    part: Part
    instruction: str
    pack_text: str | None


def _heads(p: Part) -> list[str]:
    """A unit's opening lines: every line of its fixed opening (label, restated
    request, response heading), else its first line."""
    lines = [ln.strip() for ln in (p.fixed or p.text).splitlines() if ln.strip()]
    return lines if p.fixed else lines[:1]


def _has_line(words: str, head: str) -> bool:
    """``head`` opens a line of ``words`` and ends at a boundary: "NO. 3:" on
    a line that goes on with an answer counts, "NO. 1" inside "NO. 12" does not."""
    return re.search(rf"(?m)^[ \t]*{re.escape(head)}(?![0-9A-Za-z])", words) is not None


def check(dr: Drafter, part: Part, words: str, corpus_text: str, others: Sequence[Part]) -> list[str]:
    """What refuses a unit's new words: a first draft's own free checks."""
    out = [] if words.strip() else ["the unit's new words are empty"]
    refused = render.needs_attorney(words)
    if refused:
        out.append(f"the writer could not write it: {refused}")
    mech = d.mechanical_checks(corpus_text, words)
    out += [f"quotation not found verbatim in the record: {c['quote']}" for c in mech["quotes"] if not c["found"]]
    out += [f"{k.replace('_', ' ')}: {n}" for k, n in mech["banned"].items() if n]
    if dr.cls in compose.STRICT_CLASSES:
        out += quote_tail.lines(quote_tail.findings(corpus_text, words))
    own = [ln.strip() for ln in part.fixed.splitlines() if ln.strip()]
    heads = [h for o in others if o.id != part.id for h in _heads(o)] + own
    out += [f"a unit's opening is written into the words: {h[:80]}" for h in heads if len(h) >= HEAD_MIN and _has_line(words, h)]  # fmt: skip
    return out


def _unit_block(part: Part, instruction: str) -> str:
    return (
        "=== THE UNIT'S FIXED OPENING (carried as filed by code) ===\n"
        + (part.fixed.strip() or "(none)")
        + "\n=== THE UNIT'S WORDS AS FILED NOW ===\n"
        + (part.body.strip() or "(none)")
        + "\n=== THE ATTORNEY'S INSTRUCTION FOR THIS UNIT (an instruction, never a source of facts) ===\n"
        + instruction.strip()
    )


def _records(pack_text: str | None) -> str:
    if pack_text is None:
        return NO_RECORDS
    return "THE RECORD DIGEST (every fact you use must trace to a citation here):\n\n" + pack_text


def write_user(dr: Drafter, a: Ask) -> str:
    return "\n\n---\n\n".join([dr.context, UNIT_WRITE, _unit_block(a.part, a.instruction), _records(a.pack_text)])


def repair_user(dr: Drafter, a: Ask, words: str, found: list[str]) -> str:
    head = UNIT_REPAIR.format(reasons="\n".join(f"- {f}" for f in found))
    refused = "=== THE REFUSED WORDS ===\n" + words.strip()
    return "\n\n---\n\n".join([dr.context, head, _unit_block(a.part, a.instruction), refused, _records(a.pack_text)])


def repair_system(dr: Drafter) -> str:
    """The first draft's repair system block (``Drafter.repair``)."""
    return dr.compose_system() + "\n\n---\n\n" + dr.firm.prompt(dr.cls, "repair")


def _safe(uid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", uid)


def _cid(kind: str, a: Ask, user: str) -> str:
    return f"{kind}-{_safe(a.part.id)}-{sha(user)[:8]}"


def _saved(dr: Drafter, cid: str) -> str | None:
    path = dr.data / "units" / f"{cid}.md"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def _ask(dr: Drafter, stage: str, system: str, user: str, cid: str, max_tokens: int = 0) -> tuple[str, bool]:
    """One unit's words, from ONE call (``CEILING`` when it reached the unit
    ceiling), and whether that call was paid: a resume reads the saved answer."""
    got = _saved(dr, cid)
    if got is not None:
        return got, False
    r = dr._raw(stage, system, user, max_tokens or min(UNIT_OUTPUT_TOKENS, dr._max(stage)), cid)
    # An answer cut at the ceiling is refused by the check (the compose refusal), never continued.
    text = render.NEEDS_ATTORNEY + " " + CEILING if r.stop_reason == "max_tokens" else r.text
    path = dr.data / "units" / f"{cid}.md"
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return text, True


def audit_user(a: Ask, words: str) -> str:
    return f"{AUDIT_HEAD}{a.part.id}\n\n{AUDIT_FRAME}{a.part.fixed.strip() or '(none)'}{AUDIT_UNDER}{words.strip()}"


def audit_system(dr: Drafter, a: Ask) -> str:
    return dr.audit_system(a.pack_text if a.pack_text is not None else NO_RECORDS)


def audit_max(dr: Drafter) -> int:
    return output_max(dr.firm.model("audit"), compose.AUDIT_MAX_TOKENS)


def audit_findings(dr: Drafter, text: str) -> list[str]:
    """The audit's finding rows a first draft of this class must clear; an
    audit that did not finish (no closing tally) is a finding itself."""
    if not d.audit_complete("end_turn", text):
        return [AUDIT_UNFINISHED]
    pattern = compose.FINDING if dr.cls in compose.STRICT_CLASSES else _BLOCKING
    return [f"the audit found: {ln.strip()[:400]}" for ln in text.splitlines() if pattern.search(ln)]


_BLOCKING = re.compile(r"\|\s*(" + "|".join((*d.BLOCKING, *compose.EXTRA_VERDICTS)) + r")\s*\|", re.I)


def audit(dr: Drafter, a: Ask, words: str) -> tuple[list[str], bool]:
    """The first draft's model audit of one changed answer, against its own
    records: (findings, whether the call was paid)."""
    user = audit_user(a, words)
    text, paid = _ask(dr, "audit", audit_system(dr, a), user, _cid("audit", a, user), audit_max(dr))
    return audit_findings(dr, text), paid


def place(part: Part, words: str) -> str:
    """The unit's new text: its fixed opening as filed, then the new words in
    the place (and with the spacing) its old words had. A blank answer's
    whitespace, or when it has none its opening's trailing whitespace, is what
    separates the unit from the next: it is kept after the words, and a blank
    line set between them and an opening that lacks one."""
    b, f = part.body, part.fixed
    if not b.strip():
        sep = "" if not f or f.endswith("\n\n") else "\n\n"
        return f + sep + words.strip() + (b or f[len(f.rstrip()) :])
    lead, trail = b[: len(b) - len(b.lstrip())], b[len(b.rstrip()) :]
    return part.fixed + lead + words.strip() + trail


Corpus = str | Mapping[str, str]


def corpus_of(corpus_text: Corpus, unit: str) -> str:
    """The text a unit's words are checked against: one corpus for every unit
    (a first draft), or each unit's own (a change: its pack and the filed document)."""
    return corpus_text if isinstance(corpus_text, str) else corpus_text.get(unit, "")


def _judge(dr: Drafter, a: Ask, words: str, ctx: tuple[str, Sequence[Part]], out: Written) -> list[str]:
    """The free checks, then (only when they pass) the model audit."""
    found = check(dr, a.part, words, ctx[0], ctx[1])
    if found:
        return found
    found, paid = audit(dr, a, words)
    out.calls += paid
    return found


def _one(dr: Drafter, a: Ask, ctx: tuple[Corpus, Sequence[Part]], out: Written) -> None:
    """One touched unit: one write and its audit, at most one repair and its
    audit, then a hold."""
    mine = (corpus_of(ctx[0], a.part.id), ctx[1])
    user = write_user(dr, a)
    words, paid = _ask(dr, "compose", dr.compose_system(), user, _cid("write", a, user))
    out.calls += paid
    found = _judge(dr, a, words, mine, out)
    if found:
        ruser = repair_user(dr, a, words, found)
        words, paid = _ask(dr, "repair", repair_system(dr), ruser, _cid("rewrite", a, ruser))
        out.calls += paid
        found = _judge(dr, a, words, mine, out)
    if found:
        out.held[a.part.id], out.findings[a.part.id] = CHECK_FAILED, found
        return
    out.texts[a.part.id] = place(a.part, words)


def _validate(parts: Sequence[Part], touched: Mapping[str, str], records: Mapping[str, Any]) -> None:
    ids = [p.id for p in parts]
    if len(set(ids)) != len(ids):
        raise ValueError("unit ids repeat")
    unknown = [k for k in touched if k not in ids]
    if unknown:
        raise ValueError(f"touched units the document does not have: {unknown}")
    blank = [k for k, v in touched.items() if not str(v or "").strip()]
    if blank:
        raise ValueError(f"touched units with no instruction: {blank}")
    missing = [k for k in touched if k not in records]
    if missing:
        raise ValueError(f"touched units with no records entry (None when the unit needs none): {missing}")


def _audit_chars(dr: Drafter, a: Ask, words: str | None, ceiling: int) -> int:
    """One audit's characters: its system block, the answer (``words``, or one
    at the ceiling), and its findings at the audit's own output ceiling;
    nothing when that audit is saved."""
    if words is not None and _saved(dr, _cid("audit", a, audit_user(a, words))) is not None:
        return 0
    shown = len(audit_user(a, words)) if words is not None else len(audit_user(a, "")) + ceiling
    return len(audit_system(dr, a)) + shown + int(audit_max(dr) * OUT_CHARS_PER_TOKEN)


def _passes(dr: Drafter, a: Ask, words: str, ctx: tuple[str, Sequence[Part]]) -> list[str] | None:
    """The saved findings of ``words``: [] when they pass, None when their audit is not saved yet."""
    found = check(dr, a.part, words, ctx[0], ctx[1])
    if found:
        return found
    got = _saved(dr, _cid("audit", a, audit_user(a, words)))
    return None if got is None else audit_findings(dr, got)


def _unsaved_chars(dr: Drafter, a: Ask, ctx: tuple[Corpus, Sequence[Part]], ceiling: int) -> int:
    """The characters this unit's unsaved calls may still send: the write and
    its audit, and a repair carrying a refused answer at the ceiling and its
    audit, less every call already saved."""
    mine = (corpus_of(ctx[0], a.part.id), ctx[1])
    user = write_user(dr, a)
    words = _saved(dr, _cid("write", a, user))
    # The refused words at the ceiling, and the findings list: every finding
    # quotes at most a passage of those words with a label (FINDINGS_CHARS).
    repair_worst = len(repair_system(dr)) + len(user) + ceiling + len(UNIT_REPAIR) + ceiling + FINDINGS_CHARS
    repair_worst += _audit_chars(dr, a, None, ceiling)
    if words is None:
        return len(dr.compose_system()) + len(user) + _audit_chars(dr, a, None, ceiling) + repair_worst
    found = _passes(dr, a, words, mine)
    if found is None:  # the write is saved, its audit is not
        return _audit_chars(dr, a, words, ceiling) + repair_worst
    if not found:
        return 0
    ruser = repair_user(dr, a, words, found)
    fixed = _saved(dr, _cid("rewrite", a, ruser))
    if fixed is None:
        return len(repair_system(dr)) + len(ruser) + ceiling + _audit_chars(dr, a, None, ceiling)
    return _audit_chars(dr, a, fixed, ceiling) if _passes(dr, a, fixed, mine) is None else 0


def _price(
    dr: Drafter,
    asks: Sequence[Ask],
    ctx: tuple[Corpus, Sequence[Part]],
    limits: Limits,
    spent: Callable[[], float],
    fixed_usd: float | None,
) -> str:
    """The run's worst case through the job's own limits; "" when it may run,
    else the limit's words. A resume with every call saved costs nothing.
    ``fixed_usd`` None adds the change lane's ``FIXED_USD``; a caller whose own
    ``_project`` already reserved it for this run passes 0.0, so it is counted once."""
    ceiling = int(UNIT_OUTPUT_TOKENS * OUT_CHARS_PER_TOKEN)
    return price_chars(dr.firm.data, sum(_unsaved_chars(dr, a, ctx, ceiling) for a in asks), limits, spent, fixed_usd)


def unsaved(
    dr: Drafter, parts: Sequence[Part], touched: Mapping[str, str], records: Mapping[str, Any], corpus_text: Corpus
) -> int:
    """The characters ``write`` would still send for these units at worst: a
    caller pricing several documents' writes at once (``revise/write_asks.price``)."""
    _validate(parts, touched, records)
    out = Written({p.id: p.text for p in parts}, tuple(touched))
    ceiling = int(UNIT_OUTPUT_TOKENS * OUT_CHARS_PER_TOKEN)
    return sum(_unsaved_chars(dr, a, (corpus_text, parts), ceiling) for a in _asks(dr, parts, touched, records, out))


def price_chars(
    firm_data: Mapping[str, Any], chars: int, limits: Limits, spent: Callable[[], float], fixed_usd: float | None
) -> str:
    """``chars`` of writes through the job's limits: "" when they may be paid, else the limit's words."""
    if not chars:
        return ""
    if fixed_usd is None:
        from .revise.run import FIXED_USD as fixed_usd  # revise/run imports this lane's modules

    rate = float(firm_data["budget"]["usd_per_million_chars"])
    try:
        limits.check_before_paid(projected_usd=fixed_usd + chars / 1_000_000 * rate, spent_usd=spent(), stage=STAGE)
    except LimitHold as exc:
        return str(exc)
    return ""


def _asks(dr: Drafter, parts: Sequence[Part], touched: Mapping[str, str], records: Mapping[str, Any], out: Written) -> list[Ask]:  # fmt: skip
    """The touched units to write, in order; the others held before any call."""
    asks = []
    for p in parts:
        if p.id not in touched:
            continue
        pack = records[p.id]
        a = Ask(p, touched[p.id], None if pack is None else pack.text)
        held = response_scope.hold_reason(pack) if pack is not None else None
        if held is None and len(dr.compose_system()) + len(write_user(dr, a)) > compose.COMPOSE_INPUT_MAX_CHARS:
            held = OVER_CAP
        if held:
            out.held[p.id] = held
        else:
            asks.append(a)
    return asks


def record_name(touched: Mapping[str, str]) -> str:
    """The run's record, keyed by its asks: a second change keeps the first's."""
    return f"units-written-{sha(json.dumps(sorted(touched.items())))[:8]}.json"


def write(
    dr: Drafter,
    parts: Sequence[Part],
    touched: Mapping[str, str],
    records: Mapping[str, response_scope.Pack | None],
    corpus_text: Corpus,
    limits: Limits,
    spent: Callable[[], float] = lambda: 0.0,
    fixed_usd: float | None = None,
) -> Written:
    """``Drafter.write_units``. ``touched``: unit id -> the attorney's
    instruction for it. ``records``: unit id -> its pack, or None when the
    instruction needs no records. ``limits``/``spent``: the job's
    ``limits.Limits`` and its spend so far (``budget.refresh``). ``corpus_text``:
    what the words are checked against, one text or each unit's own. ``fixed_usd``:
    the run's fixed allowance, owned by whoever prices the run first; None adds
    ``revise/run.FIXED_USD`` here, and a change job that reserved it in its own
    ``_project`` passes 0.0."""
    _validate(parts, touched, records)
    out = Written({p.id: p.text for p in parts}, tuple(touched))
    asks = _asks(dr, parts, touched, records, out)
    ctx = (corpus_text, parts)
    out.limit = _price(dr, asks, ctx, limits, spent, fixed_usd)
    if out.limit:
        out.held.update({a.part.id: OVER_CAP for a in asks})
        asks = []
    for a in asks:
        _one(dr, a, ctx, out)
    rec = {"calls": out.calls, "written": out.written, "held": out.held, "findings": out.findings, "limit": out.limit}
    dr._commit(record_name(touched), json.dumps(rec, indent=1))
    return out
