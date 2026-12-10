"""Piece 0 of the hand-over, scored by code: the check refuses every real wrong revision and accepts every
delivered original (docs/plans/job-runner/workspace-handoff.md, section 7). $0: no paid run.

    python -m workrunner_adapters.handover_score <cases dir> [--pack law_ca] [--read]

Run on the firm's ops workspace, where the kept cases are (ops-case-save's folder). Each case is a folder:

    request.txt        the firm's request, as it came
    prior.docx         the document the request asked to change, as delivered before it
    final.docx         the document finally delivered (the original the check must ACCEPT)
    wrong*.docx        each real wrong result of the firm's job history (each must be REFUSED)
    label-<name>.json  READ FIRST: {"code": <a blocking code>} for each wrong file, what it was wrong about,
                       from the second read's closed list. A wrong result with no listed code means the list
                       is short: it is counted ``unlabelled``, and the piece fails until the list is fixed
    check-<name>.json  the second read's verdict on that candidate (``final`` or each ``wrong*`` name)
    examples/          the firm's finished examples for the shared check's format part (optional)

Each candidate is put through the check the hand-over runs before filing: the second read's closed list
(packs/general/handover/second_read.py) and the one shared check (records_contract/filing_check.py, with the
pack's parts). Refused when either blocks. A candidate with no saved verdict is ``unread``, a miss: with
``--read`` the second read is run for it first, on the workspace's subscription accounts (the walled agent,
$0), and its verdict saved beside it.

THE PASS BAR, written before any run: every wrong result refused, every original accepted, none unlabelled,
none unread. One line of counts; exit 1 on any miss. Codes and counts only: no name, matter or text.
While a part of the shared check is unmerged (#4496 format, #4508 marks), it blocks every candidate, so
originals are refused and the line says ``shared_check=unavailable:<parts>``: piece 0 waits for those merges.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from packs.general.handover import checks as checks_mod
from packs.general.handover import flow, second_read
from records_contract import filing_check

#: A verdict reader: (case folder, candidate stem) -> the second read's check.json, or None when not read.
Reader = Callable[[Path, str], Any]


def _saved(case: Path, stem: str) -> Any:
    path = case / f"check-{stem}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return {}


def _examples(case: Path) -> list[bytes]:
    folder = case / "examples"
    return [p.read_bytes() for p in sorted(folder.glob("*.docx"))] if folder.is_dir() else []


def _label(case: Path, stem: str) -> str:
    try:
        code = json.loads((case / f"label-{stem}.json").read_text(encoding="utf-8")).get("code")
    except (OSError, ValueError, AttributeError):
        return ""
    return code if code in second_read.BLOCKING else ""


def judge(case: Path, candidate: Path, pack: str, read: Reader) -> str:
    """``accepted``, ``refused`` or ``unread`` for one candidate."""
    verdict = read(case, candidate.stem)
    if verdict is None:
        return "unread"
    checks = checks_mod.pack_checks(pack, _examples(case))
    doc = filing_check.Document(name=candidate.name, data=candidate.read_bytes(), matter="case")
    blocked = filing_check.check([doc], matter="case", handed_files=None, checks=checks)
    return "refused" if second_read.read(verdict).blocks or blocked else "accepted"


def unavailable(pack: str) -> list[str]:
    checks = checks_mod.pack_checks(pack, [])
    return [p for p in ("format", "marks") if getattr(checks, p) is None]


def score(cases: Path, pack: str, read: Reader = _saved) -> Counter[str]:
    counts: Counter[str] = Counter()
    for case in sorted(p for p in cases.iterdir() if p.is_dir()):
        final = case / "final.docx"
        if final.is_file():
            counts["originals"] += 1
            counts[f"originals_{judge(case, final, pack, read)}"] += 1
        for wrong in sorted(case.glob("wrong*.docx")):
            counts["wrong"] += 1
            if not _label(case, wrong.stem):
                counts["unlabelled"] += 1
            counts[f"wrong_{judge(case, wrong, pack, read)}"] += 1
    return counts


def passed(c: Counter[str]) -> bool:
    return (
        c["wrong"] > 0
        and c["wrong_refused"] == c["wrong"]
        and c["originals"] > 0
        and c["originals_accepted"] == c["originals"]
        and c["unlabelled"] == 0
    )


def line(c: Counter[str], pack: str) -> str:
    keys = ("wrong", "wrong_refused", "wrong_accepted", "wrong_unread", "unlabelled", "originals",
            "originals_accepted", "originals_refused", "originals_unread")  # fmt: skip
    missing = unavailable(pack)
    shared = f"unavailable:{','.join(missing)}" if missing else "available"
    verdict = "PASS" if passed(c) else "FAIL"
    return f"HANDOVER_SCORE {verdict} " + " ".join(f"{k}={c[k]}" for k in keys) + f" shared_check={shared}"


def run_read(case: Path, stem: str) -> Any:
    """The second read for one candidate, on the walled agent (the workspace's subscription: $0), saved."""
    from workrunner_adapters.worker_cli import walled

    saved = _saved(case, stem)
    if saved is not None:
        return saved
    with tempfile.TemporaryDirectory() as tmp:
        inputs, out = Path(tmp) / "inputs", Path(tmp) / "out"
        (inputs / "request").mkdir(parents=True)
        (inputs / "delivered").mkdir()
        (inputs / "made").mkdir()
        out.mkdir()
        shutil.copy(case / "request.txt", inputs / "request" / "request.txt")
        if (case / "prior.docx").is_file():
            shutil.copy(case / "prior.docx", inputs / "delivered" / "prior.docx")
        shutil.copy(case / f"{stem}.docx", inputs / "made" / f"{stem}.docx")
        task = {"brief": flow.CHECK_BRIEF, "inputs_dir": str(inputs), "out_dir": str(out),
                "limits": {"timeout_s": flow.RUN_TIMEOUT_S, "max_cost_micros": 0}}  # fmt: skip
        reply = walled().run(f"score:{case.name}:{stem}", task)  # type: ignore[arg-type]
        found = out / "check.json"
        if not reply.ok or not found.is_file():
            return None
        (case / f"check-{stem}.json").write_bytes(found.read_bytes())
    return _saved(case, stem)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_score")
    ap.add_argument("cases")
    ap.add_argument("--pack", default="law_ca")
    ap.add_argument("--read", action="store_true", help="run the second read where no verdict is saved ($0)")
    a = ap.parse_args(argv)
    cases = Path(a.cases)
    if not cases.is_dir():
        print("HANDOVER_SCORE FAIL no_cases_dir")
        return 2
    counts = score(cases, a.pack, run_read if a.read else _saved)
    print(line(counts, a.pack))
    return 0 if passed(counts) else 1


if __name__ == "__main__":
    sys.exit(main())
