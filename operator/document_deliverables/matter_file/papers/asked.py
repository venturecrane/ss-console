"""What is asked of a page of a PDF: the file, and its places, each a box or words to find. :mod:`.hide` paints them and
:mod:`.close_up` looks at them."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pymupdf

from tasks import unopened

Box = tuple[float, float, float, float]


class No(ValueError):
    """Nothing was made, and why, in words for whoever asked."""


def pdf(data: bytes) -> Any:
    doc = pymupdf.open(stream=data, filetype="pdf")
    unopened.refuse_locked(doc)
    if not doc.is_pdf:
        raise ValueError("not a PDF")
    return doc


def opened(source: Path, places: Path) -> tuple[Any, bytes, str]:
    """The PDF opened, its bytes, and what the places file says."""
    try:
        data, text = source.read_bytes(), places.read_text()
        return pdf(data), data, text
    except (OSError, UnicodeDecodeError):
        raise No("the PDF or the places file is not there, or cannot be read.") from None
    except Exception:  # noqa: BLE001 - locked, broken, or no PDF
        raise No("the PDF does not open without a password, or is not a PDF.") from None


def asked(text: str, count: int, reasons: bool = True) -> dict[int, list[dict[str, Any]]]:
    """The places file, page by page: ``{"pages": {"3": [{"box": [l, t, r, b], "why": "..."}, {"find": "..."}], "7": []}}``.
    ``reasons``: each place must say why, and ``{"uncover": 2, "why": "..."}`` takes back the page's second of before."""
    try:
        pages = json.loads(text, object_pairs_hook=_once)["pages"]
        out = _once([(int(n), list(places)) for n, places in pages.items()])
    except No:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):
        raise No('the places file is not as asked for: {"pages": {"3": [{"box": [0.18, 0.18, 0.31, 0.20], "why": "..."}, '
                 '{"find": "exact words", "why": "..."}], "7": []}}.') from None  # fmt: skip
    if not out:
        raise No("the places file names no page.")
    for n, places in out.items():
        if not 1 <= n <= count:
            raise No(f"there is no page {n}: the PDF has {count}.")
        for k, p in enumerate(places, 1):
            _place(n, k, p, reasons)
    return dict(sorted(out.items()))


def _once(pairs: list[tuple[Any, Any]]) -> dict[Any, Any]:
    """The pairs as a dictionary, none of them written over by another."""
    for name, _v in pairs:
        if [n for n, _v in pairs].count(name) > 1:
            raise No(f'"{name}" is in the places file twice: list each page once, with all its places.')
    return dict(pairs)


def _place(n: int, k: int, p: Any, reasons: bool) -> None:
    where = f"page {n}, place {k}:"
    if reasons and isinstance(p, dict) and "uncover" in p:
        if not isinstance(p["uncover"], int) or not str(p.get("why") or "").strip() or "box" in p or "find" in p:
            raise No(f'{where} to uncover a place hidden before, give its number on the page as "uncover", and "why".')
        return
    if not isinstance(p, dict) or ("box" in p) == ("find" in p):
        raise No(f'{where} give a "box" or the words to "find", one of the two.')
    if reasons and not str(p.get("why") or "").strip():
        raise No(f'{where} give the reason in "why": the rule, the request or the law it follows.')
    if "find" in p:
        words = " ".join(str(p["find"]).split())
        if len(words) < 2:
            raise No(f"{where} it has no words to find.")
        if words.casefold() in f"{p.get('why') or ''} {p.get('cuts') or ''}".casefold():
            raise No(f"{where} the reason says what is to be hidden. Name the rule, never the detail.")
        return
    try:
        x0, y0, x1, y1 = map(float, p["box"])
    except (TypeError, ValueError):
        raise No(f"{where} a box is four numbers: left, top, right, bottom.") from None
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise No(f"{where} a box is left, top, right, bottom, each a share of the page as it is shown, from 0 to 1.")


def boxes(page: Any, place: dict[str, Any], where: str) -> list[Box]:
    """Where ``place`` is on the page, in shares of the page as it is shown: more than once where its words are."""
    if "find" not in place:
        x0, y0, x1, y1 = map(float, place["box"])
        return [(x0, y0, x1, y1)]
    w, h = page.rect.width, page.rect.height
    found = [(r * page.rotation_matrix).normalize() for r in page.search_for(" ".join(str(place["find"]).split()))]
    if not found:
        raise No(f'{where} the words to "find" are not in the page\'s text. Give a box.')
    return [(r.x0 / w, r.y0 / h, r.x1 / w, r.y1 / h) for r in found]
