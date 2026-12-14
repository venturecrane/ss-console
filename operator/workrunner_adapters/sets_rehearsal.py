"""Recorded reads scored against the answer keys, through the seat's own code, at $0 (two-read design of #4611).

    python -m workrunner_adapters.sets_rehearsal --reads <dir> [--a opus --b sonnet]

The reads are recorded once, not bought per run: an agent on a named model follows the brief (work_order/briefs/
sets_v1.txt, reply_v1.txt) on each invented case's inputs, blind to the key and to the other model, and its file
is kept under ``<dir>/<model>/<sets|replies>/<case>.json``. This module replays them through the real decision
(documents/sets_decided.py ``settle``; documents/reply_read.py ``decide_reads``) and scores the result against the
keys in packs/law_ca/tests/fixtures (sets_phrasings.json, reply_phrasings.json). Read A is the first model's
recording, read B the second's. Only two recordings exist per case, so a disagreement is counted as the firm's
question (no third read to settle it): the score is the worst a real job would do.

Codes only are printed: one JSON line of counts. The same counts are what tests/test_recorded_reads pins, and
which model is B is decided by them (the cheapest model whose recordings pass).

``ReplayWorker`` serves the same recordings to the real runner as its agent runs (a $0 rehearsal on the seat's
code path): each run's call key picks the recorded file, written to the run's out folder; never metered.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from workrunner.ports.worker import WorkerReply

FIXTURES = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "tests" / "fixtures"
READS = FIXTURES / "sets_reads"


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _parties(case: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**p, "roles": [p["role"]] if isinstance(p.get("role"), dict) else list(p.get("roles") or [])}
            for p in case["parties"]]  # fmt: skip


def score_sets(reads: Path, a: str, b: str) -> dict[str, int]:
    """The request cases and the answer cases, each through two recorded reads: wrong (a settled table that is not
    the key), questions on clear requests (needless), holds after a clear answer, recordings missing."""
    from packs.law_ca.documents import sets_decided as sd

    cases = json.loads((FIXTURES / "sets_phrasings.json").read_text(encoding="utf-8"))["cases"]
    out = {"requests": 0, "answers": 0, "right": 0, "wrong": 0, "needless_questions": 0, "holds_after_answer": 0,
           "missing": 0}  # fmt: skip
    for c in cases:
        parties, defaults = _parties(c), tuple(c["defaults"])
        one = [_load(reads / m / "sets" / f"{c['id']}-r1.json") for m in (a, b)]
        if any(r is None for r in one):
            out["missing"] += 1
            continue
        first = sd.settle(one, c["words"], parties, defaults)
        if not c.get("answer"):
            out["requests"] += 1
            out[_score(first, c, "needless_questions")] += 1
            continue
        out["answers"] += 1
        two = [_load(reads / m / "sets" / f"{c['id']}-r2.json") for m in (a, b)]
        if any(r is None for r in two):
            out["missing"] += 1
            continue
        frozen, opened = sd.restored(sd.stored(first))
        then = sd.settle(two, (c["words"], c["answer"]), parties, defaults, frozen, opened)
        out[_score(then, c, "holds_after_answer")] += 1
    return out


def _score(decision: Any, case: dict[str, Any], unsettled: str) -> str:
    """Which count a decision adds to: ``right``; ``wrong`` (a settled table that is not the key, or one settled
    where the key says the firm must be asked, ``ASK``, or held, ``HOLD``); or ``unsettled`` (the question or a
    hold where the key settles it)."""
    key = case.get("key")
    if key in ("ASK", "HOLD"):
        return "wrong" if decision.settled else "right"
    if not decision.settled:
        return unsettled
    return "right" if _made(decision) == _key(case) else "wrong"


def _made(decision: Any) -> set[tuple[str, str]]:
    return {(str(pid), str(st)) for pid, st in decision.made}


def _key(case: dict[str, Any]) -> set[tuple[str, str]]:
    return {(str(k[0]), str(k[1])) for k in case.get("key") or []}


def score_replies(reads: Path, a: str, b: str) -> dict[str, int]:
    """Each reply through two recorded reads: wrong routes (a route or new cells not the key's; the question is no
    wrong route), the firm's questions, recordings missing."""
    from packs.law_ca.documents import propounded, reply_read as rr

    doc = json.loads((FIXTURES / "reply_phrasings.json").read_text(encoding="utf-8"))
    out = {"replies": 0, "wrong_routes": 0, "questions": 0, "missing": 0}
    filed = {"word_only": propounded.WORD_SETS, "with_form": propounded.SETS}
    party = {"id": "p1", "name_as_printed": doc["party"], "role": "driver", "roles": ["driver"]}
    for c in doc["cases"]:
        got = [_load(reads / m / "replies" / f"{c['id']}.json") for m in (a, b)]
        if any(r is None for r in got):
            out["missing"] += 1
            continue
        out["replies"] += 1
        delivered = tuple({"name": f"Plaintiff's {propounded.NAMES[st].title()}, Set One - {doc['party']}.docx",
                           "set_type": st, "party": "p1"} for st in filed[c["delivery"]])  # fmt: skip
        decided = rr.decide_reads(got[::-1], c["reply"], rr.Facts(delivered, (party,)), propounded.default_sets(False))
        route = decided.get("route") or rr.UNCLEAR  # two recordings only: a disagreement asks
        if decided.get("tiebreak"):
            made = any(isinstance(r, dict) and any(x.get("state") == "made" for x in r.get("cells") or []) for r in got)
            route = rr.UNCLEAR if made else rr.REVISION
        if route == rr.UNCLEAR:
            out["questions"] += 1
            continue
        cells = sorted((x["set"], x["outcome"]) for x in decided.get("cells") or [])
        want = sorted((x["set"], x["outcome"]) for x in c["cells"] or []) if c["cells"] is not None else None
        if route != c["route"] or (route in (rr.NEW, rr.BOTH) and (decided.get("cells") is None) != (want is None)):
            out["wrong_routes"] += 1
        elif want is not None and route in (rr.NEW, rr.BOTH) and cells != want:
            out["wrong_routes"] += 1
    return out


class ReplayWorker:
    """The Worker port of a $0 rehearsal on recorded reads: each agent run's call key (the runner's idem key holds
    it: workrunner/core/spend.py ``call_idem_key``) picks ``<dir>/<call key, ':' as '_'>/``, whose files are
    written to the run's out folder. A key with no recording leaves no file (the step's own checks then hold)."""

    metered = False

    def __init__(self, recorded: Path) -> None:
        self.recorded = recorded

    @staticmethod
    def call_key(idem_key: str) -> str:
        parts = idem_key.split(":")
        return ":".join(parts[3:-1]) if len(parts) > 4 else ""

    def run(self, idem_key: str, task: dict[str, Any]) -> WorkerReply:
        folder = self.recorded / self.call_key(idem_key).replace(":", "_")
        if not folder.is_dir():
            return WorkerReply(True, [], {}, 0, None)
        out, files = Path(task["out_dir"]), []
        import hashlib

        for src in sorted(p for p in folder.iterdir() if p.is_file()):
            data = src.read_bytes()
            (out / src.name).write_bytes(data)
            files.append({"name": src.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        return WorkerReply(True, files, {}, 0, None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--reads", type=Path, default=READS)
    ap.add_argument("--a", default="opus")
    ap.add_argument("--b", default="sonnet")
    args = ap.parse_args(argv)
    print(json.dumps({"sets": score_sets(args.reads, args.a, args.b), "replies": score_replies(args.reads, args.a, args.b)},
                     sort_keys=True))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
