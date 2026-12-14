"""The two reads behind a formatting revision (design of #4619, mirroring #4611's "two reads that must agree").

Only a revision request with a formatting word (named.py ``_FORMATTING``) is read here, inside the revise path's
draft step (flow.py ``draft``), before anything else is paid for. Read A (``format:a``, briefs/format_a_v1.txt)
asks first what formatting is asked, then what else; read B (``format:b``, briefs/format_b_v1.txt) asks first every
change to the words, then the formatting. Each is a separate text run, blind to the other, given only the
request's words (``request.txt``) and the set types of the delivered documents named in its brief: never a
document's text. Each leaves ``format_read.json``; code checks both (format_decided.py ``settle``). A read whose
file is missing, malformed or quotes words the request does not hold is run once more under its own key
(``format:a:again``, ``format:b:again``). No third read: a disagreement holds the request as the revise path always
has, which costs only the reads.

Model: the law pack's one table (documents/models.toml), the tier of #4611's read B. Ceiling: $0.10 a read, $0.40
for a revision at most (both reads run again). Not measured: the expected spend is a projection of a few cents a
read (text only, a short brief, a JSON answer).

The runs are ordinary work runs: the runner records each by its call key, and a replay (the readiness sweep)
serves a job's own saved reads; a job from before these reads has none, and holds as it always did.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import models
from packs.law_ca.documents.revise import format_decided
from workrunner.api import Ctx

A, B = "format:a", "format:b"
AGAIN = ":again"
#: Each read's ceiling (micros), by its call key.
CEILINGS = {A: 100_000, B: 100_000}
OUT = "format_read.json"
RUN_TIMEOUT_S = 600
BRIEFS = {A: "format_a_v1.txt", B: "format_b_v1.txt"}
BRIEF_DIR = Path(__file__).resolve().parent / "briefs"


def _brief(key: str, set_types: tuple[str, ...]) -> str:
    listed = " | ".join(f'"{s}"' for s in set_types) or "none"
    return (BRIEF_DIR / BRIEFS[key]).read_text(encoding="utf-8").replace("{set_types}", listed)


def _run(ctx: Ctx, key: str, request: str, set_types: tuple[str, ...]) -> Any:
    """One read's answer (format_read.json as parsed), or None when the run left no usable file."""
    base = key.removesuffix(AGAIN)
    reads = [common.ref(dict(ctx.keep("request.txt", request.encode("utf-8"))), "request.txt")]
    reply = ctx.work(key, _brief(base, set_types), reads=reads, timeout_s=RUN_TIMEOUT_S,
                     max_cost_micros=CEILINGS[base], model=models.of(base))  # fmt: skip
    if not reply.get("ok"):
        return None
    return common.json_out(ctx, reply, OUT)


def decide(ctx: Ctx, request: str, set_types: tuple[str, ...]) -> format_decided.Decision:
    """Whether ``request`` asks for formatting and nothing else, from two reads code checks (format_decided.py);
    a read that fails a check of its own is run once more."""
    got = [_run(ctx, A, request, set_types), _run(ctx, B, request, set_types)]
    decided = format_decided.settle(got, request, set_types)
    if decided.again:
        for i in decided.again:
            got[i] = _run(ctx, (A, B)[i] + AGAIN, request, set_types)
        decided = format_decided.settle(got, request, set_types)
    return decided


__all__ = ["A", "B", "CEILINGS", "OUT", "decide"]
