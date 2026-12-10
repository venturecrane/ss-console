"""Proof that the filing's no-marks step changes nothing the firm reads: READ ONLY on its input.

Run it in the jobs runner's venv, on the branch, from ``operator/``. Two commands.

``prove --in <dir> --out <empty dir> [--layout <laid-out matter folder>]``: for every ``.docx`` and ``.xlsx`` in ``--in`` (files already filed,
copied out), in name order:

  (a) the file is copied to ``--out`` under the same name and made ready there by the branch's exact filing
      step (``jobs.filing.ready_file``: ``records_contract.file_marks.scrub``, in place), as a manifest
      writer does before it hashes the file;
  (b) one line of codes, never a word of the document or its name: the file's ordinal, ``marks_before``,
      ``marks_after`` (the marks left, which the filing would hold on), ``held`` (1 when it would),
      ``parts_changed`` (the package parts whose bytes differ) and ``words_changed`` (text runs, ``w:t`` in a
      Word file and ``t`` in a workbook, compared in order across every part: must be 0).

  With ``--layout``, the job's own layout record beside that folder (``<folder>.laid.json``, written by the
  workspace's matter pull, ``records_contract.file_marks.write_layout``) is read, and the exact names it laid
  out, and its bare file ids, are held in a document's words, as the document kinds' check holds them.

  Then one control copy, ``<out>/_control/control.docx`` (kept apart so a format checker run over ``--out``
  reads only the filed files): the first Word file in ``--in`` (a blank one when there is none) with an
  "SMD" planted in a shape's name and a file id planted in its body text as the seat lays matter files out
  ("<id> <name>", ``file_marks.laid_name``), checked against a layout record that names it. It proves the shape is scrubbed and the
  body-text mark holds the filing.

The workspace then runs its own format checkers over ``--out`` (top level) and compares with ``--in``.

``render --kind <class> --md <draft.md> --format <drafting-firm.yaml> --out <file.docx> [--paper plain|pleading]
[--styles <accepted styles .docx>]``: the drafting lane's own renderer (``drafting.base_lay.lay_out``), offline,
from a saved draft's markdown and the firm's drafting config, then the filing step. For the drafting kinds the
renderer lays (``discovery_response``, ``discovery_set``, ``mediation_brief``, ``memo``, ``depo_outline``). The
demand letter and the chronology render only inside their lane's run (the demand from its firm object and house
reference, the chronology from a unit's state); this tool has no offline entry for them, and proves them by
``prove`` on their filed files.

Exit 0 when every file has ``words_changed=0``, ``marks_after=0`` and the control proves both halves; 1 otherwise.
"""

from __future__ import annotations

import argparse
import io
import re
import shutil
import sys
import zipfile
from pathlib import Path

from records_contract import file_marks

from jobs import filing

_TEXT = re.compile(rb"<(?:w:)?t(?:\s[^>]*)?>([^<]*)</(?:w:)?t>")
_CONTROL_GUID = "7f3c2a10-1b2c-4d5e-8f90-a1b2c3d4e5f6"
_CONTROL_SHAPE = "SMD Control Shape"
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"


def _parts(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _runs(parts: dict[str, bytes]) -> list[bytes]:
    """Every text run of the package, part by part in name order, run by run in document order."""
    return [t for n in sorted(parts) if n.endswith(".xml") for t in _TEXT.findall(parts[n])]


def compare(before: bytes, after: bytes) -> tuple[list[str], int]:
    """(the parts whose bytes differ, how many text runs differ or are missing on either side)."""
    a, b = _parts(before), _parts(after)
    changed = sorted(n for n in set(a) | set(b) if a.get(n) != b.get(n))
    ra, rb = _runs(a), _runs(b)
    words = sum(x != y for x, y in zip(ra, rb)) + abs(len(ra) - len(rb))
    return changed, words


def prove_one(i: int, src: Path, out: Path, layout: file_marks.Layout | None = None) -> bool:
    dest = out / src.name
    shutil.copyfile(src, dest)
    before = src.read_bytes()
    after = filing.ready_file(dest)
    left = file_marks.marks_in(after, layout)
    parts, words = compare(before, after)
    print(
        f"file={i} kind={src.suffix.lstrip('.').lower()} marks_before={len(file_marks.marks_in(before, layout))} "
        f"marks_after={len(left)} held={int(bool(left))} parts_changed={','.join(parts) or '-'} "
        f"words_changed={words}"
    )
    return words == 0 and not left


def _blank_docx() -> bytes:
    import docx

    buf = io.BytesIO()
    docx.Document().save(buf)
    return buf.getvalue()


def plant(blob: bytes) -> bytes:
    """``blob`` with a shape named after us and a laid-out file id in a body paragraph, at the top of the body."""
    parts = _parts(blob)
    xml = parts["word/document.xml"]
    if b'xmlns:wp="' not in xml[:4000]:
        xml = re.sub(rb"<w:document\b", b'<w:document xmlns:wp="' + _WP.encode() + b'"', xml, count=1)
    para = (
        f"<w:p><w:r><w:t>Control {file_marks.laid_name(_CONTROL_GUID, 'Control.pdf')}</w:t></w:r><w:r><w:drawing><wp:inline>"
        f'<wp:extent cx="1" cy="1"/><wp:docPr id="9901" name="{_CONTROL_SHAPE}"/></wp:inline></w:drawing></w:r></w:p>'
    ).encode()
    parts["word/document.xml"] = re.sub(rb"(<w:body(?:\s[^>]*)?>)", lambda m: m.group(1) + para, xml, count=1)
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            z.writestr(info, parts[info.filename])
    return buf.getvalue()


def control(first_word: Path | None, out: Path) -> bool:
    folder = out / "_control"
    folder.mkdir()
    dest = folder / "control.docx"
    dest.write_bytes(plant(first_word.read_bytes() if first_word else _blank_docx()))
    after = filing.ready_file(dest)
    doc = _parts(after)["word/document.xml"]
    shape_scrubbed = b'name="Control Shape"' in doc and _CONTROL_SHAPE.encode() not in doc
    laid = file_marks.laid_name(_CONTROL_GUID, "Control.pdf")
    layout = file_marks.Layout(frozenset({laid}), frozenset({_CONTROL_GUID}))
    held = [
        m for m in file_marks.left_after_scrub(after, layout) if m.part == "word/document.xml" and m.where == "text"
    ]
    body_held = any(m.found == laid for m in held)
    print(f"control shape_scrubbed={int(shape_scrubbed)} body_mark_held={int(body_held)}")
    return shape_scrubbed and body_held


def cmd_prove(args: argparse.Namespace) -> int:
    src, out = Path(args.inp), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print("refused: --out is not empty", file=sys.stderr)
        return 2
    layout = file_marks.read_layout(Path(args.layout)) if args.layout else None
    if args.layout and layout is None:
        print("refused: --layout has no layout record beside it", file=sys.stderr)
        return 2
    files = sorted(p for p in src.iterdir() if p.is_file() and file_marks.is_office(p.name))
    ok = [prove_one(i, p, out, layout) for i, p in enumerate(files, 1)]
    first_word = next((p for p in files if file_marks.is_word(p.name)), None)
    proven = control(first_word, out)
    print(f"files={len(files)} clean={sum(ok)} control={int(proven)}")
    return 0 if all(ok) and proven else 1


def cmd_render(args: argparse.Namespace) -> int:
    import yaml

    from jobs.drafting import base_lay

    data = yaml.safe_load(Path(args.format).read_text(encoding="utf-8"))
    fmt = data["format"] if isinstance(data, dict) and "format" in data else data
    styles = Path(args.styles).read_bytes() if args.styles else None
    md = Path(args.md).read_text(encoding="utf-8")
    path, _report, _laid, _checked = base_lay.lay_out(
        md, Path(args.out), args.kind, fmt, args.paper, None, None, styles
    )
    after = filing.ready_file(path)
    print(f"rendered kind={args.kind} paper={args.paper} marks_after={len(file_marks.marks_in(after))}")
    return 0 if not file_marks.marks_in(after) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prove", help="the filing step on filed files, codes only, plus a planted control")
    p.add_argument("--in", dest="inp", required=True, help="a folder of filed .docx/.xlsx (read only)")
    p.add_argument("--out", required=True, help="an empty folder: the files as the branch would file them")
    p.add_argument("--layout", default=None, help="the job's laid-out matter folder; its layout record is read")
    p.set_defaults(fn=cmd_prove)
    r = sub.add_parser("render", help="a drafting kind rendered offline by the lane's renderer, then made ready")
    r.add_argument("--kind", required=True, help="discovery_response, discovery_set, mediation_brief, memo, ...")
    r.add_argument("--md", required=True, help="the draft's markdown, as the lane saved it")
    r.add_argument("--format", required=True, help="the firm's drafting config (drafting-firm.yaml)")
    r.add_argument("--out", required=True, help="the .docx to write")
    r.add_argument("--paper", choices=("plain", "pleading"), default="plain")
    r.add_argument("--styles", default=None, help="the firm's accepted styles file, when the kind is pinned to one")
    r.set_defaults(fn=cmd_render)
    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
