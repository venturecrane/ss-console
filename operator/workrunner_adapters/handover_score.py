"""Piece 0 of the hand-over, scored by code: the check refuses every real wrong revision and accepts every
delivered original (docs/plans/job-runner/workspace-handoff.md, section 7). $0: no paid run.

    python -m workrunner_adapters.handover_score <cases dir> [--pack law_ca] [--read] [--work-dir <dir>]

Run on the firm's ops workspace, where the kept cases are (ops-case-save's folder, ``~/cases``, read as it
is). A case is any folder under the cases dir that holds a ``miss.json`` (ops-case-save's
``<lane>/<job>/``), a ``request.txt``, a ``final.docx`` or a ``wrong*.docx``; its own folders (``job/``,
``examples/``) are not cases. Its ``miss.json`` gives the document kind (``kind``, e.g. ``discovery_set``,
or a revision's kind, its class with a revise suffix or prefix) the shared check is run for. A case with none of the documents below
(ops-triage saves a miss with its codes alone, ``ops-triage`` ``save``) is counted ``no_documents``: never
dropped, and the piece fails until its documents are kept beside it (``case_keep.py``). On the workspace each kept case's missing
documents are read again by the ids it records (``refs.json``; the copies are a cache) before it is scored.
A case whose ``pending.json`` (written by case_keep.py) names what it still waits on (no firm final yet, so no evidence
for a label) is counted ``pending``, by code, and neither scored nor failed. Each case holds:

    request.txt        the firm's request, as it came
    prior.docx         the document the request asked to change, as delivered before it
    final.docx         the document finally delivered (the original the check must ACCEPT)
    wrong*.docx        each real wrong result of the firm's job history (each must be REFUSED)
    label-<name>.json  {"code": ...} for each wrong file, what it was wrong about: a blocking code of the
                       second read's closed list, or the evidence case_keep.py writes it from
                       (``firm_correction`` with the firm's words, ``replaced_by_firm_final``). A wrong
                       result with no label is counted ``unlabelled``, and the piece fails
    check-<name>.json  the second read's verdict on that candidate (``final`` or each ``wrong*`` name)
    examples/          the firm's finished examples for the shared check's format part (optional)

Each candidate is put through the check the hand-over runs before filing: the second read's closed list
(packs/general/handover/second_read.py) and the one shared check (records_contract/filing_check.py, with the
pack's parts, the filing scrub first, as filing runs them). Refused when either blocks. A candidate with no
saved verdict is ``unread``, a miss: with ``--read`` the second read is run for it first, on the workspace's
subscription accounts (the walled agent, $0), and its verdict saved beside it. The read's folders are made
under ``--work-dir`` (default ``~/workrunner/score``, under the root the work runner keeps its jobs in,
``ops-workrunner-run --home``): the walled wrapper takes only folders under ``/home/ops/workrunner/``, so a
folder under the system's temp folder is refused and nothing is read.

A READ THAT JUDGED NOTHING IS ``cannot_read``, never a refusal and never ``left_undone``: code checks the
request has words and each Word file has text before any agent runs; the checker says ``cannot_read`` for an
input it could not open; a check.json with no findings list judged nothing. Each is a miss of the bar.

THE PASS BAR, written before any run: every wrong result refused, every original accepted, none unlabelled,
none unread, none cannot_read, no case without its documents. One line of counts; exit 1 on any miss. Codes and counts only: no name, matter or text.
While a part of the shared check is unmerged (#4508 marks and the scrub), it blocks every candidate, so
originals are refused and the line says ``shared_check=unavailable:<parts>``: piece 0 waits for that merge.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterator

from packs.general.handover import checks as checks_mod
from packs.general.handover import flow, second_read
from records_contract import filing_check

#: A verdict reader: (case folder, candidate stem) -> the second read's check.json, or None when not read.
Reader = Callable[[Path, str], Any]
#: Where the read's folders are made: under the work runner's own root (``ops-workrunner-run --home``),
#: the one the walled wrapper takes (``workrunner-agent`` OPS_WORK). Never the system's temp folder.
WORK_ROOT = Path.home() / "workrunner" / "score"
#: What makes a folder a case (ops-case-save's miss.json, or the scorer's own files).
MARKERS = ("miss.json", "request.txt", "final.docx", "refs.json", "pending.json")
#: A label code writes from the evidence a case holds (case_keep.py): the firm's correction in its own
#: words, or its final replacing the filed result. A case exists because the firm corrected or replaced what
#: was filed, so the filed result is the wrong one; a person checks the score, never writes the label.
EVIDENCE = ("firm_correction", "replaced_by_firm_final")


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
    return code if code in second_read.BLOCKING or code in EVIDENCE else ""


def kind_of(case: Path) -> str:
    """The case's document kind from its miss.json (a revision's kind, "<class>.revise" or "revise_<class>",
    is its document class), or "" when it names none."""
    try:
        kind = json.loads((case / "miss.json").read_text(encoding="utf-8")).get("kind")
    except (OSError, ValueError, AttributeError):
        return ""
    kind = str(kind or "").split(".", 1)[0]
    return kind.removeprefix("revise_")


def _is_case(folder: Path) -> bool:
    return any((folder / m).is_file() for m in MARKERS) or any(folder.glob("wrong*.docx"))


def cases_in(root: Path) -> Iterator[Path]:
    """Every case under ``root``, at any depth (ops-case-save keeps ``<lane>/<job>/``); a case's own
    folders are not searched."""
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink()):
        units = folder / "units"
        if (folder / "miss.json").is_file() and units.is_dir():  # several documents: a case per unit
            yield from sorted(p for p in units.iterdir() if p.is_dir() and not p.is_symlink())
        elif _is_case(folder):
            yield folder
        else:
            yield from cases_in(folder)


def judge(case: Path, candidate: Path, pack: str, read: Reader) -> str:
    """``accepted``, ``refused``, ``cannot_read`` or ``unread`` for one candidate."""
    verdict = read(case, candidate.stem)
    if verdict is None:
        return "unread"
    found = second_read.read(verdict)
    if not found.judged:
        return "cannot_read"
    checks = checks_mod.pack_checks(pack, _examples(case), kind=kind_of(case))
    doc = filing_check.Document(name=candidate.name, data=candidate.read_bytes(), matter="case")
    blocked = filing_check.check([doc], matter="case", handed_files=None, checks=checks)
    return "refused" if found.blocks or blocked else "accepted"


def unavailable(pack: str) -> list[str]:
    checks = checks_mod.pack_checks(pack, [])
    return [p for p in ("format", "marks") if getattr(checks, p) is None]


def pending_of(case: Path) -> dict[str, str]:
    """What the case keeper (case_keep.py) recorded the case is still waiting on: piece -> code."""
    try:
        got = json.loads((case / "pending.json").read_text(encoding="utf-8")).get("pending")
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def score(
    cases: Path, pack: str, read: Reader = _saved, fetch: Callable[[Path], dict[str, str]] | None = None
) -> Counter[str]:
    """The counts. ``fetch`` (case_keep ``keep``, on the workspace) reads a case's missing documents again by
    the ids it records before it is scored, and answers what it is still pending on."""
    counts: Counter[str] = Counter()
    if fetch is not None:
        for miss in sorted(cases.rglob("miss.json")):
            fetch(miss.parent)
    for case in cases_in(cases):
        counts["cases"] += 1
        pending = pending_of(case)
        if pending:  # waiting on a document or a person's read: counted by why, never scored or failed
            counts["pending"] += 1
            for code in sorted(set(pending.values())):
                counts[f"pending_{code}"] += 1
            continue
        final = case / "final.docx"
        wrongs = sorted(case.glob("wrong*.docx"))
        if not final.is_file() and not wrongs:
            counts["no_documents"] += 1
            continue
        if final.is_file():
            counts["originals"] += 1
            counts[f"originals_{judge(case, final, pack, read)}"] += 1
        for wrong in wrongs:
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
        and c["no_documents"] == 0
    )


def line(c: Counter[str], pack: str) -> str:
    keys = ("cases", "no_documents", "wrong", "wrong_refused", "wrong_accepted", "wrong_unread",
            "wrong_cannot_read", "unlabelled", "originals", "originals_accepted", "originals_refused",
            "originals_unread", "originals_cannot_read", "pending")  # fmt: skip
    missing = unavailable(pack)
    shared = f"unavailable:{','.join(missing)}" if missing else "available"
    verdict = "PASS" if passed(c) else "FAIL"
    waits = sorted(k for k in c if k.startswith("pending_"))
    counts = " ".join(f"{k}={c[k]}" for k in (*keys, *waits))
    return f"HANDOVER_SCORE {verdict} {counts} shared_check={shared}"


def _has_text(path: Path) -> bool:
    """A Word file whose body holds at least one run of text (read as bytes: no XML is parsed)."""
    try:
        with zipfile.ZipFile(path) as z:
            return b"<w:t" in z.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return False


def _unreadable(case: Path, stem: str) -> str:
    """The input the second read could not read, or "" when every one reads. Checked by code before any
    agent runs, so a missing input is ``cannot_read``, never judged ``left_undone``."""
    try:
        if not (case / "request.txt").read_text(encoding="utf-8").strip():
            return "request.txt"
    except (OSError, UnicodeDecodeError):
        return "request.txt"
    if not _has_text(case / f"{stem}.docx"):
        return f"{stem}.docx"
    if (case / "prior.docx").exists() and not _has_text(case / "prior.docx"):
        return "prior.docx"
    return ""


def _work_dir(root: Path) -> Path:
    """A fresh folder for one read under ``root``, by its real path (the wrapper refuses a link)."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="read-", dir=os.path.realpath(root)))


def run_read(case: Path, stem: str, *, work_root: Path = WORK_ROOT, worker: Any = None) -> Any:
    """The second read for one candidate, on the walled agent (the workspace's subscription: $0), saved.
    ``cannot_read`` (not saved) when code finds an input that does not read."""
    saved = _saved(case, stem)
    if saved is not None:
        return saved
    bad = _unreadable(case, stem)
    if bad:
        return {"findings": [{"code": second_read.CANNOT_READ, "file": bad, "say": ""}]}
    if worker is None:
        from workrunner_adapters.worker_cli import walled

        worker = walled()
    tmp = _work_dir(work_root)
    try:
        inputs, out = tmp / "inputs", tmp / "out"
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
        reply = worker.run(f"score:{case.name}:{stem}", task)
        found = out / "check.json"
        if not reply.ok or not found.is_file():
            return None
        (case / f"check-{stem}.json").write_bytes(found.read_bytes())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _saved(case, stem)


def _fetcher() -> Callable[[Path], dict[str, str]] | None:
    """On the firm's workspace, the case keeper on its own seat (case_keep.py); elsewhere nothing is read."""
    from workrunner_adapters import case_keep

    seat = case_keep.workspace_seat()
    return None if seat is None else partial(case_keep.keep, seat=seat)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_score")
    ap.add_argument("cases")
    ap.add_argument("--pack", default="law_ca")
    ap.add_argument("--read", action="store_true", help="run the second read where no verdict is saved ($0)")
    ap.add_argument("--work-dir", default=str(WORK_ROOT), help="where the read's folders are made")
    a = ap.parse_args(argv)
    cases = Path(a.cases)
    if not cases.is_dir():
        print("HANDOVER_SCORE FAIL no_cases_dir")
        return 2
    read: Reader = partial(run_read, work_root=Path(a.work_dir)) if a.read else _saved
    counts = score(cases, a.pack, read, _fetcher())
    print(line(counts, a.pack))
    return 0 if passed(counts) else 1


if __name__ == "__main__":
    sys.exit(main())
