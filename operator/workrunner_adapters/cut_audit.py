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

A file's ``source_map`` says where its pages' sources came from: ``kept`` (the map the runner keeps beside
each cut since 2026-12-09, chron_pages ``write_map``, source files found by sha256), ``plan`` (the exhibit
list), ``by_name`` (a source of the same shown name, page k for page k) or ``source_map_missing``. Every
file reports ``offpage_lines``, the text lines drawn outside the page's box, and each such line gets an
``offpage`` line: ``signature`` (a next-line operator on a leading of -FAULT_LEAD_PT or more, the rewrite's
fault), ``below_pt`` (how far outside the box), ``rewritten`` (the page's stream in MuPDF's rewritten shape)
and ``source_has_same`` (the source page draws the same lines off its page: normal; unknown with no source). One page at a time, each file in a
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
#: A leading this negative under a next-line operator is the rewrite's fault: real text never steps that far up.
FAULT_LEAD_PT = 100
#: A content stream's tokens: strings (one level of nested parentheses), hex strings, dict and array marks,
#: names, numbers, operators and comments.
_TOKEN = re.compile(
    rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<<|>>|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>{}%]*"
    rb"|[+-]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+[0-9]?|%[^\r\n]*",
    re.S,
)
#: MuPDF's rewritten streams run an operator into its operand ("BT/F1", ")Tj", "]TJ"); writers space them.
_REWRITTEN = re.compile(rb"BT/|\)Tj|\]TJ")


# -- one file, in its own capped process ---------------------------------------------------------------


def _drawn(page: Any) -> bytes:
    import pymupdf

    return bytes(page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY).samples)


def _permille(a: bytes, b: bytes) -> int:
    if len(a) != len(b) or not a:
        return 1000
    return sum(1 for x, y in zip(a, b, strict=True) if abs(x - y) > DIFF_LEVELS) * 1000 // len(a)


def offpage_distances(page: Any) -> list[int]:
    """For each text line drawn wholly outside the page's box, how far outside it lies, in points."""
    import pymupdf

    box = page.rect
    found = page.get_text("dict", clip=pymupdf.INFINITE_RECT())
    out = []
    for block in found.get("blocks", []):
        for line in block.get("lines", []):
            r = pymupdf.Rect(line["bbox"])
            if not r.intersects(box) and _has_text(line):
                out.append(int(max(box.y0 - r.y1, r.y0 - box.y1, box.x0 - r.x1, r.x0 - box.x1)))
    return out


def offpage_lines(page: Any) -> int:
    """Text lines the page's content draws wholly outside its box: the old cut's signature, no source needed."""
    return len(offpage_distances(page))


def _has_text(line: dict[str, Any]) -> bool:
    return any(str(span.get("text") or "").strip() for span in line.get("spans", []))


def _is_cover(page: Any) -> bool:
    text = str(page.get_text()).strip()
    return bool(_COVER.match(text)) and len(text) < 200


def _numbers(tok: bytes) -> float | None:
    try:
        return float(tok)
    except ValueError:
        return None


def fault_signature(content: bytes) -> bool:
    """Whether a next-line operator (T*, ' or ") runs on a negative leading of FAULT_LEAD_PT or more, as
    MuPDF's rewrite leaves it after folding ``14 TL 72 700 Td`` into ``72 700 TD``."""
    numbers: list[float] = []
    leading = 0.0
    for tok in _TOKEN.findall(content):
        value = _numbers(tok)
        if value is not None:
            numbers.append(value)
            continue
        if tok == b"TL" and numbers:
            leading = numbers[-1]
        elif tok == b"TD" and len(numbers) >= 2:
            leading = -numbers[-1]
        elif tok in (b"T*", b"'", b'"') and leading <= -FAULT_LEAD_PT:
            return True
        if not tok.startswith((b"(", b"<", b"/", b"[", b"]")):
            numbers.clear()
    return False


def _compare(page: Any, item: tuple[str, int]) -> int | None:
    """Characters ``page`` lost against its source page, or None when the two are the same."""
    import pymupdf

    with pymupdf.open(item[0]) as src:
        source = src[item[1] - 1]
        lost = len(str(source.get_text())) - len(str(page.get_text()))
        changed = lost > 0 or _permille(_drawn(source), _drawn(page)) > SAME_PIXELS_PERMILLE
    return max(lost, 0) if changed else None


def report_offpage(k: int, page: Any, distances: list[int], item: tuple[str, int] | None) -> None:
    """One OFFPAGE line of codes per text line ``page`` draws outside its box."""
    import pymupdf

    content = page.read_contents()
    signature = "yes" if fault_signature(content) else "no"
    rewritten = "yes" if _REWRITTEN.search(content) else "no"
    same = "unknown"
    if item is not None:
        with pymupdf.open(item[0]) as src:
            same = "yes" if sorted(offpage_distances(src[item[1] - 1])) == sorted(distances) else "no"
    for far in distances:
        print(
            f"OFFPAGE cut_index={k} signature={signature} below_pt={far} rewritten={rewritten} source_has_same={same}",
            flush=True,
        )


def _next_source(page: Any, queue: list[tuple[str, int]], exact: bool) -> tuple[str, int] | None | bool:
    """The source page for ``page``: popped from ``queue``; None for a cover the cut added; False past it."""
    if not exact and _is_cover(page) and (not queue or not _cover_source(queue[0])):
        return None
    return queue.pop(0) if queue else False


def audit_file(cut: Path, sources: list[tuple[str, int]] | None, exact: bool = False) -> dict[str, Any]:
    """One filed PDF: each page against its source page (``sources``, in order) or, with none, alone.
    ``exact``: ``sources`` is page for page (a kept source map), so no page is taken for a cover."""
    import pymupdf

    got: dict[str, Any] = {"pages": 0, "loss": 0, "worst_index": 0, "worst_lost": 0, "offpage": 0}
    queue = list(sources or [])
    with pymupdf.open(str(cut)) as made:
        got["pages"] = made.page_count
        for k in range(1, made.page_count + 1):
            page = made[k - 1]
            item = _next_source(page, queue, exact) if sources is not None else None
            lost: int | None = None
            if item is False:
                lost = 0  # a page past its source map
            elif isinstance(item, tuple):
                lost = _compare(page, item)
            if lost is not None:
                got["loss"] += 1
                if lost > got["worst_lost"] or not got["worst_index"]:
                    got["worst_index"], got["worst_lost"] = k, lost
            distances = offpage_distances(page)
            got["offpage"] += len(distances)
            if distances:
                report_offpage(k, page, distances, item if isinstance(item, tuple) else None)
    got["consumed"] = len(sources or []) - len(queue)
    return got


def _cover_source(item: tuple[str, int]) -> bool:
    """Whether the next source page is itself a cover (then the cut's cover is that page, not an added one)."""
    import pymupdf

    with pymupdf.open(item[0]) as src:
        return _is_cover(src[item[1] - 1])


def child(cut: Path, map_file: Path | None, cap_mb: int, exact: bool = False) -> int:
    if cap_mb > 0:
        cap = cap_mb * 2**20
        resource.setrlimit(resource.RLIMIT_AS, (cap, resource.getrlimit(resource.RLIMIT_AS)[1]))
    sources = None
    if map_file is not None:
        sources = [(str(p), int(n)) for p, n in json.loads(map_file.read_text())]
    try:
        got = audit_file(cut, sources, exact)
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


def kept_maps(job_dir: Path) -> dict[str, list[tuple[str, int]]]:
    """Each kept source map (chron_pages ``write_map``, beside each cut since 2026-12-09) by its cut's sha256:
    (source sha256, source page) per cut page."""
    out = {}
    for side in job_dir.rglob("*.map.json"):
        try:
            record = json.loads(side.read_text())
            out[str(record["cut_sha256"])] = [(str(r["source_sha256"]), int(r["source_page"])) for r in record["pages"]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def _by_name(name: str, sources: Path) -> list[tuple[str, int]] | None:
    """A source of the same shown name and page count as a filed file: then page k is cut page k."""
    import pymupdf

    for path in sorted(sources.rglob("*")) if sources.is_dir() else []:
        if path.is_file() and name in (path.name, path.name.partition(" ")[2]):
            with pymupdf.open(str(path)) as src:
                return [(str(path), k) for k in range(1, src.page_count + 1)]
    return None


def maps_for(filed: list[tuple[str, Path | None]], plan: list[Any] | None, root: Path, sources: Path) -> list[Any]:
    """Each filed file's map: ``{"kind", "pages", "exact"}`` (a kept source map, the exhibit list's share of
    its exhibit with parts in order, or a same-named source), or None."""
    from packs.law_ca.discovery.exhibits import label

    maps: list[Any] = [None] * len(filed)
    for ex in plan or []:
        mine = sorted(
            (i for i, (name, _p) in enumerate(filed) if label(name.removeprefix("Exhibit ")) == ex.letter),
            key=lambda i: _part(filed[i][0]),
        )
        pages = source_pages(ex, sources) if mine else None
        for i in mine if pages is not None else []:
            maps[i] = {"kind": "plan", "pages": pages, "exact": False}  # parts walk on from the last (run)
    kept = kept_maps(root)
    shas: dict[str, Path] | None = None
    for i, (name, path) in enumerate(filed):
        mapped = kept.get(_sha(path)) if path is not None and kept else None
        if mapped is not None:
            shas = shas if shas is not None else {_sha(f): f for f in sources.rglob("*") if f.is_file()}
            if all(sha in shas for sha, _n in mapped):
                maps[i] = {"kind": "kept", "pages": [(str(shas[sha]), n) for sha, n in mapped], "exact": True}
                continue
        if maps[i] is None and path is not None:
            same = _by_name(name, sources)
            maps[i] = {"kind": "by_name", "pages": same, "exact": True} if same else None
    return maps


# -- the run -------------------------------------------------------------------------------------------


def _run_child(
    cut: Path, pages: list[tuple[str, int]] | None, work: Path, cap_mb: int, exact: bool, ordinal: int
) -> dict[str, Any] | str:
    args = [sys.executable, "-m", "workrunner_adapters.cut_audit", "--one", str(cut), "--cap-mb", str(cap_mb)]
    if pages is not None:
        spec = work / "map.json"
        spec.write_text(json.dumps(pages))
        args += ["--map", str(spec)] + (["--exact"] if exact else [])
    done = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603 - this interpreter and module
    for line in done.stdout.splitlines():
        if line.startswith("OFFPAGE "):
            print(f"offpage file_ordinal={ordinal} {line[len('OFFPAGE ') :]}", flush=True)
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
        entry = maps[i - 1]
        pages = None if entry is None else entry["pages"][used.get(id(entry["pages"]), 0) :]
        got = _run_child(path, pages, work, cap_mb, bool(entry and entry["exact"]), i)
        if isinstance(got, str):
            print(f"{head} {got}")
            continue
        if entry is not None:
            used[id(entry["pages"])] = used.get(id(entry["pages"]), 0) + got["consumed"]
        mapped = entry["kind"] if entry is not None else "source_map_missing"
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
    ap.add_argument("--exact", action="store_true", help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.one:
        return child(Path(args.one), Path(args.map) if args.map else None, args.cap_mb, args.exact)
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
        return run(filed, maps_for(filed, plan, root, sources), Path(work), args.cap_mb)


if __name__ == "__main__":
    raise SystemExit(main())
