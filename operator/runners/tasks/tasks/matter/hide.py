"""The one way a detail is hidden in a PDF that goes out.

Each page with something to hide becomes one picture of the page as it prints, with the places painted in its dots, in a
new file. Nothing is under a place, and nothing of the line shows beside it: whoever asks says what and where, and the
size is worked out here, from the letters, to the whole height of the line. A page with nothing to hide is copied as it
is. What was made is read back from the finished file, and is not left behind where a letter is cut or a place is not
painted throughout."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from .asked import No, asked, boxes, opened, pdf
from .close_up import views
from .hidden import FOLDER, record_of
from .pdf import release

DPI, LEAST = 200, 100
DOTS = 40_000_000  # the largest picture made
INK = 48  # a dot this far from its paper (of 255) is ink: a scanner's grain is not
PALE = 20  # looked for first, where the paper is clean enough to tell: print at a tenth of black
RULED = 0.9  # a row or column that is ink for this much of its length is a ruled line, not a letter
MARGIN = 2.0  # points past the last letter, where the paper is blank
LINE = 14.0  # points a side may always move, however thin the place asked for: a line of print

Px = tuple[int, int, int, int]
Say = Callable[[str], object]


def _signed(doc: Any) -> bool:
    fields = (w for page in doc for w in page.widgets(types=[pymupdf.PDF_WIDGET_TYPE_SIGNATURE]) or ())
    return bool(doc.is_form_pdf) and any(doc.xref_get_key(w.xref, "V")[0] not in ("null", "undefined") for w in fields)


# -- the dots ---------------------------------------------------------------------------------------------------------


def _picture(page: Any) -> np.ndarray:
    """The page as it prints, grey unless it has colour: rows, columns, 1 or 3."""
    area = page.rect.width * page.rect.height * (DPI / 72) ** 2
    dpi = int(DPI * min(1.0, (DOTS / max(area, 1)) ** 0.5))
    if dpi < LEAST:
        raise No(f"page {page.number + 1} is too large to be made one picture that can be read.")
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, annots=True)
    dots = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * 3].reshape(pix.h, pix.w, 3)
    apart = dots.max(axis=2) - dots.min(axis=2)
    if np.count_nonzero(apart > 32) > apart.size / 10_000:
        return dots.copy()
    return np.asarray(np.rint(dots @ np.array([0.299, 0.587, 0.114])).astype(np.uint8))[:, :, None]


def _ink(grey: np.ndarray, box: Px, least: int = INK) -> np.ndarray:
    """The dots of ink round ``box``, told from the paper it lies on, dark or light; a lone speck is none. All the rest
    of the page counts as blank."""
    x0, y0, x1, y1 = box
    out = np.zeros(grey.shape, bool)
    reach = max(y1 - y0, x1 - x0, 20) + 20
    at = (slice(max(y0 - reach, 0), y1 + reach), slice(max(x0 - reach, 0), x1 + reach))
    near = grey[at].astype(int)
    paper = int(np.bincount(near.ravel(), minlength=256).argmax())
    ink = np.pad(np.abs(near - paper) > least, 1)
    beside = sum(np.roll(ink, (a, b), (0, 1)).astype(int) for a in (-1, 0, 1) for b in (-1, 0, 1))
    out[at] = (ink & (beside > 1))[1:-1, 1:-1]
    return out


def _line(ink: np.ndarray, box: Px, side: int, step: int = 1) -> str:
    """The row or column of dots ``step`` outside ``side`` (left, top, right, bottom) of ``box``: ``blank``, ``ruled`` or
    ``ink``. A ruled line that crosses it (the side of a form's box) is no ink of it."""
    x0, y0, x1, y1 = box
    at = (box[side] - step) if side < 2 else box[side] + step - 1
    if at < 0 or at >= ink.shape[1 - side % 2]:
        return "blank"  # the page's edge
    tall, wide = slice(max(y0 - 2, 0), y1 + 2), slice(max(x0 - 2, 0), x1 + 2)
    if side % 2:
        line, crossed = ink[at, x0:x1], ink[tall, x0:x1].mean(axis=0) >= RULED
    else:
        line, crossed = ink[y0:y1, at], ink[y0:y1, wide].mean(axis=1) >= RULED
    if line.mean() >= RULED:
        return "ruled"
    long = crossed if line.size > 8 * max(int(crossed.sum()), 1) else np.zeros_like(crossed)
    return "ink" if (line & ~long).any() else "blank"


def grown(ink: np.ndarray, box: Px, line: int) -> tuple[Px, bool]:
    """``box`` made to hold whole letters: each side out to the first blank row or column, up and down for the dots and
    accents beyond it too, by the box's own height or ``line`` at most, and a little more while the paper is blank. And
    whether every side found one. Sideways it stops between letters: what is named may be part of a number."""
    now, room = list(box), (max(box[3] - box[1], 6), max(box[3] - box[1], line))
    done = False
    while not done:
        done = True
        for side in (1, 3, 0, 2):
            while abs(now[side] - box[side]) < room[side % 2] and _line(ink, _px(now), side) != "blank":
                now[side] += 1 if side > 1 else -1
                done = False
        for side in (1, 3):
            if apart := _apart(ink, _px(now), side):
                now[side] += apart if side > 1 else -apart
                done = False
    whole = all(_line(ink, _px(now), side) == "blank" for side in range(4))
    for side in range(4):
        for _ in range(round(MARGIN * DPI / 72)):
            if _line(ink, _px(now), side) == _line(ink, _px(now), side, 2) == "blank":
                now[side] += 1 if side > 1 else -1
    h, w = ink.shape
    return (max(now[0], 0), max(now[1], 0), min(now[2], w), min(now[3], h)), whole


def _apart(ink: np.ndarray, box: Px, side: int) -> int:
    """How far above or below ``box`` a mark that belongs to its letters ends (the dot of an i, an accent), 0 for none.
    It is near and low, with paper beyond it; the next line of print is neither."""
    tall = box[3] - box[1]
    if _line(ink, box, side) != "blank" or not ink[box[1] : box[3], box[0] : box[2]].any():
        return 0
    rows = [_line(ink, box, side, n) == "ink" for n in range(1, tall * 3 // 5 + 3)]
    if True not in rows[: tall // 4 + 1]:
        return 0
    first = rows.index(True)
    after = rows[first:]
    low = after.index(False) if False in after else tall
    return first + low if low <= tall // 4 + 1 and not any(after[low : low + 2]) else 0


def _px(v: list[int]) -> Px:
    return v[0], v[1], v[2], v[3]


def _hide(page: Any, places: list[dict[str, Any]], before: list[dict[str, Any]]) -> tuple[np.ndarray, dict[str, Any]]:
    """The page's picture with its places painted, and what the record says of them."""
    dots, n = _picture(page), page.number + 1
    grey = dots.mean(axis=2).astype(np.uint8)
    h, w = grey.shape
    out = [dict(p) for p in before]
    for k, p in enumerate(places, 1):
        for b in boxes(page, p, f"page {n}, place {k}:"):
            box = _px([int(b[0] * w), int(b[1] * h), int(np.ceil(b[2] * w)), int(np.ceil(b[3] * h))])
            ink = _ink(grey, box)
            if "find" in p and not ink[box[1] : box[3], box[0] : box[2]].any():
                raise No(f"page {n}, place {k}: the words are not where the page's text says they are. Give a box.")
            line = round(LINE * w / page.rect.width)
            to, whole = grown(_ink(grey, box, PALE), box, line)
            if not whole:
                to, whole = grown(ink, box, line)
            cuts = " ".join(str(p.get("cuts") or "").split())
            if not whole and not cuts:
                raise No(f"page {n}, place {k}: something is cut by its edge. Make it larger. Where what it cuts is no part "
                         'of the detail (a stamp, a line drawn by hand), say what that is in the place\'s "cuts".')  # fmt: skip
            asks = "found by its words" if "find" in p else [round(v, 4) for v in b]
            say = {"asked": asks, "hidden": list(to), "why": " ".join(str(p["why"]).split())}
            say["grown"] = to[1] < box[1] - 6 or to[3] > box[3] + 6 or to[0] < box[0] - 6 or to[2] > box[2] + 6
            out.append(say | ({"cuts": cuts} if not whole else {}))
    for p in out:
        x0, y0, x1, y1 = p["hidden"]
        dots[y0:y1, x0:x1] = 0
    return dots, {"size": [w, h], "dpi": round(w / page.rect.width * 72), "places": out}


# -- the new file -----------------------------------------------------------------------------------------------------


def _link(link: dict[str, Any], page: Any, count: int) -> dict[str, Any] | None:
    place = pymupdf.Rect(link["from"]) * page.derotation_matrix
    if link.get("uri"):
        return {"kind": pymupdf.LINK_URI, "from": place, "uri": link["uri"]}
    if 0 <= int(link.get("page", -1)) < count:
        to = link.get("to") if isinstance(link.get("to"), pymupdf.Point) else pymupdf.Point(0, 0)
        return {"kind": pymupdf.LINK_GOTO, "from": place, "page": int(link["page"]), "to": to}
    return None


def _marks(doc: Any) -> list[list[Any]]:
    """The bookmarks, each a level at most below the one before: a file may have them otherwise, and none is lost."""
    out: list[list[Any]] = []
    for level, title, page, *_more in doc.get_toc():
        out.append([min(level, out[-1][0] + 1) if out else 1, title, page])
    return out


def _built(doc: Any, pictures: dict[int, np.ndarray]) -> bytes:
    new = pymupdf.open()
    try:
        n = 0
        while n < doc.page_count:
            if n + 1 in pictures:
                dots, size = pictures[n + 1], doc[n].rect
                space = pymupdf.csGRAY if dots.shape[2] == 1 else pymupdf.csRGB
                page = new.new_page(width=size.width, height=size.height)
                pix = pymupdf.Pixmap(space, dots.shape[1], dots.shape[0], dots.tobytes(), False)
                page.insert_image(page.rect, pixmap=pix)
                n += 1
                continue
            last = n
            while last + 1 < doc.page_count and last + 2 not in pictures:
                last += 1
            new.insert_pdf(doc, from_page=n, to_page=last, links=False, annots=True)  # a run at once: shared fonts once
            n = last + 1
        for n in range(doc.page_count):
            for link in [] if n + 1 in pictures else doc[n].get_links():
                if at := _link(link, doc[n], doc.page_count):
                    new[n].insert_link(at)
        if marks := _marks(doc):
            new.set_toc(marks)
        if labels := doc.get_page_labels():
            new.set_page_labels(labels)
        return bytes(new.tobytes(garbage=3, deflate=True))
    finally:
        new.close()
        release()


def _embedded(doc: Any, page: Any) -> np.ndarray:
    """The page's one picture, its dots as the file holds them."""
    pix = pymupdf.Pixmap(doc, page.get_images(full=True)[0][0])
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * pix.n].reshape(pix.h, pix.w, -1)


def unproven(data: bytes, record: dict[str, Any]) -> list[str]:
    """Why ``data`` does not hold what its record says of it: nothing for a file that hides what it says it does, whole.
    Read from the file's own objects."""
    no = [] if data.count(b"startxref") == 1 else ["it has an earlier revision"]
    doc = pdf(data)
    try:
        for name, said in record["pages"].items():
            page, on = doc[int(name) - 1], f"page {name}"
            drawn, images = page.get_bboxlog(), page.get_images(full=True)
            if [d[0] for d in drawn] != ["fill-image"] or len(images) != 1 or images[0][1]:
                no.append(f"{on} is not one picture and nothing else")
                continue
            if page.annot_xrefs() or page.get_links():
                no.append(f"{on} has a note, a field or a link")
            dots = _embedded(doc, page)
            if [dots.shape[1], dots.shape[0]] != said["size"]:
                no.append(f"{on} is not the picture that was made")
                continue
            grey = dots.mean(axis=2).astype(np.uint8)
            for k, p in enumerate(said["places"], 1):
                x0, y0, x1, y1 = box = _px(p["hidden"])
                if x0 >= x1 or y0 >= y1 or dots[y0:y1, x0:x1].any():
                    no.append(f"{on}, place {k} is not one colour throughout")
                elif not p.get("cuts") and not _whole(grey, box, said["places"]):
                    no.append(f"{on}, place {k} cuts a letter")
    finally:
        doc.close()
    return no


def _whole(grey: np.ndarray, box: Px, places: list[dict[str, Any]]) -> bool:
    """Whether nothing is cut at the edge of ``box``: the line of dots about it is blank, ruled, or another place."""
    grey = grey.copy()
    paper = int(np.bincount(grey.ravel(), minlength=256).argmax())
    for x0, y0, x1, y1 in (p["hidden"] for p in places):
        grey[y0:y1, x0:x1] = paper
    ink = _ink(grey, box)
    return all(_line(ink, box, side) != "ink" for side in range(4))


def hide(home: Path, source: Path, places: Path, say: Say) -> bool:
    """The verb: ``source`` with its places hidden, in ``<home>/hidden/``, and what was done said in words. False, and
    nothing made, where it cannot be done right."""
    try:
        for line in _made(home, source, places):
            say(line)
    except No as why:
        say(f"Nothing was made: {why}")
        return False
    return True


def _made(home: Path, source: Path, places: Path) -> list[str]:
    doc, data, text = opened(source, places)
    said, was = list[str](), record_of(home, data) or {"pages": {}}
    try:
        want, before = asked(text, doc.page_count), was["pages"]
        said += ["It was signed: the new file is not. Say so in the reply."] if _signed(doc) else []
        if doc.is_form_pdf:
            doc.bake(annots=False, widgets=True)
            said.append("Its fill-in fields are now fixed print: nobody can type in the new file.")
        pictures, pages = dict[int, np.ndarray](), dict[str, dict[str, Any]](before)
        for n, on in want.items():
            pictures[n], pages[str(n)] = _hide(doc[n - 1], on, before.get(str(n), {}).get("places", []))
            release()
        new, marks = _built(doc, pictures), [t for _l, t, _p in _marks(doc)]
    finally:
        doc.close()
    record: dict[str, Any] = {"source": source.name, "source_sha256": hashlib.sha256(data).hexdigest()}
    record |= {"pages": {k: pages[k] for k in sorted(pages, key=int)}, "proof": "ok"}
    if no := unproven(new, record):
        raise No(f"what was made does not pass its proof ({'; '.join(no)}). Run it once more, then say so.")
    return said + _kept(home, source, new, record, want, marks)


def _kept(home: Path, source: Path, new: bytes, record: dict[str, Any], want: dict[int, list[dict[str, Any]]],
          marks: list[str]) -> list[str]:  # fmt: skip
    """The file, its close-ups and its record written, the record last; and what to say."""
    folder = home / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    out, sha = folder / source.name, hashlib.sha256(new).hexdigest()
    said = [
        f"The new file is {out}, {max(len(new) // 1024, 1)} KB. Hand back that one, and change nothing in it after this."
    ]
    words = {" ".join(str(p["find"]).split()) for on in want.values() for p in on if "find" in p}
    with pdf(new) as doc:
        for name, page in record["pages"].items():
            for k, p in enumerate(page["places"], 1):
                (w, h), (x0, y0, x1, y1) = page["size"], p["hidden"]
                at = folder / f"{sha[:12]} page {name} place {k}"
                printed, held, _words = views(doc[int(name) - 1], (x0 / w, y0 / h, x1 / w, y1 / h), at)
                p |= {"printed": str(printed), "close_up": str(held[0])}
            count = len(page["places"])
            said.append(f"Page {name} is one picture, {count} {'place' if count == 1 else 'places'} hidden." if count
                        else f"Page {name} is one picture as it prints, nothing hidden on it.")  # fmt: skip
            said += [f"  Look at {p['close_up']} (what the file holds) and {p['printed']} (as it prints)"
                     + " (made larger than asked, to hold whole letters)" * p["grown"]
                     + (f" (its edge cuts {p['cuts']})" if p.get("cuts") else "") for p in page["places"]]  # fmt: skip
        still = [str(n + 1) for n in range(doc.page_count) if any(doc[n].search_for(w) for w in words)]
    if still:
        said.append(
            f"THE SAME WORDS are still on page {', '.join(still)}, not hidden: list those too if the rule holds there."
        )
    if any(w.casefold() in f"{source.stem}\n{chr(10).join(marks)}".casefold() for w in words):
        said.append("THE SAME WORDS are in the file's name or a bookmark: change that first, and run this again.")
    if marks:
        said += ["Its bookmarks are kept. Read each for what it gives away:", *(f"  {t}" for t in marks)]
    out.write_bytes(new)
    (folder / f"{sha}.json").write_text(json.dumps(record, indent=1))
    return said
