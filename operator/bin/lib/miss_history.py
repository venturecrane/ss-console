"""``miss-collect.py --history``: the collector over SAVED history, the test
that can kill the design (learning from misses, "The $0 proof").

Runs in the client's ops workspace over a saved copy of the seat's ledger
(``audit.db``, opened read-only) and the hand census's request rows. No seat
access and no model call. Prints signatures, census ids and counts only.

THE QUESTION IT ANSWERS. The cause is the signature (``miss_signature``), so the
design holds only if the signatures code derives keep apart the causes a person
found by hand. The key is the per-request hand key (``--key``: the GAP-SHAPES
verified rows, one ``{"row": <census id>, "causes": ["c05", ...]}`` per line).

Each census request becomes its misses: the misses of the tasks it names, the
request-level misses that carry its ``request_ref``, and the stop the census
recorded when the ledger shows none with that code. A request with none at all
is one ``unrecorded`` miss: counted, never dropped (it is the request-level
coded ending the seat owes).

For each hand cause: a signature is the cause's OWN when every request that
carries it has that cause in its key. The cause is SEPARATED when every one of
its requests carries an own signature, PARTIAL when some do, SHARED when none
do (the line names the causes it shares with), UNSEEN when its requests carry
nothing but ``unrecorded``. A shared signature whose code covers more than one
cause prints as ``SPLIT``: the stopping site must emit a sub-code.

A signature that is no cause's own (no hand cause is on every request that
carries it) and whose code covers several causes prints as ``SPLIT``. One that
IS some cause's own is not split, even when its requests carry other causes
too (a request is counted under every cause that hit it).

A signature the registry does not know (its code is listed for no kind of work, or the
classifier answered ``new``) prints as ``NEW``: its own line, never folded into
a known one.

THE BARS: no request dropped; at least 12 of the 23 census causes SEPARATED,
else the design comes back.

THE SELF-CHECKS make the check able to fail: three invented requests with
invented signatures must each come out SEPARATED, two invented requests that
differ only by sub-code must come out SEPARATED with their subs and SHARED
without them, and an invented code the registry does not list must print NEW.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

from bin.lib import miss_derive as md
from bin.lib import miss_signature as ms
from bin.lib import work_health as wh

#: The census row's keys, by role (the workspace's census rows.jsonl, named
#: 2026-12-02). ``--field role=key`` overrides one. ``first_stop`` is a
#: ``{"stage", "code"}`` dict or a ``stage/code`` string. The census carries no
#: mail request ref today, so request-level ledger rows join only through
#: ``--field request=<key>`` when a census names one.
FIELDS = {"id": "row_id", "jobs": "job_ids", "kind": "kind", "stop": "first_stop", "request": "request_ref",
          "hand": "hand_causes", "action": "person_action"}  # fmt: skip
CENSUS_CAUSES = tuple(f"c{n:02d}" for n in range(1, 24))
#: The census's own first_stop codes for a request whose ledger shows no task
#: ending (2026-12-02 history run): no task made at intake, intake recorded no
#: stop, the Operator asked the sender back. No kind of work writes them; the registry
#: lists them under drafting, and a test reads this tuple.
#: The hand census's own first_stop codes for a request the ledger shows no task
#: ending for: no task was made at intake, intake recorded no stop, the Operator
#: asked the sender back. No kind of work writes them, so they are known only in a
#: history run (:func:`with_census`), never in the hourly registry, where a live
#: reason reading "none" is a new cause (review r38 P3).
CENSUS_STOP_CODES = ("no_task_created", "no_job_created", "none", "asked_back")  # the second: its old name


def with_census(reg: ms.Registry) -> ms.Registry:
    """The registry a history run judges with: the live one plus the census's codes."""
    codes = dict(reg.codes)
    codes["drafting"] = codes.get("drafting", frozenset()) | frozenset(CENSUS_STOP_CODES)
    return replace(reg, codes=codes)


DESIGN_FLOOR = 12


@dataclass
class Request:
    id: str
    tasks: list[str]
    kind: str = ""
    stop: str = ""  # "stage/code" or "code", as the census recorded it
    request: str = ""
    hand: set[str] = field(default_factory=set)
    missing: bool = False  # named by the key, absent from the census
    actions: set[str] = field(default_factory=set)  # the census's person_action codes
    hand_done: bool = False


def read_ledger(path: Path) -> list[dict]:
    """The saved ledger's rows: a sqlite copy (opened read-only) or a JSON list."""
    if path.suffix == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict)]
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        got = [dict(r) for r in conn.execute("SELECT id, ts, action_type, matter_ref, metadata FROM audit_log")]
    finally:
        conn.close()
    return got


def _as_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [v for v in value.replace(",", " ").split() if v]
    if isinstance(value, list):
        return [str(v) for v in value if isinstance(v, (str, int))]
    return []


def _stop(value: object) -> str:
    if isinstance(value, dict):
        return f"{value.get('stage') or ''}/{value.get('code') or ''}"
    return str(value or "")


def read_census(path: Path, fields: dict[str, str]) -> list[Request]:
    out: list[Request] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rid = row.get(fields["id"])
        if isinstance(rid, (str, int)):
            out.append(Request(str(rid), _as_list(row.get(fields["jobs"])), ms.clean("kind", row.get(fields["kind"])),
                               _stop(row.get(fields["stop"])), md.ref(row.get(fields["request"])),
                               set(_as_list(row.get(fields["hand"]))),
                               actions=set(_as_list(row.get(fields["action"])))))  # fmt: skip
    return out


def read_key(path: Path, requests: list[Request]) -> list[Request]:
    """The requests the key names, with its causes (the key wins). A census row
    the key leaves out (another kind of request) is out of the proof; a key row
    the census lacks is counted as dropped, never skipped."""
    by_id = {r.id: r for r in requests}
    out: list[Request] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            req = by_id.get(str(row.get("row"))) or Request(str(row.get("row")), [], missing=True)
            req.hand = set(_as_list(row.get("causes")))
            out.append(req)
    return out


def _census_stop(req: Request) -> Optional[ms.Miss]:
    stage, _, code = req.stop.rpartition("/")
    code = ms.clean("code", wh.reason_token(code) or "")
    if not code:
        return None
    return ms.Miss("drafting", req.kind or "drafting", "stop", md.stage_token(stage), code, request=req.id)


def adopt_kinds(requests: list[Request], task_kinds: dict[str, str]) -> None:
    """A request's kind from its task's own SUBMITTED row (document class,
    ``.revise``) where the ledger has one: the census label is coarser."""
    for r in requests:
        found = next((task_kinds[j] for j in r.tasks if task_kinds.get(j)), "")
        r.kind = found or r.kind


def mark_hand_done(requests: list[Request], actions: set[str]) -> int:
    """Requests whose census person_action names a hand finish (``--hand-action``)."""
    n = 0
    for r in requests:
        r.hand_done = bool(actions & r.actions)
        n += r.hand_done
    return n


def request_misses(
    req: Request, by_task: dict[str, list[ms.Miss]], by_ref: dict[str, list[ms.Miss]], census_always: bool = False
) -> list[ms.Miss]:
    out = [m for j in req.tasks for m in by_task.get(j, [])] + list(by_ref.get(req.request, []) if req.request else [])
    extra = _census_stop(req) if req.stop else None
    if extra is not None and (census_always or not any(m.code == extra.code for m in out)):
        out.append(extra)
    stop = next((m for m in out if m.event in ("stop", "held", "refused")), None)
    if req.hand_done and stop is not None and not any(m.event == "helped" for m in out):
        out.append(ms.Miss(stop.work_kind, stop.kind, "helped", stop.stage, stop.code, stop.sub, stop.task, req.id,
                           by="census"))  # fmt: skip
    return out or [ms.Miss("drafting", req.kind or "drafting", "unrecorded", request=req.id)]


def signatures(
    requests: list[Request], misses: list[ms.Miss], census_always: bool = False
) -> dict[str, dict[str, ms.Miss]]:
    """request id -> {slug: one miss of that signature}."""
    by_task: dict[str, list[ms.Miss]] = {}
    by_ref: dict[str, list[ms.Miss]] = {}
    for m in misses:
        if m.task:
            by_task.setdefault(m.task, []).append(m)
        elif m.request:
            by_ref.setdefault(m.request, []).append(m)
    return {r.id: {m.slug: m for m in request_misses(r, by_task, by_ref, census_always)} for r in requests}


#: Events that say how a request ended, never why: a person finishing it
#: ("helped") follows a cause and copies its stop, so it can never tell one cause
#: from another, and counting it let a hand finish take a signature from another
#: cause (2026-12-02, MISS-PROOF-2). Printed, never counted toward separation.
NOT_A_CAUSE = frozenset({"unrecorded", "helped"})


@dataclass
class Verdict:
    cause: str
    hand: int
    own: int  # requests carrying an own signature
    verdict: str
    shares: list[str]


def judge(requests: list[Request], sigs: dict[str, dict[str, ms.Miss]]) -> tuple[list[Verdict], dict[str, set[str]]]:
    """Each hand cause's verdict, and slug -> the hand causes of the requests carrying it."""
    carriers: dict[str, set[str]] = {}
    for r in requests:
        for slug in sigs[r.id]:
            carriers.setdefault(slug, set()).update(r.hand or {"-"})
    causes = sorted({c for r in requests for c in r.hand} | set(CENSUS_CAUSES))
    out: list[Verdict] = []
    for c in causes:
        mine = [r for r in requests if c in r.hand]
        recorded = [r for r in mine if any(m.event not in NOT_A_CAUSE for m in sigs[r.id].values())]
        own = sum(1 for r in mine if any(_all_have(requests, sigs, s, c) for s, m in sigs[r.id].items()
                                         if m.event not in NOT_A_CAUSE))  # fmt: skip
        shares = sorted({o for r in mine for s in sigs[r.id] for o in carriers[s]} - {c, "-"})
        if not mine:
            v = "not-in-key"
        elif not recorded:
            v = "UNSEEN"
        elif own == len(mine):
            v = "SEPARATED"
        else:
            v = "PARTIAL" if own else "SHARED"
        out.append(Verdict(c, len(mine), own, v, shares))
    return out, carriers


def own_slugs(requests: list[Request], sigs: dict[str, dict[str, ms.Miss]], r: Request, cause: str) -> list[str]:
    """The signatures on ``r`` that are ``cause``'s own (every request carrying one has the cause)."""
    return sorted(
        s for s, m in sigs[r.id].items() if m.event not in NOT_A_CAUSE and _all_have(requests, sigs, s, cause)
    )


def _all_have(requests: list[Request], sigs: dict[str, dict[str, ms.Miss]], slug: str, cause: str) -> bool:
    return all(cause in r.hand for r in requests if slug in sigs[r.id])


def report(requests: list[Request], misses: list[ms.Miss], reg: ms.Registry) -> tuple[list[str], bool]:
    sigs = signatures(requests, misses)
    verdicts, carriers = judge(requests, sigs)
    dropped = sum(1 for r in requests if r.missing or not sigs.get(r.id))
    lines = [f"REQUESTS read={len(requests)} sorted={len(requests) - dropped} dropped={dropped}"]
    count: dict[str, int] = {}
    sample: dict[str, ms.Miss] = {}
    for per in sigs.values():
        for slug, m in per.items():
            count[slug] = count.get(slug, 0) + 1
            sample[slug] = m
    for slug, n in sorted(count.items(), key=lambda t: (-t[1], t[0])):
        lines.append(f"SIG {slug} requests={n} hand={','.join(sorted(carriers[slug] - {'-'})) or '-'}")
    for v in verdicts:
        tail = f" with {','.join(v.shares)}" if v.verdict in ("SHARED", "PARTIAL") and v.shares else ""
        lines.append(f"CAUSE {v.cause} hand={v.hand} own={v.own} {v.verdict}{tail}")
    lines += split_lines(requests, sigs, count, carriers, sample, reg)
    lines += new_lines(count, sample, reg)
    unrec = sum(1 for per in sigs.values() if all(m.event == "unrecorded" for m in per.values()))
    lines.append(f"UNRECORDED requests={unrec}")
    separated = sum(1 for v in verdicts if v.verdict == "SEPARATED" and v.cause in CENSUS_CAUSES)
    lines.append(
        f"BAR diagnostic causes separated {separated}/{len(CENSUS_CAUSES)} (census and inferred inputs; not the bar)"
    )
    lines.append(f"BAR none dropped {'PASS' if dropped == 0 else 'FAIL'}")
    return lines, dropped == 0


def live_bar(requests: list[Request], live: list[ms.Miss]) -> tuple[str, bool]:
    """The design bar, on what the hourly collector itself has: the ledger's
    misses as the deriver reads them, with no census stop, no census or
    file-inferred hand finish and no classifier sub (2026-12-02, review r30:
    a bar measured on inputs the seat never has proves nothing about the seat).
    The census still names which tasks make a request and the key its causes:
    that is the answer the bar is scored against, never an input."""
    reqs = [replace(r, stop="", hand_done=False) for r in requests]
    verdicts, _ = judge(reqs, signatures(reqs, live))
    separated = sum(1 for v in verdicts if v.verdict == "SEPARATED" and v.cause in CENSUS_CAUSES)
    ok = separated >= DESIGN_FLOOR
    verdict = "PASS" if ok else "DESIGN COMES BACK"
    return f"BAR live-equivalent causes separated {separated}/{len(CENSUS_CAUSES)} {verdict}", ok


def split_lines(
    requests: list[Request],
    sigs: dict[str, dict[str, ms.Miss]],
    count: dict[str, int],
    carriers: dict[str, set[str]],
    sample: dict[str, ms.Miss],
    reg: ms.Registry,
) -> list[str]:
    """A signature no cause owns that covers several causes: SPLIT, with what would split it."""
    out: list[str] = []
    for slug in sorted(count):
        hands = carriers[slug] - {"-"}
        m = sample[slug]
        if len(hands) < 2 or m.event in NOT_A_CAUSE or m.sub:
            continue
        if any(_all_have(requests, sigs, slug, c) for c in hands):
            continue
        how = "emit its registered sub-codes" if m.code in reg.sub_codes else "no sub-codes registered yet"
        out.append(f"SPLIT {slug} causes={','.join(sorted(hands))} code={m.code}: {how}")
    return out


def new_lines(count: dict[str, int], sample: dict[str, ms.Miss], reg: ms.Registry) -> list[str]:
    """Every signature the registry does not know, each on its own line, then the total."""
    new = sorted(s for s, m in sample.items() if m.event != "unrecorded" and not reg.known(m.work_kind, m.code, m.sub))
    out = [f"NEW {slug} requests={count[slug]}" for slug in new]
    return out + [f"NEW causes={len(new)} requests={sum(count[s] for s in new)}"]


def derived_lines(misses: list[ms.Miss], codes: tuple[str, ...]) -> list[str]:
    """For each split code: how many of its misses carry a sub, and which subs."""
    out = []
    for code in codes:
        mine = [m for m in misses if m.code == code]
        subs: dict[str, int] = {}
        for m in mine:
            if m.sub:
                subs[m.sub] = subs.get(m.sub, 0) + 1
        got = " ".join(f"{k}={v}" for k, v in sorted(subs.items())) or "-"
        out.append(f"DERIVED {code} with_sub={sum(subs.values())}/{len(mine)} {got}")
    return out


def _plant(n: int, code: str, sub: str, cause: str) -> tuple[Request, ms.Miss]:
    task = f"PLANT{n:021d}"
    m = ms.Miss("drafting", "planted", "stop", "planted", code, sub, task=task, request=f"plant-{n}")
    return Request(f"plant-{n}", [task], "planted", hand={cause}), m


def self_check(requests: list[Request], misses: list[ms.Miss], reg: ms.Registry) -> tuple[list[str], bool]:
    """The two falsifiers, on invented requests beside the real ones."""
    plants = [_plant(i, f"planted_{x}", "", f"p{i}") for i, x in ((1, "a"), (2, "b"), (3, "c"))]
    reqs = requests + [r for r, _ in plants]
    verdicts, _ = judge(reqs, signatures(reqs, misses + [m for _, m in plants]))
    got = {v.cause: v.verdict for v in verdicts}
    ok_plant = all(got.get(f"p{i}") == "SEPARATED" for i in (1, 2, 3))
    lines = [f"SELFCHECK planted 3 invented signatures: {sum(got.get(f'p{i}') == 'SEPARATED' for i in (1, 2, 3))}/3 "
             f"separated {'PASS' if ok_plant else 'FAIL'}"]  # fmt: skip
    split = [_plant(4, "planted_split", "one", "p4"), _plant(5, "planted_split", "two", "p5")]
    with_sub = {v.cause: v.verdict for v in judge(requests + [r for r, _ in split],
                signatures(requests + [r for r, _ in split], misses + [m for _, m in split]))[0]}  # fmt: skip
    for _, m in split:
        m.sub = ""
    without = {v.cause: v.verdict for v in judge(requests + [r for r, _ in split],
               signatures(requests + [r for r, _ in split], misses + [m for _, m in split]))[0]}  # fmt: skip
    ok_split = (
        with_sub.get("p4") == with_sub.get("p5") == "SEPARATED" and without.get("p4") == without.get("p5") == "SHARED"
    )
    lines.append(f"SELFCHECK one code, two subs: with subs {with_sub.get('p4')}/{with_sub.get('p5')}, without "
                 f"{without.get('p4')}/{without.get('p5')} {'PASS' if ok_split else 'FAIL'}")  # fmt: skip
    req6, m6 = _plant(6, "planted_unknown", "", "p6")
    got6, _ = report(requests + [req6], misses + [m6], reg)
    ok_new = f"NEW {m6.slug} requests=1" in got6
    lines.append(f"SELFCHECK an unlisted code prints NEW {'PASS' if ok_new else 'FAIL'}")
    return lines, ok_plant and ok_split and ok_new


__all__ = [
    "CENSUS_STOP_CODES",
    "with_census",
    "FIELDS",
    "Request",
    "adopt_kinds",
    "derived_lines",
    "judge",
    "mark_hand_done",
    "new_lines",
    "own_slugs",
    "read_census",
    "read_key",
    "read_ledger",
    "report",
    "self_check",
    "signatures",
]
