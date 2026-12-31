"""A draft's pages beside its finished example's, as pictures the lead opens before it ends.

WHY (2026-12-16). An attorney found by looking at two pages what no comparison of the files had named: the margin,
the line numbers, the footer, the caption's lines and spacing, text run onto page 1, no signature table. Code that
tried to measure them took a chronology's table for a caption. The lead can see: so code only puts the pages side by
side, pages 1 and 2 and the last two, each at its own shape. A Word file with no example, and a PDF made from a Word
file, is drawn alone.

``row_tools check`` draws them in the row's ``pairs/`` folder, cleared before anything else; nothing is filed from
there, and filing's own check never draws. Every filed file has one line: the example it
was compared with, by name, and where its pictures are or why it has none.
One time limit holds the whole step, and nothing that fails here fails the check.

    PYTHONPATH=.:runners/tasks python -m document_deliverables.support.page_pairs <draft.docx> <example.docx> <folder>
"""

from __future__ import annotations

import re
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.support import result_format
from document_deliverables.support.result_check import Look
from document_deliverables.support.tool_says import COMPARED_MARK, NO_EXAMPLE_MARK

FOLDER = "pairs"
OPEN = "OPEN EVERY PICTURE BEFORE YOU END (a pair: the draft on the left, the finished example on the right)"
#: The seconds all of a check's pictures have together, the rendering of every document in them.
STEP_S = 300.0
#: In points: the room for a page's label and between two pages, and a page's longest side; and dots to a point.
LABEL, GAP, LONGEST, SCALE = 24, 12, 800, 1.4
#: What a program that makes a PDF of a Word file calls itself in it.
WORD_MADE = re.compile(r"\b(Writer|LibreOffice|Word)\b")


class NoPictures(Exception):
    """Why a file has no pictures, in plain words."""


def clear(home: Path) -> None:
    shutil.rmtree(home / FOLDER, ignore_errors=True)


def told(home: Path, looks: list[Look]) -> list[str]:
    """One line for each filed file: the example it was compared with, by name, and its pictures or why it has none."""
    until = time.monotonic() + STEP_S
    lines, any_drawn = [], False
    for n, look in enumerate(looks, 1):
        said = (
            f"{look.name}: {COMPARED_MARK} {look.against}"
            if look.example is not None
            else f"{look.name}: {NO_EXAMPLE_MARK}"
        )
        try:
            made = write(home / FOLDER, look, n, until)
            any_drawn = True
            what = "its pages beside that one's" if look.example is not None else "its own pages alone"
            lines.append(f"{said}; {what}: {' '.join(str(p) for p in made)}")
        except NoPictures as exc:
            lines.append(f"{said}; no pictures: {exc}")
        except Exception as exc:  # noqa: BLE001 - a picture that fails is said and never fails the check; its kind only
            lines.append(f"{said}; no pictures: its pages could not be drawn ({type(exc).__name__})")
    return [OPEN, *lines] if any_drawn else lines


def pages(draft: int, example: int) -> list[tuple[str, int | None, int | None]]:
    """(name, the draft's page, the example's page) from 0: pages 1 and 2, and each one's last two. ``example`` 0:
    there is none."""
    wanted = [("page-1", 0, 0), ("page-2", 1, 1), ("last-page-but-one", draft - 2, example - 2),
              ("last-page", draft - 1, example - 1)]  # fmt: skip
    out: list[tuple[str, int | None, int | None]] = []
    for name, a, b in wanted:
        one = (a if 0 <= a < draft else None, b if 0 <= b < example else None)
        if one != (None, None) and one not in [x[1:] for x in out]:
            out.append((name, *one))
    return out


def write(folder: Path, look: Look, n: int = 1, until: float | None = None) -> list[Path]:
    """One file's pictures. Raises NoPictures for a file that has none."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the tasks venv has it; CI may not

    kind = Path(look.name).suffix.lower()
    if kind not in (".docx", ".pdf"):
        raise NoPictures("it is no Word file")
    drawn = [look.data if kind == ".pdf" else _rendered(look.data, "", until)]
    drawn += [_rendered(look.example, "the example's ", until)] if look.example is not None else []
    stem = re.sub(r"[^a-z0-9]+", "-", Path(look.name).stem.lower()).strip("-")[:40] or "document"
    docs = [pymupdf.open(stream=pdf, filetype="pdf") for pdf in drawn]
    if kind == ".pdf" and not any(
        WORD_MADE.search(str((docs[0].metadata or {}).get(k))) for k in ("creator", "producer")
    ):
        raise NoPictures("a PDF that was not made from a Word file (an exhibit, or a copy)")
    out = []
    folder.mkdir(parents=True, exist_ok=True)
    for name, *at in pages(len(docs[0]), len(docs[1]) if len(docs) > 1 else 0):
        out.append(folder / f"{n}-{stem}-{name}.png")
        _sheet(pymupdf, list(zip(("DRAFT", "EXAMPLE"), docs, at, strict=False))).save(out[-1])
    return out


def _rendered(data: bytes, whose: str, until: float | None) -> bytes:
    left = None if until is None else until - time.monotonic()
    if left is not None and left <= 0:
        raise NoPictures(f"the {STEP_S / 60:g} minutes the pictures have ran out; render it and look at it yourself")
    pdf = result_format.pdf_of(data, left)
    if pdf is None:
        raise NoPictures(f"{whose}pages could not be rendered; render it and look at it yourself")
    return pdf


def _sheet(pymupdf: Any, shown: list[tuple[str, Any, int | None]]) -> Any:
    """Pages side by side, each at its own shape under its label. A side with no such page is its label alone."""
    drawn = []
    for what, doc, at in shown:
        if at is None:
            drawn.append((f"{what}: it has {len(doc)} page{'s' * (len(doc) != 1)}", None, 240.0))
            continue
        by = SCALE * min(1.0, LONGEST / max(doc[at].rect.width, doc[at].rect.height))
        picture = doc[at].get_pixmap(matrix=pymupdf.Matrix(by, by), alpha=False, colorspace=pymupdf.csRGB)
        drawn.append((f"{what}, page {at + 1} of {len(doc)}", picture, picture.width / SCALE))
    tall = max(p.height for _s, p, _w in drawn if p is not None) / SCALE
    with pymupdf.open() as blank:
        page = blank.new_page(width=sum(w for _s, _p, w in drawn) + GAP * (len(drawn) - 1), height=LABEL + tall)
        page.draw_rect(page.rect, color=None, fill=(0.85, 0.85, 0.85))
        x, places = 0.0, []
        for said, _picture, wide in drawn:
            page.insert_text((x + 8, LABEL - 8), said, fontsize=13, fontname="hebo", color=(0.8, 0, 0))
            places.append(round(x * SCALE))
            x += wide + GAP
        sheet = page.get_pixmap(matrix=pymupdf.Matrix(SCALE, SCALE), alpha=False, colorspace=pymupdf.csRGB)
    for left, (_said, picture, _wide) in zip(places, drawn, strict=True):
        if picture is not None:
            picture.set_origin(left, round(LABEL * SCALE))
            sheet.copy(picture, picture.irect)
    return sheet


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("usage: python -m document_deliverables.support.page_pairs <draft.docx> <example.docx> <folder>")
        return 2
    draft, example, folder = (Path(a) for a in args)
    for path in write(folder, Look(draft.name, draft.read_bytes(), example.read_bytes())):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["OPEN", "NoPictures", "clear", "pages", "told", "write"]
