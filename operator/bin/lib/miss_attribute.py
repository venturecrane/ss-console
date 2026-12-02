"""``miss-collect.py --history --attribute``: which collector change moved
each hand cause (2026-12-02).

WHY. The second history run on the 2026-12-02 collector separated 10 causes
where the first separated 13. A sub-code only ever splits a signature, and a
split never takes a request's own signature away (its parts are carried by a
subset of the same requests), so the loss is in the changes that MERGE: the
reason-code rule (a ``refused: `` or ``proof run: `` prefix is stripped, an
article reads ``uncoded``, a trailing ``.`` or ``-`` is cut, the token stops at
48), the owed-refusal code (the refusal code inside the detail, not the
detail's leading document class), a request's kind taken from its job, and the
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


VARIANTS = (
    Variant("before", md.Rules(code_before, refused_lead_word=True), adopt_kinds=False),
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
) -> Run:
    """One variant over the same rows and census; ``extra`` adds the hand finishes."""
    reqs = copy.deepcopy(requests)
    d = md.Deriver(reg, v.rules).feed(rows)
    misses = d.misses()
    if v.adopt_kinds:
        mh.adopt_kinds(reqs, {j.job_id: j.kind for j in d.jobs.values()})
    sigs = mh.signatures(reqs, misses + extra(d, misses), v.census_always)
    verdicts, _ = mh.judge(reqs, sigs)
    return Run(reqs, sigs, {x.cause: x for x in verdicts})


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


def attribute(
    reg: ms.Registry,
    rows: list[dict],
    requests: list[mh.Request],
    extra: Callable[[md.Deriver, list[ms.Miss]], list[ms.Miss]],
) -> list[str]:
    runs = {v.name: run(v, reg, rows, requests, extra) for v in VARIANTS}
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
    return lines + lost_lines(runs["before"], runs["now"])


__all__ = ["VARIANTS", "Variant", "attribute", "code_before", "lost_lines", "run"]
