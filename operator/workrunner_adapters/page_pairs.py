"""A draft's pages beside its finished example's, as pictures the lead opens before it ends.

WHY (2026-12-16). An attorney found by looking at two pages what no comparison of the files had named: the caption's
lines and spacing, text run onto page 1, no signature table. Code that tried to find the caption and the signature
block took a chronology's table for the one and a table of damages for the other. The lead can see: so code only puts
the pages side by side, pages 1 and 2 and the last two, where a paper's caption and its signature are.

``row_tools check`` writes them in the row's ``pairs/`` folder, replaced each time; nothing is filed from there.
Filing's own check never makes them. A file that cannot be rendered is one line, and the check stands.

    PYTHONPATH=.:runners/jobs python -m workrunner_adapters.page_pairs <draft.docx> <example.docx> <folder>
"""

from __future__ import annotations

import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from workrunner_adapters import result_format
from workrunner_adapters.result_format import Pair

FOLDER = "pairs"
OPEN = "OPEN EACH PAIR BEFORE YOU END (the draft is on the left, the finished example on the right):"
#: In points: a page's width and the room for its label; and how many dots a point is drawn with.
WIDE, LABEL, GAP, SCALE = 612, 24, 12, 1.4


def told(home: Path, pairs: list[Pair]) -> list[str]:
    """The lines for the lead: each picture written for this check, and each document that has none."""
    folder = home / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    made: list[str] = []
    missed: list[str] = []
    for n, pair in enumerate(pairs, 1):
        try:
            made += [str(p) for p in write(folder, pair, n)]
        except Exception as exc:  # noqa: BLE001 - a picture that fails is said and never fails the check; its kind only
            missed.append(f"NO PAIRS for document {n}: its pages could not be drawn ({type(exc).__name__}). Render it "
                          "yourself and look at it beside the example.")  # fmt: skip
    return [*([OPEN, *made] if made else []), *missed]


def pages(draft: int, example: int) -> list[tuple[str, int | None, int | None]]:
    """(name, the draft's page, the example's page) from 0: pages 1 and 2, and each one's last two."""
    wanted = [("page-1", 0, 0), ("page-2", 1, 1), ("last-page-but-one", draft - 2, example - 2),
              ("last-page", draft - 1, example - 1)]  # fmt: skip
    out: list[tuple[str, int | None, int | None]] = []
    for name, a, b in wanted:
        one = (a if 0 <= a < draft else None, b if 0 <= b < example else None)
        if one != (None, None) and one not in [x[1:] for x in out]:
            out.append((name, *one))
    return out


def write(folder: Path, pair: Pair, n: int = 1) -> list[Path]:
    """The pictures of one document beside its example; raises when either cannot be rendered or drawn."""
    import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

    rendered = [result_format.pdf_of(x) for x in (pair.draft, pair.example)]
    if None in rendered:
        raise RuntimeError("not rendered")
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-z0-9]+", "-", Path(pair.name).stem.lower()).strip("-")[:40] or "document"
    out = []
    with pymupdf.open(stream=rendered[0], filetype="pdf") as a, pymupdf.open(stream=rendered[1], filetype="pdf") as b:
        for name, left, right in pages(len(a), len(b)):
            sheet = pymupdf.open()
            page = sheet.new_page(width=2 * WIDE + GAP, height=LABEL + _tall((a, left), (b, right)))
            for doc, at, x, what in ((a, left, 0, "DRAFT"), (b, right, WIDE + GAP, "EXAMPLE")):
                said = (
                    f"{what}, page {at + 1} of {len(doc)}" if at is not None else f"{what}: it has {len(doc)} page(s)"
                )
                page.insert_text((x + 12, LABEL - 8), said, fontsize=13, fontname="hebo", color=(0.8, 0, 0))
                if at is not None:
                    box = pymupdf.Rect(x, LABEL, x + WIDE, page.rect.height)
                    page.show_pdf_page(box, doc, at)
                    page.draw_rect(box, color=(0.6, 0.6, 0.6), width=0.5)
            out.append(folder / f"{n}-{stem}-{name}.png")
            page.get_pixmap(matrix=pymupdf.Matrix(SCALE, SCALE), alpha=False).save(out[-1])
            sheet.close()
    return out


def _tall(*shown: tuple[Sequence, int | None]) -> float:  # type: ignore[type-arg]
    """The taller of two pages at one width."""
    return max(doc[at].rect.height * WIDE / doc[at].rect.width for doc, at in shown if at is not None)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("usage: python -m workrunner_adapters.page_pairs <draft.docx> <example.docx> <folder>")
        return 2
    draft, example, folder = (Path(a) for a in args)
    for path in write(folder, Pair(draft.name, draft.read_bytes(), example.read_bytes())):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["OPEN", "pages", "told", "write"]
