"""``miss-collect.py --history --attribute``: which collector change moved
each hand cause (2026-12-02).

WHY. The second history run on the 2026-12-02 collector separated 10 causes
where the first separated 13. A sub-code only ever splits a signature, and a
split never takes a request's own signature away (its parts are carried by a
subset of the same requests), so the loss is in the changes that MERGE: the
reason-code rule (a ``refused: `` or ``proof run: `` prefix is stripped, an
article reads ``uncoded``, a trailing ``.`` or ``-`` is cut, the token stops at
48), the owed-refusal code (the refusal code inside the detail, not the
detail's leading document class), a request's kind taken from its task, and the
census stop dropped when a ledger miss already has its code.

WHAT IT PRINTS. The same history derived the way the collector did before
(``before``), the way it does now (``now``), and with each change alone
reverted, each as a separated count. Then, for every request of a hand cause
that had an own signature before and has none now, one ``LOST`` line: the
census row id, the signature it owned before, the signatures it carries now
and the other causes each of those is carried by. Codes, kinds, stages and
census ids only; no reason text.

A cause owning several of its own signatures is separated: a request counts
when ANY signature on it is its cause's own (``miss_history.judge``).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Callable

from bin.lib import miss_derive as md
from bin.lib import miss_history as mh
from bin.lib import miss_signature as ms
from bin.lib import miss_subs as subs
from bin.lib import work_health as wh


def code_before(reason: Any) -> str:
    """The reason-code rule the collector used before 2026-12-02."""
    return wh.reason_token(str(reason or "")) or ""


def _prefix_kept(reason: Any) -> str:
    text = str(reason or "").strip().lower()
    return subs.reason_code(f"x{text}")[1:] if text.startswith(subs._PREFIXES) else subs.reason_code(reason)


def _articles_kept(reason: Any) -> str:
    code = subs.reason_code(reason)
    head = (wh.reason_token(str(reason or "")) or "").rstrip(".-")
    return head if code == "uncoded" and head in subs._ARTICLES else code


@dataclass(frozen=True)
class Variant:
    name: str
    rules: md.Rules = field(default_factory=md.Rules)
    adopt_kinds: bool = True
    census_always: bool = False
    #: the "helped" misses added for hand finishes (--hand-action, --files): new since proof 1
    hand_finishes: bool = True


VARIANTS = (
    Variant("before", md.Rules(code_before, refused_lead_word=True), adopt_kinds=False),
    # The collector of the first history run (5dc48e565): ``before`` with no hand
    # finishes, which it did not add. A helped miss copies its stop's kind of work, kind,
    # stage, code and sub, so it can land on a helped signature another cause
    # owned (a ledger hand delivery) and take that ownership away.
    Variant(
        "proof_1_collector", md.Rules(code_before, refused_lead_word=True), adopt_kinds=False, hand_finishes=False
    ),  # fmt: skip
    Variant("now_but_no_hand_finishes", hand_finishes=False),
    Variant("now"),
    Variant("now_but_old_code_rule", md.Rules(code_before)),
    Variant("now_but_prefix_kept", md.Rules(_prefix_kept)),
    Variant("now_but_articles_kept", md.Rules(_articles_kept)),
    Variant("now_but_old_refused_code", md.Rules(refused_lead_word=True)),
    Variant("now_but_census_kinds", adopt_kinds=False),
    Variant("now_but_census_stop_always", census_always=True),
    # A fix not adopted: measured here so one run says what it would buy.
    Variant("proposed_refused_event", md.Rules(refused_event=True)),
)


@dataclass
class Run:
    requests: list[mh.Request]
    sigs: dict[str, dict[str, ms.Miss]]
    verdicts: dict[str, mh.Verdict]


def run(
    v: Variant,
    reg: ms.Registry,
    rows: list[dict],
    requests: list[mh.Request],
    extra: Callable[[md.Deriver, list[ms.Miss]], list[ms.Miss]],
    workspace_keys: frozenset[str] = frozenset(),
) -> Run:
    """One variant over the same rows and census; ``extra`` adds the hand finishes."""
    reqs = copy.deepcopy(requests)
    d = md.Deriver(reg, v.rules, workspace_keys).feed(rows)
    misses = d.misses()
    if not v.hand_finishes:
        extra = _no_extra
        for q in reqs:
            q.hand_done = False
    if v.adopt_kinds:
        mh.adopt_kinds(reqs, {j.task_id: j.kind for j in d.tasks.values()})
    sigs = mh.signatures(reqs, misses + extra(d, misses), v.census_always)
    verdicts, _ = mh.judge(reqs, sigs)
    return Run(reqs, sigs, {x.cause: x for x in verdicts})


def _no_extra(d: md.Deriver, misses: list[ms.Miss]) -> list[ms.Miss]:
    return []


def _separated(r: Run) -> int:
    return sum(1 for c, x in r.verdicts.items() if x.verdict == "SEPARATED" and c in mh.CENSUS_CAUSES)


def _carriers(r: Run, slug: str, cause: str) -> str:
    others = sorted({c for q in r.requests if slug in r.sigs[q.id] for c in q.hand} - {cause})
    return ",".join(others) or "-"


def lost_lines(before: Run, now: Run) -> list[str]:
    """Every request that owned a signature of its cause before and owns none now."""
    out: list[str] = []
    by_id = {q.id: q for q in now.requests}
    for q in before.requests:
        nq = by_id.get(q.id)
        if nq is None:
            continue
        for cause in sorted(q.hand):
            was = mh.own_slugs(before.requests, before.sigs, q, cause)
            if not was or mh.own_slugs(now.requests, now.sigs, nq, cause):
                continue
            carried = " ".join(f"{s}[{_carriers(now, s, cause)}]" for s in sorted(now.sigs[nq.id]))
            out.append(f"LOST {cause} row={q.id} owned_before={was[0]} now={carried or '-'}")
    return out


def census_stop_lines(now: Run, kept: Run) -> list[str]:
    """Each request a census stop separates only when it is kept: the census
    signature, the ledger's signatures of the same code, and which recorded
    fields differ. The census stop is the hand census's ``first_stop``; the
    live collector has no census, so a separation it alone gives is the proof's,
    never the seat's, until the ledger records what differs."""
    out: list[str] = []
    by_id = {q.id: q for q in now.requests}
    for q in kept.requests:
        stop = mh._census_stop(q) if q.stop else None
        nq = by_id.get(q.id)
        if stop is None or nq is None or stop.slug in now.sigs[nq.id]:
            continue
        for cause in sorted(q.hand):
            if mh.own_slugs(now.requests, now.sigs, nq, cause):
                continue
            if stop.slug not in mh.own_slugs(kept.requests, kept.sigs, q, cause):
                continue
            same = [m for m in now.sigs[nq.id].values() if m.code == stop.code]
            differs = sorted({f for m in same for f in ms.SIG_FIELDS if getattr(m, f) != getattr(stop, f)})
            ledger = " ".join(sorted(m.slug for m in same)) or "-"
            out.append(
                f"CENSUSSTOP {cause} row={q.id} census={stop.slug} ledger={ledger} differs={','.join(differs) or '-'}"
            )
    return out


def attribute(
    reg: ms.Registry,
    rows: list[dict],
    requests: list[mh.Request],
    extra: Callable[[md.Deriver, list[ms.Miss]], list[ms.Miss]],
    workspace_keys: frozenset[str] = frozenset(),
) -> list[str]:
    runs = {v.name: run(v, reg, rows, requests, extra, workspace_keys) for v in VARIANTS}
    now = _separated(runs["now"])
    lines = [f"ATTRIBUTE {name} separated={_separated(r)} vs_now={_separated(r) - now:+d}" for name, r in runs.items()]
    moved = sorted(
        c
        for c in mh.CENSUS_CAUSES
        if c in runs["now"].verdicts
        and (runs["before"].verdicts[c].verdict == "SEPARATED") != (runs["now"].verdicts[c].verdict == "SEPARATED")
    )
    for c in moved:
        b, n = runs["before"].verdicts[c], runs["now"].verdicts[c]
        lines.append(f"MOVED {c} before={b.verdict} own={b.own}/{b.hand} now={n.verdict} own={n.own}/{n.hand}")
    lines += census_stop_lines(runs["now"], runs["now_but_census_stop_always"])
    return lines + lost_lines(runs["before"], runs["now"])


__all__ = ["VARIANTS", "Variant", "attribute", "census_stop_lines", "code_before", "lost_lines", "run"]
