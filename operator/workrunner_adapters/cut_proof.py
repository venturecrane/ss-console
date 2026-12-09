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

``--against-source`` needs no old path (the old one may not fit in memory at all): each page of the new cut
is compared with the source page it was cut from, drawn in gray at SIGNATURE_DPI and hashed with its text,
one page at a time, in a process of its own under ``--cap-mb``. Its line adds ``mismatched=<n>``, and
``same`` is yes only when no page differs:

    python -m workrunner_adapters.cut_proof <job id> --against-source --new-only

A page is the same as its source when its text is equal and at most SAME_PIXELS_PERMILLE pixels in a
thousand differ (a re-encoded page differs by none). ``--detail`` adds one line of codes per page that is not.
``--page A:260 --both`` cuts that one page of the exhibit by the old path and the new, each capped, and
prints each one's text length and pixel difference against the source page.

``pass`` is yes when every exhibit was cut by the new path, its peak is under PASS_MB, and (when compared, with
the old path or the source) every page is the same. The cuts are made under ``<home>/<job>/cut-proof`` and removed after.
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
#: The DPI a page is drawn at to be compared: enough to tell a page from another, a small picture.
SIGNATURE_DPI = 36
#: For pixel_diff_permille (--detail): a pixel differs past this many gray levels.
DIFF_LEVELS = 32
#: A cut page is the same as its source when its text is equal and at most this many pixels in a thousand
#: differ: the real job's 451 re-encoded pages differed by 0, its one changed page by 12 (2026-12-09).
SAME_PIXELS_PERMILLE = 1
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

    _cap(cap_mb)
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


def _cap(cap_mb: int) -> None:
    if cap_mb > 0:
        resource.setrlimit(resource.RLIMIT_AS, (cap_mb * 2**20, resource.getrlimit(resource.RLIMIT_AS)[1]))


def _child(args: list[str]) -> list[str]:
    """This module run once more in a process of its own; its one result line's fields."""
    done = subprocess.run(  # noqa: S603 - this interpreter and this module; no shell
        [sys.executable, "-m", "workrunner_adapters.cut_proof", *args], capture_output=True, text=True, check=False
    )
    for line in done.stdout.splitlines():
        if line.startswith("MISMATCH "):
            print(line[len("MISMATCH ") :], flush=True)  # a page's codes, relayed as the child printed them
        if line.startswith(("CUT ", "CMP ")):
            return line.split()[1:]
    return [f"crash_rc{done.returncode}"]


def _run_one(which: str, pieces_file: Path, out: Path, cap_mb: int) -> tuple[str, int]:
    got = _child(["--one", which, "--pieces", str(pieces_file), "--out", str(out), "--cap-mb", str(cap_mb)])
    return (got[0], int(got[1])) if len(got) == 2 else (got[0], 0)


def page_signature(page: Any) -> str:
    """One page as drawn (grayscale at a fixed DPI) and as text, hashed; the picture is dropped at once."""
    import pymupdf

    pix = page.get_pixmap(dpi=SIGNATURE_DPI, colorspace=pymupdf.csGRAY)
    h = hashlib.sha256(pix.samples)
    del pix
    h.update(str(page.get_text()).encode("utf-8"))
    return h.hexdigest()


def page_signatures(pdf: Path) -> list[str]:
    """Each page's signature: the same pages give the same list whatever the object order."""
    import pymupdf

    with pymupdf.open(str(pdf)) as doc:
        return [page_signature(page) for page in doc]


def _drawn(page: Any, *, annots: bool = True) -> bytes:
    import pymupdf

    return bytes(page.get_pixmap(dpi=SIGNATURE_DPI, colorspace=pymupdf.csGRAY, annots=annots).samples)


def _diff_permille(a: bytes, b: bytes) -> int:
    """How many pixels in a thousand differ by more than DIFF_LEVELS gray levels (1000 when the sizes differ)."""
    if len(a) != len(b) or not a:
        return 1000
    return sum(1 for x, y in zip(a, b, strict=True) if abs(x - y) > DIFF_LEVELS) * 1000 // len(a)


def pages_same(source: Any, made: Any) -> bool:
    """The pass rule: equal text, and at most SAME_PIXELS_PERMILLE pixels in a thousand differing."""
    if str(source.get_text()) != str(made.get_text()):
        return False
    return _diff_permille(_drawn(source), _drawn(made)) <= SAME_PIXELS_PERMILLE


def page_detail(source: Any, made: Any) -> str:
    """Why a cut page differs from its source page, as codes: never a word of either page."""
    src_text, cut_text = str(source.get_text()), str(made.get_text())
    src_img, cut_img = _drawn(source), _drawn(made)
    fields = {
        "text_equal": src_text == cut_text,
        "image_equal": src_img == cut_img,
        "pixel_diff_permille": _diff_permille(src_img, cut_img),
        "image_equal_noannots": _drawn(source, annots=False) == _drawn(made, annots=False),
        "rotation_src": source.rotation,
        "rotation_cut": made.rotation,
        "cropbox_equal": tuple(source.cropbox) == tuple(made.cropbox),
        "mediabox_equal": tuple(source.mediabox) == tuple(made.mediabox),
        "annots_src": sum(1 for _ in source.annots()) + sum(1 for _ in source.widgets()),
        "annots_cut": sum(1 for _ in made.annots()) + sum(1 for _ in made.widgets()),
        "text_len_src": len(src_text),
        "text_len_cut": len(cut_text),
        "ocgs_src": len(source.parent.get_ocgs() or {}),
        "ocgs_cut": len(made.parent.get_ocgs() or {}),
    }
    return " ".join(f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in fields.items())


def source_mismatches(cut: Path, pieces: list[tuple[Path, list[int]]], detail: str | None = None) -> tuple[int, int]:
    """(pages compared, pages that differ): each page of ``cut`` against the source page it was cut from, in
    the pieces' order, one page at a time. A cut page with no source page, or a source page the cut lacks,
    differs. With ``detail`` (the exhibit's letter), one MISMATCH line of codes per page that differs."""
    import pymupdf

    k = mismatched = 0
    ordinals: dict[Path, int] = {}
    with pymupdf.open(str(cut)) as made:
        for path, pages in pieces:
            ordinal = ordinals.setdefault(path, len(ordinals) + 1)
            with pymupdf.open(str(path)) as source:
                for n in pages:
                    if k < made.page_count and pages_same(source[n - 1], made[k]):
                        k += 1
                        continue
                    mismatched += 1
                    if detail is not None:
                        why = page_detail(source[n - 1], made[k]) if k < made.page_count else "cut_page=missing"
                        head = f"MISMATCH exhibit={detail} cut_index={k + 1} source_file_ordinal={ordinal}"
                        print(f"{head} source_page={n} {why}", flush=True)
                    k += 1
        mismatched += max(made.page_count - k, 0)
    return k, mismatched


def compare(pieces_file: Path, out: Path, cap_mb: int, detail: str | None = None) -> int:
    """In its own process: the cut against its sources, under the cap."""
    _cap(cap_mb)
    pieces = [(Path(p), [int(n) for n in pages]) for p, pages in json.loads(pieces_file.read_text())]
    try:
        pages, mismatched = source_mismatches(out, pieces, detail)
        print(f"CMP ok {pages} {mismatched} {_peak_bytes()}", flush=True)
    except MemoryError:
        print("CMP capped", flush=True)
    return 0


def _mb(status: str, peak: int) -> str:
    return str(peak // 2**20) if status == "ok" else status


def _exhibit(args: argparse.Namespace, n: int, letter: str, pieces: list[list[Any]], work: Path) -> dict[str, Any]:
    """One exhibit cut and compared: its fields, codes only."""
    spec, new = work / f"pieces-{n}.json", work / f"new-{n}.pdf"
    spec.write_text(json.dumps(pieces))
    new_status, new_peak = _run_one("new", spec, new, args.cap_mb)
    got: dict[str, Any] = {"new_status": new_status, "new_peak": new_peak, "old_peak": 0, "same": "not_compared"}
    if not args.new_only:
        old_status, got["old_peak"] = _run_one("old", spec, work / f"old-{n}.pdf", args.old_cap_mb)
        got["old_status"] = old_status
        if new_status == "ok" and old_status == "ok":
            alike = page_signatures(work / f"old-{n}.pdf") == page_signatures(new)
            got["same"] = got["same_old"] = "yes" if alike else "no"
    if args.against_source and new_status == "ok":
        asked = ["--compare-source", "--pieces", str(spec), "--out", str(new), "--cap-mb", str(args.cap_mb)]
        cmp = _child([*asked, "--exhibit", letter] if args.detail else asked)
        if cmp[0] == "ok":
            got["mismatched"] = int(cmp[2])
            got["same"] = "yes" if got["mismatched"] == 0 else "no"
        else:
            got["same"] = f"compare_{cmp[0]}"
    return got


def _line(ex: Any, pages: int, missing: int, got: dict[str, Any], args: argparse.Namespace) -> str:
    line = f"exhibit={ex.letter} pages={pages} missing={missing}"
    if not args.new_only:
        line += f" peak_old_mb={_mb(got['old_status'], got['old_peak'])}"
    line += f" peak_new_mb={_mb(got['new_status'], got['new_peak'])}"
    if args.against_source:
        line += f" mismatched={got.get('mismatched', 'not_compared')}"
        if "same_old" in got:
            line += f" same_old={got['same_old']}"
    return f"{line} same={got['same']}"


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
    compared = args.against_source or not args.new_only
    total_pages = total_mismatched = worst_old = worst_new = 0
    all_same = all_new_ok = True
    try:
        for n, ex in enumerate(exhibits, start=1):
            pieces, missing = pieces_of(ex, folders)
            pages = sum(len(p) for _f, p in pieces)
            if not pieces:
                print(f"exhibit={ex.letter} pages=0 missing={missing} same=not_cut")
                continue
            got = _exhibit(args, n, ex.letter, pieces, work)
            print(_line(ex, pages, missing, got, args), flush=True)
            total_pages += pages
            total_mismatched += int(got.get("mismatched") or 0)
            worst_old, worst_new = max(worst_old, got["old_peak"]), max(worst_new, got["new_peak"])
            all_new_ok = all_new_ok and got["new_status"] == "ok"
            all_same = all_same and (got["same"] == "yes" or not compared)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    passed = all_new_ok and all_same and worst_new < PASS_MB * 2**20
    line = f"pages={total_pages}"
    line += "" if args.new_only else f" peak_old_mb={worst_old // 2**20}"
    line += f" peak_new_mb={worst_new // 2**20}"
    line += f" mismatched={total_mismatched}" if args.against_source else ""
    same_all = "not_compared" if not compared else ("yes" if all_same else "no")
    print(f"{line} same={same_all} pass={'yes' if passed else 'no'}")
    return 0 if passed else 1


def locate(pieces: list[list[Any]], cut_index: int) -> tuple[Path, int, int] | None:
    """(source file, its ordinal among the exhibit's files, source page) of the cut's page ``cut_index``."""
    k, ordinals = 0, {}
    for path, pages in pieces:
        ordinal = ordinals.setdefault(path, len(ordinals) + 1)
        if cut_index <= k + len(pages):
            return Path(path), ordinal, int(pages[cut_index - k - 1])
        k += len(pages)
    return None


def page_codes(cut: Path, source: Path, page: int, cap_mb: int) -> int:
    """In its own process: the one cut page against its source page, codes only."""
    import pymupdf

    _cap(cap_mb)
    with pymupdf.open(str(cut)) as made, pymupdf.open(str(source)) as src:
        a, b = src[page - 1], made[0]
        diff = _diff_permille(_drawn(a), _drawn(b))
        print(f"CMP {len(str(a.get_text()))} {len(str(b.get_text()))} {diff}", flush=True)
    return 0


def page_both(args: argparse.Namespace) -> int:
    """``--page A:260 --both``: that one cut page made by the old path and the new, each against its source."""
    home, job = Path(args.home).expanduser(), args.job_id
    letter, _, index = str(args.page).partition(":")
    exhibits = plan_from(home, job, Path(args.plan) if args.plan else None) or []
    ex = next((e for e in exhibits if e.letter == letter.upper()), None)
    inputs = home / job / "inputs"
    pieces = pieces_of(ex, {"matter_files": inputs / "matter", "delivered": inputs / "delivered"})[0] if ex else []
    found = locate(pieces, int(index)) if index.isdigit() and int(index) > 0 else None
    if found is None:
        print("no_such_page")
        return NO_PLAN
    source, ordinal, page = found
    work = home / job / "cut-proof"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    line = f"exhibit={letter.upper()} cut_index={index} source_file_ordinal={ordinal} source_page={page}"
    try:
        spec = work / "page.json"
        spec.write_text(json.dumps([[str(source), [page]]]))
        codes: dict[str, list[str]] = {}
        for which, cap in (("old", args.old_cap_mb), ("new", args.cap_mb)):
            status, peak = _run_one(which, spec, work / f"{which}.pdf", cap)
            got = ["page-codes", "--out", str(work / f"{which}.pdf"), "--pieces", str(source), "--cap-mb", str(cap)]
            codes[which] = _child([f"--{got[0]}", *got[1:], "--source-page", str(page)]) if status == "ok" else [status]
            line += f" peak_{which}_mb={_mb(status, peak)}"
    finally:
        shutil.rmtree(work, ignore_errors=True)
    old, new = codes["old"], codes["new"]
    src_len = new[0] if len(new) == 3 else (old[0] if len(old) == 3 else "not_read")
    line += f" text_len_src={src_len}"
    line += f" text_len_old={old[1] if len(old) == 3 else old[0]} text_len_new={new[1] if len(new) == 3 else new[0]}"
    line += f" pixel_diff_permille_old={old[2] if len(old) == 3 else old[0]}"
    print(f"{line} pixel_diff_permille_new={new[2] if len(new) == 3 else new[0]}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.cut_proof")
    ap.add_argument("job_id", nargs="?")
    ap.add_argument("--home", default="~/workrunner", help="the runner's homes, as bin/ops-workrunner-run passes")
    ap.add_argument("--plan", help="a JSON file with an exhibits list, in place of the job's kept one")
    ap.add_argument("--new-only", action="store_true", help="never run the old path")
    ap.add_argument("--cap-mb", type=int, default=2048, help="the new cut's address-space cap")
    ap.add_argument("--old-cap-mb", type=int, default=4096, help="the old cut's address-space cap")
    ap.add_argument(
        "--against-source",
        action="store_true",
        help="compare each cut page with the source page it was cut from, one page at a time, under --cap-mb",
    )
    ap.add_argument("--one", choices=("old", "new"), help=argparse.SUPPRESS)
    ap.add_argument(
        "--detail", action="store_true", help="with --against-source: one line of codes per page that differs"
    )
    ap.add_argument("--page", help="with --both: one cut page, as <exhibit>:<cut index>, e.g. A:260")
    ap.add_argument("--both", action="store_true", help="with --page: cut that page by the old path and the new")
    ap.add_argument("--compare-source", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--page-codes", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--source-page", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--exhibit", help=argparse.SUPPRESS)
    ap.add_argument("--pieces", help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.one:
        return one(args.one, Path(args.pieces), Path(args.out), args.cap_mb)
    if args.compare_source:
        return compare(Path(args.pieces), Path(args.out), args.cap_mb, args.exhibit)
    if args.page_codes:
        return page_codes(Path(args.out), Path(args.pieces), args.source_page, args.cap_mb)
    if not args.job_id:
        build_parser().error("a job id")
    if args.page:
        return page_both(args)
    return prove(args)


if __name__ == "__main__":
    raise SystemExit(main())
