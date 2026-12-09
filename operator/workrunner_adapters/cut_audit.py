"""Which filed exhibit pages lost text to the old cut, read only, codes only (2026-12-09).

From 2026-12-08 15:49 UTC (#4435) every cut a workspace made, a chronology's exhibits and a discovery or
revision's (chron_records ``cut_pdf``, through chron_pages and doc_pages), was saved with MuPDF's ``clean``.
That rewrite folds ``14 TL 72 700 Td`` into ``72 700 TD``, a leading of -700, so the lines a page then
shows with ``'``, ``"`` or ``T*`` land off the page: a real filed page lost 20 characters. This finds every
cut PDF a job filed and, for each page, whether it lost text:

    python -m workrunner_adapters.cut_audit <job id> [--home ~/workrunner]
    python -m workrunner_adapters.cut_audit --dir <a hand build's folder> [--plan F] [--sources D]

A runner job's filed PDFs are the receipts in its ``filed.json`` (every receipt with a PDF name and a
sha256), found by sha256 among the job's kept files and cuts. In ``--dir`` every PDF in the folder (but
``--sources``) is taken as filed. The source map is the job's exhibit list (the newest kept JSON with an
``exhibits`` list, or ``--plan``), each filed "Exhibit <letter> ..." file (its parts in order) walked against
its exhibit's pages, a cover page skipped; the sources are the job's ``inputs/matter`` (or ``--sources``).
A cut page lost text when its text is shorter than its source page's or more than SAME_PIXELS_PERMILLE pixels
in a thousand differ.

With no source map (``source_map_missing``), the cut alone is read for the signature: text lines drawn
outside the page's box. Every file reports ``offpage_lines`` either way. One page at a time, each file in a
process of its own under ``--cap-mb``. Nothing is written but the lines printed:

    file_ordinal=1 pages=33 source_map=yes pages_with_text_loss=1 worst_cut_index=12 worst_chars_lost=20 offpage_lines=2
    files=4 pages=1071 pages_with_text_loss=1 offpage_lines=2 source_map_missing=0
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import resource
import subprocess
import sys
from pathlib import Path
from typing import Any

#: The pass rule cut_proof uses: a page with equal text and at most this many pixels in a thousand
#: differing is unchanged (the real job's re-encoded pages differed by 0, its changed page by 12).
SAME_PIXELS_PERMILLE = 1
#: A pixel differs past this many gray levels, drawn at DPI.
DIFF_LEVELS = 32
DPI = 36
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PART = re.compile(r"\(part (\d+) of (\d+)\)", re.I)
_COVER = re.compile(r"^\s*EXHIBIT\b", re.I)


# -- one file, in its own capped process ---------------------------------------------------------------


def _drawn(page: Any) -> bytes:
    import pymupdf

    return bytes(page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY).samples)


def _permille(a: bytes, b: bytes) -> int:
    if len(a) != len(b) or not a:
        return 1000
    return sum(1 for x, y in zip(a, b, strict=True) if abs(x - y) > DIFF_LEVELS) * 1000 // len(a)


def offpage_lines(page: Any) -> int:
    """Text lines the page's content draws wholly outside its box: the old cut's signature, no source needed."""
    import pymupdf

    box = page.rect
    found = page.get_text("dict", clip=pymupdf.INFINITE_RECT())
    lines = [line for block in found.get("blocks", []) for line in block.get("lines", [])]
    return sum(1 for line in lines if not pymupdf.Rect(line["bbox"]).intersects(box) and _has_text(line))


def _has_text(line: dict[str, Any]) -> bool:
    return any(str(span.get("text") or "").strip() for span in line.get("spans", []))


def _is_cover(page: Any) -> bool:
    text = str(page.get_text()).strip()
    return bool(_COVER.match(text)) and len(text) < 200


def audit_file(cut: Path, sources: list[tuple[str, int]] | None) -> dict[str, Any]:
    """One filed PDF: each page against its source page (``sources``, in order) or, with none, alone."""
    import pymupdf

    got: dict[str, Any] = {"pages": 0, "loss": 0, "worst_index": 0, "worst_lost": 0, "offpage": 0}
    queue = list(sources or [])
    with pymupdf.open(str(cut)) as made:
        got["pages"] = made.page_count
        for k in range(1, made.page_count + 1):
            page = made[k - 1]
            got["offpage"] += offpage_lines(page)
            if sources is None or (_is_cover(page) and (not queue or not _cover_source(queue[0]))):
                continue
            if not queue:
                got["loss"] += 1  # a page past its source map
                continue
            path, n = queue.pop(0)
            with pymupdf.open(path) as src:
                source = src[n - 1]
                lost = len(str(source.get_text())) - len(str(page.get_text()))
                changed = lost > 0 or _permille(_drawn(source), _drawn(page)) > SAME_PIXELS_PERMILLE
            if changed:
                got["loss"] += 1
                if lost > got["worst_lost"] or not got["worst_index"]:
                    got["worst_index"], got["worst_lost"] = k, max(lost, 0)
    got["consumed"] = len(sources or []) - len(queue)
    return got


def _cover_source(item: tuple[str, int]) -> bool:
    """Whether the next source page is itself a cover (then the cut's cover is that page, not an added one)."""
    import pymupdf

    with pymupdf.open(item[0]) as src:
        return _is_cover(src[item[1] - 1])


def child(cut: Path, map_file: Path | None, cap_mb: int) -> int:
    if cap_mb > 0:
        cap = cap_mb * 2**20
        resource.setrlimit(resource.RLIMIT_AS, (cap, resource.getrlimit(resource.RLIMIT_AS)[1]))
    sources = None
    if map_file is not None:
        sources = [(str(p), int(n)) for p, n in json.loads(map_file.read_text())]
    try:
        got = audit_file(cut, sources)
    except MemoryError:
        print("AUDIT capped", flush=True)
        return 0
    print("AUDIT ok " + json.dumps(got), flush=True)
    return 0


# -- finding what was filed and where its pages came from ----------------------------------------------


def _receipts(value: Any) -> list[dict[str, Any]]:
    """Every receipt in a filed.json, however nested: a dict with a PDF name and a sha256."""
    if isinstance(value, dict):
        name, sha = str(value.get("name") or ""), str(value.get("sha256") or "")
        if name.lower().endswith(".pdf") and _SHA.match(sha):
            return [value]
        return [r for v in value.values() for r in _receipts(v)]
    if isinstance(value, list):
        return [r for v in value for r in _receipts(v)]
    return []


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while piece := fh.read(1 << 20):
            h.update(piece)
    return h.hexdigest()


def filed_pdfs(job_dir: Path) -> list[tuple[str, Path | None]]:
    """(filed name, its bytes here or None) for each PDF the job's receipts name, in name order."""
    filed = job_dir / "filed.json"
    receipts = _receipts(json.loads(filed.read_text())) if filed.exists() else []
    by_sha = {str(r["sha256"]): str(r["name"]) for r in receipts}
    found: dict[str, Path] = {}
    for path in job_dir.rglob("*"):
        if not path.is_file() or path.is_symlink() or "inputs" in path.relative_to(job_dir).parts:
            continue
        if _SHA.match(path.name) and path.name in by_sha:
            found.setdefault(path.name, path)
        elif path.suffix.lower() == ".pdf" and not set(by_sha) <= set(found):
            found.setdefault(_sha(path), path)
    return sorted(((name, found.get(sha)) for sha, name in by_sha.items()), key=lambda x: x[0])


def plan_from(job_dir: Path, plan: Path | None) -> list[Any] | None:
    """The exhibit list: ``plan``, else the newest kept JSON holding an ``exhibits`` list."""
    from packs.law_ca.discovery.exhibits import plan_of

    candidates = [plan] if plan else sorted(
        (p for p in job_dir.rglob("*") if p.is_file() and _SHA.match(p.name) and p.stat().st_size < 8 * 2**20),
        key=lambda p: p.stat().st_mtime, reverse=True,
    )  # fmt: skip
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("exhibits"), list) and data["exhibits"]:
            return plan_of(data["exhibits"])[0]
    return None


def source_pages(exhibit: Any, sources: Path) -> list[tuple[str, int]] | None:
    """The exhibit's (source file, page) in order, or None when a file it names is not among ``sources``."""
    from workrunner_adapters import doc_pages

    out: list[tuple[str, int]] = []
    for file, pages in exhibit.documents:
        if str(file).lower().endswith((".doc", ".docx")):
            continue  # listed in the index, never cut
        try:
            path = doc_pages.find({"matter_files": sources}, file)
        except KeyError:
            return None
        out += [(str(path), int(n)) for n in pages]
    return out


def _part(name: str) -> int:
    m = _PART.search(name)
    return int(m.group(1)) if m else 1


def maps_for(filed: list[tuple[str, Path | None]], plan: list[Any] | None, sources: Path) -> list[Any]:
    """Each filed file's source pages (its share of its exhibit, parts in order), or None for no map."""
    from packs.law_ca.discovery.exhibits import label

    maps: list[Any] = [None] * len(filed)
    for ex in plan or []:
        mine = sorted(
            (i for i, (name, _p) in enumerate(filed) if label(name.removeprefix("Exhibit ")) == ex.letter),
            key=lambda i: _part(filed[i][0]),
        )
        pages = source_pages(ex, sources) if mine else None
        if pages is None:
            continue
        for i in mine:
            maps[i] = pages  # each part is walked from where the last left off (main)
    return maps


# -- the run -------------------------------------------------------------------------------------------


def _run_child(cut: Path, pages: list[tuple[str, int]] | None, work: Path, cap_mb: int) -> dict[str, Any] | str:
    args = [sys.executable, "-m", "workrunner_adapters.cut_audit", "--one", str(cut), "--cap-mb", str(cap_mb)]
    if pages is not None:
        spec = work / "map.json"
        spec.write_text(json.dumps(pages))
        args += ["--map", str(spec)]
    done = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603 - this interpreter and module
    for line in done.stdout.splitlines():
        if line.startswith("AUDIT ok "):
            return json.loads(line[len("AUDIT ok ") :])
        if line.startswith("AUDIT "):
            return line.split()[1]
    return f"crash_rc{done.returncode}"


def run(filed: list[tuple[str, Path | None]], maps: list[Any], work: Path, cap_mb: int) -> int:
    total = {"files": 0, "pages": 0, "loss": 0, "offpage": 0, "missing": 0}
    used: dict[int, int] = {}  # per source map, how many of its pages earlier parts took
    work.mkdir(parents=True, exist_ok=True)
    for i, (_name, path) in enumerate(filed, start=1):
        head = f"file_ordinal={i}"
        if path is None:
            print(f"{head} bytes_not_here")
            continue
        pages = maps[i - 1]
        if pages is not None:
            start = used.get(id(pages), 0)
            pages = pages[start:]
        got = _run_child(path, pages, work, cap_mb)
        if isinstance(got, str):
            print(f"{head} {got}")
            continue
        if pages is not None:
            used[id(maps[i - 1])] = used.get(id(maps[i - 1]), 0) + got["consumed"]
        mapped = "yes" if pages is not None else "source_map_missing"
        print(
            f"{head} pages={got['pages']} source_map={mapped} pages_with_text_loss={got['loss']}"
            f" worst_cut_index={got['worst_index']} worst_chars_lost={got['worst_lost']} offpage_lines={got['offpage']}",
            flush=True,
        )
        total["files"] += 1
        total["pages"] += got["pages"]
        total["loss"] += got["loss"]
        total["offpage"] += got["offpage"]
        total["missing"] += pages is None
    print(
        f"files={total['files']} pages={total['pages']} pages_with_text_loss={total['loss']}"
        f" offpage_lines={total['offpage']} source_map_missing={total['missing']}"
    )
    return 1 if total["loss"] or total["offpage"] else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.cut_audit")
    ap.add_argument("job_id", nargs="?")
    ap.add_argument("--home", default="~/workrunner", help="the runner's homes, as bin/ops-workrunner-run passes")
    ap.add_argument("--dir", help="a hand build's folder: every PDF in it is taken as filed")
    ap.add_argument("--plan", help="a JSON file with an exhibits list")
    ap.add_argument("--sources", help="the folder of the source files (default: the job's inputs/matter)")
    ap.add_argument("--cap-mb", type=int, default=2048, help="each file's address-space cap")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    ap.add_argument("--map", help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.one:
        return child(Path(args.one), Path(args.map) if args.map else None, args.cap_mb)
    if args.dir:
        root = Path(args.dir).expanduser()
        sources = Path(args.sources).expanduser() if args.sources else root / "sources"
        pdfs = sorted(p for p in root.rglob("*.pdf") if p.is_file() and sources not in p.parents)
        filed: list[tuple[str, Path | None]] = [(p.name, p) for p in pdfs]
    elif args.job_id:
        root = Path(args.home).expanduser() / args.job_id
        sources = Path(args.sources).expanduser() if args.sources else root / "inputs" / "matter"
        filed = filed_pdfs(root)
    else:
        build_parser().error("a job id or --dir")
    plan = plan_from(root, Path(args.plan) if args.plan else None)
    import tempfile

    with tempfile.TemporaryDirectory(prefix="cut-audit-") as work:
        return run(filed, maps_for(filed, plan, sources), Path(work), args.cap_mb)


if __name__ == "__main__":
    raise SystemExit(main())
