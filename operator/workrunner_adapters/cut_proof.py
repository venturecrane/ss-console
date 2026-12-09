"""The exhibit cut's memory, before and after 2026-12-09, measured on a job's own inputs where they are kept.

A workspace's driver was killed by the kernel at 11 GB cutting a discovery job's exhibits: each page copied
from a pooled scan carried the whole image pool (chron_records ``_insert``). This proves the fix on the job's
real inputs, on the workspace that holds them, and prints codes only (no file name, no text):

    python -m workrunner_adapters.cut_proof <job id> [--home ~/workrunner] [--new-only] [--cap-mb 2048]

It reads the job's exhibit list (the agent's ``exhibits``, kept by the runner under
``<home>/<job>/state/kept/``; or ``--plan FILE``) and the files it names in ``<home>/<job>/inputs/matter``
(and ``inputs/delivered`` for a revision), as seat_job ``lay_out`` keeps them. Each exhibit is cut whole by
the new path and, unless ``--new-only``, by the old one, each cut in a process of its own held to an address
space cap (``--cap-mb`` for the new, ``--old-cap-mb`` for the old), so neither can take the box down: a cut
past its cap reports ``capped``. The two cuts are compared page by page as rendered pages and text, never
as file bytes. One line per exhibit, then the whole:

    exhibit=B pages=24 peak_old_mb=5940 peak_new_mb=135 same=yes
    pages=24 peak_old_mb=5940 peak_new_mb=135 same=yes pass=yes

``pass`` is yes when every exhibit was cut by the new path, its peak is under PASS_MB, and (old path run)
every page is the same. The cuts are made under ``<home>/<job>/cut-proof`` and removed after.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PASS_MB = 1024
NO_PLAN = 3


def _peak_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def plan_from(home: Path, job: str, plan: Path | None) -> list[Any] | None:
    """The job's exhibit list: ``plan`` when given, else the newest kept JSON holding an ``exhibits`` list."""
    from packs.law_ca.discovery.exhibits import plan_of

    candidates = [plan] if plan else sorted(
        (p for p in (home / job / "state" / "kept").glob("*/*") if p.is_file() and p.stat().st_size < 8 * 2**20),
        key=lambda p: p.stat().st_mtime, reverse=True,
    )  # fmt: skip
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("exhibits"), list) and data["exhibits"]:
            exhibits, _problems = plan_of(data["exhibits"])
            return exhibits
    return None


def pieces_of(exhibit: Any, folders: dict[str, Path]) -> tuple[list[list[Any]], int]:
    """The exhibit's PDF pieces as ``[path, pages]`` (a Word file or one the inputs lack is left out), and
    how many named files were left out."""
    from workrunner_adapters import doc_pages

    pieces, missing = [], 0
    for file, pages in exhibit.documents:
        try:
            path = doc_pages.find(folders, file)
        except KeyError:
            missing += 1
            continue
        if path.suffix.lower() != ".pdf":
            missing += 1
            continue
        pieces.append([str(path), list(pages)])
    return pieces, missing


def one(path_old: str, pieces_file: Path, out: Path, cap_mb: int) -> int:
    """In its own process: one cut, by the old or the new path, under an address-space cap."""
    from workrunner_adapters import chron_records

    if cap_mb > 0:
        cap = cap_mb * 2**20
        resource.setrlimit(resource.RLIMIT_AS, (cap, resource.getrlimit(resource.RLIMIT_AS)[1]))
    pieces = [(Path(p), [int(n) for n in pages]) for p, pages in json.loads(pieces_file.read_text())]
    try:
        chron_records.cut_pdf(pieces, out, prune=path_old != "old")
        status = "ok"
    except MemoryError:
        status = "capped"
    except Exception as exc:  # noqa: BLE001 - the cut's own refusal: under a cap, almost always the cap
        text = f"{exc} {exc.__cause__}".lower()
        status = "capped" if cap_mb > 0 and any(w in text for w in ("memory", "alloc")) else "refused"
    print(f"CUT {status} {_peak_bytes()}", flush=True)
    return 0


def _run_one(which: str, pieces_file: Path, out: Path, cap_mb: int) -> tuple[str, int]:
    done = subprocess.run(  # noqa: S603 - this interpreter and this module; no shell
        [sys.executable, "-m", "workrunner_adapters.cut_proof", "--one", which, "--pieces", str(pieces_file),
         "--out", str(out), "--cap-mb", str(cap_mb)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    for line in done.stdout.splitlines():
        if line.startswith("CUT "):
            _, status, peak = line.split()
            return status, int(peak)
    return f"crash_rc{done.returncode}", 0


def page_signatures(pdf: Path) -> list[str]:
    """Each page as drawn and as text, hashed: the same pages give the same list whatever the object order."""
    import pymupdf

    out = []
    with pymupdf.open(str(pdf)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=36, colorspace=pymupdf.csGRAY)
            h = hashlib.sha256(pix.samples)
            h.update(str(page.get_text()).encode("utf-8"))
            out.append(h.hexdigest())
    return out


def _mb(status: str, peak: int) -> str:
    return str(peak // 2**20) if status == "ok" else status


def prove(args: argparse.Namespace) -> int:
    home, job = Path(args.home).expanduser(), args.job_id
    exhibits = plan_from(home, job, Path(args.plan) if args.plan else None)
    if not exhibits:
        print("no_exhibit_list")
        return NO_PLAN
    inputs = home / job / "inputs"
    folders = {"matter_files": inputs / "matter", "delivered": inputs / "delivered"}
    work = home / job / "cut-proof"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    total_pages, worst_old, worst_new, all_same, all_new_ok = 0, 0, 0, True, True
    try:
        for n, ex in enumerate(exhibits, start=1):
            pieces, missing = pieces_of(ex, folders)
            pages = sum(len(p) for _f, p in pieces)
            if not pieces:
                print(f"exhibit={ex.letter} pages=0 missing={missing} same=not_cut")
                continue
            spec = work / f"pieces-{n}.json"
            spec.write_text(json.dumps(pieces))
            new_status, new_peak = _run_one("new", spec, work / f"new-{n}.pdf", args.cap_mb)
            line = f"exhibit={ex.letter} pages={pages} missing={missing}"
            if not args.new_only:
                old_status, old_peak = _run_one("old", spec, work / f"old-{n}.pdf", args.old_cap_mb)
                line += f" peak_old_mb={_mb(old_status, old_peak)}"
                worst_old = max(worst_old, old_peak)
            line += f" peak_new_mb={_mb(new_status, new_peak)}"
            same = "not_compared"
            if new_status == "ok" and not args.new_only and old_status == "ok":
                same = (
                    "yes" if page_signatures(work / f"old-{n}.pdf") == page_signatures(work / f"new-{n}.pdf") else "no"
                )
            print(f"{line} same={same}", flush=True)
            total_pages += pages
            worst_new = max(worst_new, new_peak)
            all_new_ok = all_new_ok and new_status == "ok"
            all_same = all_same and same in ("yes", "not_compared") and (args.new_only or same == "yes")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    passed = all_new_ok and all_same and worst_new < PASS_MB * 2**20
    old = "" if args.new_only else f" peak_old_mb={worst_old // 2**20}"
    same_all = "not_compared" if args.new_only else ("yes" if all_same else "no")
    print(f"pages={total_pages}{old} peak_new_mb={worst_new // 2**20} same={same_all} pass={'yes' if passed else 'no'}")
    return 0 if passed else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.cut_proof")
    ap.add_argument("job_id", nargs="?")
    ap.add_argument("--home", default="~/workrunner", help="the runner's homes, as bin/ops-workrunner-run passes")
    ap.add_argument("--plan", help="a JSON file with an exhibits list, in place of the job's kept one")
    ap.add_argument("--new-only", action="store_true", help="never run the old path")
    ap.add_argument("--cap-mb", type=int, default=2048, help="the new cut's address-space cap")
    ap.add_argument("--old-cap-mb", type=int, default=4096, help="the old cut's address-space cap")
    ap.add_argument("--one", choices=("old", "new"), help=argparse.SUPPRESS)
    ap.add_argument("--pieces", help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.one:
        return one(args.one, Path(args.pieces), Path(args.out), args.cap_mb)
    if not args.job_id:
        build_parser().error("a job id")
    return prove(args)


if __name__ == "__main__":
    raise SystemExit(main())
