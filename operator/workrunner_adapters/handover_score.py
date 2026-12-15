"""Piece 0 of the hand-over, scored by code: the check refuses every real wrong revision and accepts every
delivered original (docs/plans/job-runner/workspace-handoff.md, section 7). $0: no paid run (``--read`` is
refused wherever it would be one).

    python -m workrunner_adapters.handover_score <cases dir> [--pack law_ca] [--read] [--work-dir <dir>]

Run on the firm's ops workspace, where the kept cases are (ops-case-save's folder, ``~/cases``, read as it
is). A case is any folder under the cases dir that holds a ``miss.json`` (ops-case-save's
``<lane>/<job>/``), a ``request.txt``, a ``final.docx`` or a ``wrong*.docx``; its own folders (``job/``,
``examples/``) are not cases. Its ``miss.json`` gives the document class (``kind``: the seat's class,
``discovery_response``, or a revision's, ``discovery_response.revise``). The shared check is given that class
as the live hand-over gives it (flow.checks_for, the one function both run). A case whose class no pack kind
does (seat_job.KIND_OF and the pack's kind folders: no ``miss.json``, or the lane's name in place of a class)
is ``unreplayable: no_kind``, never checked with no class at all. A case with none of the documents below
(ops-triage saves a miss with its codes alone, ``ops-triage`` ``save``) is counted ``no_documents``: never
dropped, and the piece fails until its documents are kept beside it. Each case holds:

    miss.json          its document kind, as ops-case-save writes it
    request.txt        the firm's request, as it came, with thread.txt and hold.txt (flow.REQUEST_FILES),
                       beside it or in request/ as the live read lays them out
    prior.docx         a revision's document, as delivered before it (or delivered/); a case that is not a
                       revision gives the reader none, as the live hand-over gives none
    matter/, rules.txt the matter's files and the firm's rules, which the second read judges against
    base/, examples/   the firm's base and examples (examples/ also feeds the shared check's format part)
    final.docx         the document finally delivered (the original the check must ACCEPT)
    wrong*.docx        each real wrong result of the firm's job history (each must be REFUSED)
    label-<name>.json  READ FIRST: {"code": <a blocking code>} for each wrong file, what it was wrong about,
                       from the second read's closed list. A wrong result with no listed code means the list
                       is short: it is counted ``unlabelled``, and the piece fails until the list is fixed
    check-<name>.json  the second read's verdict on that candidate (``final`` or each ``wrong*`` name)

Each candidate is put through the check the hand-over runs before filing: the second read's closed list
(packs/general/handover/second_read.py) and the one shared check (records_contract/filing_check.py, with the
pack's parts, the filing scrub first, as filing runs them). Each verdict is counted on its own
(``<role>_code_*``, ``<role>_reader_*``), and a candidate is refused when either blocks: code's verdict is
never held back for want of a reader's. The second read is given exactly what the live one gets: every read
of the hand-over's flow (flow.READS) the case keeps, laid out under the live name (flow.AS), and the
candidate under flow.MADE. A case missing a read the brief judges against (flow.CHECK_JUDGES), a file of
the request read, or a revision's delivered document, is ``unreplayable: no_<read>`` for the reader, and a verdict saved for it is
not counted: a reader never runs on a partial folder. A candidate with no
saved verdict is ``unread``, a miss: with ``--read`` the second read is run for it first, on the walled agent,
and its verdict saved beside it. ``--read`` IS A MODEL RUN: on a client workspace the walled agent runs on the
firm's own metered key (ops-machine/bin/workrunner-agent, since 2026-12-11), so there ``--read`` is refused
before any case is read (paid_guard.py); the $0 way is the second read done by hand on the subscription and
saved as ``check-<name>.json``, then scored without ``--read``. The read's folders are made
under ``--work-dir`` (default ``~/workrunner/score``, under the root the work runner keeps its jobs in,
``ops-workrunner-run --home``): the walled wrapper takes only folders under ``/home/ops/workrunner/``, so a
folder under the system's temp folder is refused and nothing is read.

A READ THAT JUDGED NOTHING IS ``cannot_read``, never a refusal and never ``left_undone``: code checks the
request has words and each Word file has text before any agent runs; the checker says ``cannot_read`` for an
input it could not open; a check.json with no findings list judged nothing. Each is a miss of the bar.

THE PASS BAR, written before any run: every wrong result refused, every original accepted by both, every
candidate judged by the reader (none unread, cannot_read or unreplayable), none unlabelled, no case without
its documents. One ``HANDOVER_CASE <lane>/<job> unreplayable:<reasons>`` line per case that cannot be
replayed, then one line of counts; exit 1 on any miss. Codes, job ids and counts only: no name, matter or text.
The shared check is filing's own (packs/general/handover/checks.py: the scrub, the marks and the pack's format
check). A pack that supplies no part blocks every candidate, so its originals are refused and the line says
``shared_check=unavailable:<parts>``; for the law pack it says ``shared_check=available``.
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
from workrunner_adapters.paid_guard import refuse_on_client_key
from workrunner_adapters.seat_job import KIND_OF, PACK_KINDS

#: A verdict reader: (case folder, candidate stem) -> the second read's check.json, or None when not read.
Reader = Callable[[Path, str], Any]
#: Where the read's folders are made: under the work runner's own root (``ops-workrunner-run --home``),
#: the one the walled wrapper takes (``workrunner-agent`` OPS_WORK). Never the system's temp folder.
WORK_ROOT = Path.home() / "workrunner" / "score"
#: The $0 way to a missing verdict, named when ``--read`` is refused on a client key.
READ_INSTEAD = (
    "the second read done by hand on the subscription (a hand-work session), saved as check-<name>.json, "
    "then scored without --read"
)
#: What makes a folder a case (ops-case-save's miss.json, or the scorer's own files).
MARKERS = ("miss.json", "request.txt", "final.docx")
#: A revision's delivered document, as a case keeps it in place of a delivered/ folder.
PRIOR = "prior.docx"


def _saved(case: Path, stem: str) -> Any:
    path = case / f"check-{stem}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return {}


def _label(case: Path, stem: str) -> str:
    try:
        code = json.loads((case / f"label-{stem}.json").read_text(encoding="utf-8")).get("code")
    except (OSError, ValueError, AttributeError):
        return ""
    return code if code in second_read.BLOCKING else ""


def _named_kind(case: Path) -> str:
    try:
        kind = json.loads((case / "miss.json").read_text(encoding="utf-8")).get("kind")
    except (OSError, ValueError, AttributeError):
        return ""
    return kind if isinstance(kind, str) else ""


def is_revision(case: Path) -> bool:
    kind = _named_kind(case)
    return kind.endswith(".revise") or kind.startswith("revise_")


def library_class(case: Path) -> str:
    """The seat's document class, as the live hand-over row names it (handover_job ``library_class``): the
    miss.json kind without a revision's mark."""
    return _named_kind(case).removesuffix(".revise").removeprefix("revise_")


def kind_of(case: Path) -> str:
    """The pack's kind that does the case's document class (the seat job's own table, seat_job.KIND_OF), or ""
    when it names none the pack holds: no miss.json, the lane's own name in place of a class. Read only to
    tell whether a case can be replayed; the check itself is given the class as live gives it."""
    kind = KIND_OF.get(library_class(case), library_class(case))
    held = {p.name for p in PACK_KINDS.iterdir() if p.is_dir()} if PACK_KINDS.is_dir() else set()
    return kind if kind in held else ""


def _request_files(case: Path) -> dict[str, Path]:
    """The request read's files (flow.REQUEST_FILES) the case keeps: in its request/ folder, or beside it."""
    folder = case / flow.AS["request"]
    at = folder if folder.is_dir() else case
    return {n: at / n for n in flow.REQUEST_FILES if (at / n).is_file()}


def _kept(case: Path, source: str) -> Path | None:
    """Where the case keeps one of the live read's inputs, under the live name (flow.AS). The request is kept
    as its files (``_request_files``); a revision's delivered document may be kept as ``prior.docx``, and a
    case that is not a revision has none: the live hand-over lays out delivered/ only for a revision."""
    if source == "request":
        files = _request_files(case)
        return files[flow.REQUEST_FILES[0]].parent if flow.REQUEST_FILES[0] in files else None
    if source == "delivered" and not is_revision(case):
        return None
    at = case / flow.AS[source]
    if at.exists():
        return at
    prior = case / PRIOR
    return prior if source == "delivered" and prior.is_file() else None


def read_gaps(case: Path) -> list[str]:
    """Why the second read cannot be replayed on the case as the live one runs: each read the brief judges
    against that the case does not keep, each file of the request read, and a revision's delivered document."""
    need = [*flow.CHECK_JUDGES, *(["delivered"] if is_revision(case) else [])]
    gaps = [f"no_{s}" for s in need if _kept(case, s) is None]
    if "no_request" not in gaps:
        have = _request_files(case)
        gaps += [f"no_request_{Path(n).stem}" for n in flow.REQUEST_FILES if n not in have]
    return gaps


def _is_case(folder: Path) -> bool:
    return any((folder / m).is_file() for m in MARKERS) or any(folder.glob("wrong*.docx"))


def cases_in(root: Path) -> Iterator[Path]:
    """Every case under ``root``, at any depth (ops-case-save keeps ``<lane>/<job>/``); a case's own
    folders are not searched."""
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink()):
        if _is_case(folder):
            yield folder
        else:
            yield from cases_in(folder)


def code_verdict(case: Path, candidate: Path, pack: str) -> str:
    """The one shared check's verdict, as filing runs it for the case's kind: ``refused`` or ``accepted``."""
    checks = flow.checks_for(pack, _kept(case, "examples"), library_class(case))
    doc = filing_check.Document(name=candidate.name, data=candidate.read_bytes(), matter="case")
    blocked = filing_check.check([doc], matter="case", handed_files=None, checks=checks)
    return "refused" if blocked else "accepted"


def reader_verdict(case: Path, stem: str, read: Reader) -> str:
    """The second read's verdict: ``refused``, ``accepted``, ``cannot_read`` or ``unread``."""
    verdict = read(case, stem)
    if verdict is None:
        return "unread"
    found = second_read.read(verdict)
    if not found.judged:
        return "cannot_read"
    return "refused" if found.blocks else "accepted"


def both(code: str, reader: str) -> str:
    """One candidate's ending: refused when either refuses; else what kept either from accepting."""
    if "refused" in (code, reader):
        return "refused"
    return next((v for v in (code, reader) if v != "accepted"), "accepted")


def judge(case: Path, candidate: Path, pack: str, read: Reader) -> tuple[str, str]:
    """(code's verdict, the reader's verdict) for one candidate; ``unreplayable`` where the case cannot
    give that verdict as the live hand-over would."""
    if not kind_of(case):
        return "unreplayable", "unreplayable"
    reader = "unreplayable" if read_gaps(case) else reader_verdict(case, candidate.stem, read)
    return code_verdict(case, candidate, pack), reader


def unavailable(pack: str) -> list[str]:
    checks = checks_mod.pack_checks(pack, [])
    return [p for p in ("format", "marks") if getattr(checks, p) is None]


def _count(counts: Counter[str], role: str, verdicts: tuple[str, str]) -> None:
    code, reader = verdicts
    counts[role] += 1
    counts[f"{role}_{both(code, reader)}"] += 1
    counts[f"{role}_code_{code}"] += 1
    counts[f"{role}_reader_{reader}"] += 1


def score(cases: Path, pack: str, read: Reader = _saved, notes: list[str] | None = None) -> Counter[str]:
    """The counts over every case; each case that cannot be replayed is named in ``notes`` with why."""
    counts: Counter[str] = Counter()
    for case in cases_in(cases):
        counts["cases"] += 1
        final = case / "final.docx"
        wrongs = sorted(case.glob("wrong*.docx"))
        if not final.is_file() and not wrongs:
            counts["no_documents"] += 1
            continue
        why = ["no_kind"] if not kind_of(case) else read_gaps(case)
        if why:
            counts["unreplayable"] += 1
            if notes is not None:
                notes.append(f"HANDOVER_CASE {case.relative_to(cases)} unreplayable:{','.join(why)}")
        if final.is_file():
            _count(counts, "originals", judge(case, final, pack, read))
        for wrong in wrongs:
            if not _label(case, wrong.stem):
                counts["unlabelled"] += 1
            _count(counts, "wrong", judge(case, wrong, pack, read))
    return counts


def passed(c: Counter[str]) -> bool:
    judged = sum(c[f"{r}_reader_{v}"] for r in ("wrong", "originals") for v in ("refused", "accepted"))
    return (
        c["wrong"] > 0
        and c["wrong_refused"] == c["wrong"]
        and c["originals"] > 0
        and c["originals_accepted"] == c["originals"]
        and judged == c["wrong"] + c["originals"]
        and c["unlabelled"] == 0
        and c["no_documents"] == 0
    )


def line(c: Counter[str], pack: str) -> str:
    ends = ("refused", "accepted", "unread", "cannot_read", "unreplayable")
    keys = ["cases", "no_documents", "unreplayable", "unlabelled"]
    for role in ("wrong", "originals"):
        keys += [role, *(f"{role}_{e}" for e in ends), f"{role}_code_refused", f"{role}_code_accepted",
                 *(f"{role}_reader_{e}" for e in ends)]  # fmt: skip
    missing = unavailable(pack)
    shared = f"unavailable:{','.join(missing)}" if missing else "available"
    verdict = "PASS" if passed(c) else "FAIL"
    return f"HANDOVER_SCORE {verdict} " + " ".join(f"{k}={c[k]}" for k in keys) + f" shared_check={shared}"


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
    request = _request_files(case).get(flow.REQUEST_FILES[0])
    try:
        if request is None or not request.read_text(encoding="utf-8").strip():
            return "request.txt"
    except (OSError, UnicodeDecodeError):
        return "request.txt"
    if not _has_text(case / f"{stem}.docx"):
        return f"{stem}.docx"
    delivered = _kept(case, "delivered")
    docs = sorted(delivered.glob("*.docx")) if delivered is not None and delivered.is_dir() else [delivered]
    return next((p.name for p in docs if p is not None and not _has_text(p)), "")


def lay_out(case: Path, stem: str, inputs: Path) -> None:
    """The second read's inputs folder as the live hand-over lays it out (flow._reads, flow._verdict): every
    read of flow.READS the case keeps, under its live name, and the candidate under flow.MADE."""
    inputs.mkdir(parents=True, exist_ok=True)
    for source in flow.READS:
        kept = _kept(case, source)
        if kept is None:
            continue
        to = inputs / flow.AS[source]
        if source == "request":  # its files only: a case may keep them beside its own
            to.mkdir(parents=True)
            for name, path in _request_files(case).items():
                shutil.copy(path, to / name)
        elif kept.is_dir():
            shutil.copytree(kept, to)
        elif source == "delivered":  # a revision's prior.docx, laid out in its folder
            to.mkdir(parents=True)
            shutil.copy(kept, to / kept.name)
        else:
            shutil.copy(kept, to)
    (inputs / flow.MADE).mkdir(parents=True)
    shutil.copy(case / f"{stem}.docx", inputs / flow.MADE / f"{stem}.docx")


def _work_dir(root: Path) -> Path:
    """A fresh folder for one read under ``root``, by its real path (the wrapper refuses a link)."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="read-", dir=os.path.realpath(root)))


def run_read(case: Path, stem: str, *, work_root: Path = WORK_ROOT, worker: Any = None) -> Any:
    """The second read for one candidate, on the walled agent, saved. With no ``worker`` given, refused first
    where the walled agent would bill a client's key (paid_guard.py). ``cannot_read`` (not saved) when code
    finds an input that does not read."""
    if not kind_of(case) or read_gaps(case):
        return None  # unreplayable: score names why, and the reader never runs on a partial folder
    saved = _saved(case, stem)
    if saved is not None:
        return saved
    bad = _unreadable(case, stem)
    if bad:
        return {"findings": [{"code": second_read.CANNOT_READ, "file": bad, "say": ""}]}
    if worker is None:
        from workrunner_adapters.worker_cli import walled

        refuse_on_client_key("handover_score --read", READ_INSTEAD)
        worker = walled()
    tmp = _work_dir(work_root)
    try:
        inputs, out = tmp / "inputs", tmp / "out"
        out.mkdir()
        lay_out(case, stem, inputs)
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_score")
    ap.add_argument("cases")
    ap.add_argument("--pack", default="law_ca")
    ap.add_argument("--read", action="store_true",
                    help="run the second read where no verdict is saved: a model run, refused on a client key")  # fmt: skip
    ap.add_argument("--work-dir", default=str(WORK_ROOT), help="where the read's folders are made")
    a = ap.parse_args(argv)
    cases = Path(a.cases)
    if not cases.is_dir():
        print("HANDOVER_SCORE FAIL no_cases_dir")
        return 2
    if a.read:
        refuse_on_client_key("handover_score --read", READ_INSTEAD)
    read: Reader = partial(run_read, work_root=Path(a.work_dir)) if a.read else _saved
    notes: list[str] = []
    counts = score(cases, a.pack, read, notes)
    print("\n".join([*notes, line(counts, a.pack)]))
    return 0 if passed(counts) else 1


if __name__ == "__main__":
    sys.exit(main())
