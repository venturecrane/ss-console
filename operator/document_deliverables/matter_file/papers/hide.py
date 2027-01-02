"""The one way a detail is hidden in a PDF that goes out.

Each page with something to hide becomes one picture of the page as it prints, with the places painted in its dots, in a
new file. Nothing is under a place, and nothing of the line shows beside it: whoever asks says what and where, and the
size is worked out here, from the letters, to the whole height of the line. A page with nothing to hide is copied as it
is. What was made is read back from the finished file, and is not left behind where a letter is cut or a place is not
painted throughout. What was hidden in a paper before stays hidden when it is run again (:mod:`.once_hidden`)."""

from __future__ import annotations

import hashlib
import io
import json
import zlib
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PIL import Image

from document_deliverables.matter_file.papers.asked import No, asked, boxes, opened, pdf
from document_deliverables.matter_file.papers.close_up import views
from document_deliverables.matter_file.papers.hidden import FOLDER
from document_deliverables.matter_file.papers.ink import LINE, fitted, letters, whole
from document_deliverables.matter_file.papers.kept import carried, changed, tidied
from document_deliverables.matter_file.papers.once_hidden import (
    SALT,
    dots_at,
    earlier,
    hashed,
    papers,
    places as places_of,
    salt,
    unsettled,
    words,
    words_under,
)
from document_deliverables.matter_file.papers.pdf import release
from document_deliverables.matter_file.papers.unhidden import DARK, holds

DPI, LEAST = 200, 100
DOTS = 40_000_000  # the largest picture made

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


def _hide(page: Any, places: list[dict[str, Any]], out: list[dict[str, Any]], dots: np.ndarray,
          grain: bytes) -> tuple[np.ndarray, dict[str, Any]]:  # fmt: skip
    """The page's picture ``dots`` with its places painted, those of before (``out``) among them, and what the record
    says of them."""
    n, said, old = page.number + 1, words(page), [p["hidden"] for p in out]
    grey = dots.mean(axis=2).astype(np.uint8)
    h, w = grey.shape
    for k, p in enumerate(places, 1):
        for b in boxes(page, p, f"page {n}, place {k}:"):
            box = (int(b[0] * w), int(b[1] * h), int(np.ceil(b[2] * w)), int(np.ceil(b[3] * h)))
            if "find" in p and not letters(grey, box)[box[1] : box[3], box[0] : box[2]].any():
                raise No(f"page {n}, place {k}: the words are not where the page's text says they are. Give a box.")
            near = box
            if "find" in p and box[2] - box[0] >= box[3] - box[1]:  # words' own box reaches into the line above
                third = (box[3] - box[1]) // 3
                near = (box[0], box[1] + third, box[2], box[3] - third)
            if any(x0 <= near[0] and y0 <= near[1] and near[2] <= x1 and near[3] <= y1 for x0, y0, x1, y1 in old):
                continue  # listed again, and hidden already
            line = round(LINE * w / page.rect.width)
            how = fitted(grey, near, line, [q["hidden"] for q in out])
            to = how["hidden"]
            cuts = " ".join(str(p.get("cuts") or "").split())
            if not how["whole"] and not cuts:
                raise No(f"page {n}, place {k}: something is cut by its edge. Make it larger. Where what it cuts is no part "
                         'of the detail (a stamp, a line drawn by hand), say what that is in the place\'s "cuts".')  # fmt: skip
            asks = "found by its words" if "find" in p else [round(v, 4) for v in b]
            say = {"asked": asks, "why": " ".join(str(p["why"]).split())} | how
            say["grown"] = to[1] < box[1] - 6 or to[3] > box[3] + 6 or to[0] < box[0] - 6 or to[2] > box[2] + 6
            say["under"] = dots_at(grain, dots, to)
            say["words"] = words_under(grain, said, (to[0] / w, to[1] / h, to[2] / w, to[3] / h))
            out.append(say | ({"cuts": cuts} if cuts else {}))
    for p in out:
        x0, y0, x1, y1 = p["hidden"]
        dots[y0:y1, x0:x1] = 0
    return dots, {"size": [w, h], "dpi": round(w / page.rect.width * 72), "places": out,
                  "words": sorted({hashed(grain, word) for word, _at, _line in said})}  # fmt: skip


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


def _stored(dots: np.ndarray, exact: bool) -> dict[str, Any]:
    """The painted dots as they go into the file: a photograph's packing where that is smaller, which a page scanned in
    colour needs to stay a size that can be sent. The bars are in the dots by then, so nothing under one is packed."""
    h, w, n = dots.shape
    if not exact:
        packed = io.BytesIO()
        Image.fromarray(dots[:, :, 0] if n == 1 else dots).save(packed, "JPEG", quality=90, subsampling=0)
        if packed.tell() < len(zlib.compress(dots.tobytes(), 6)):
            return {"stream": packed.getvalue()}
    return {"pixmap": pymupdf.Pixmap(pymupdf.csGRAY if n == 1 else pymupdf.csRGB, w, h, dots.tobytes(), False)}


def _built(doc: Any, pictures: dict[int, np.ndarray], exact: Collection[int] = ()) -> bytes:
    """The new file: ``pictures`` in place of their pages, those of ``exact`` dot for dot, and the other pages copied."""
    new = pymupdf.open()
    try:
        n = 0
        while n < doc.page_count:
            if n + 1 in pictures:
                dots, size = pictures[n + 1], doc[n].rect
                page = new.new_page(width=size.width, height=size.height)
                page.insert_image(page.rect, **_stored(dots, n + 1 in exact))
                n += 1
                continue
            last = n
            while last + 1 < doc.page_count and last + 2 not in pictures:
                last += 1
            new.insert_pdf(doc, from_page=n, to_page=last, links=False, annots=True)  # a run at once: shared fonts once
            n = last + 1
        tidied(new, [n for n in range(doc.page_count) if n + 1 not in pictures])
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
        no += carried(doc)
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
            grey, bars = dots.mean(axis=2).astype(np.uint8), [q["hidden"] for q in said["places"]]
            for k, p in enumerate(said["places"], 1):
                x0, y0, x1, y1 = box = p["hidden"]
                if x0 >= x1 or y0 >= y1 or dots[y0:y1, x0:x1].max() > DARK:
                    no.append(f"{on}, place {k} is not one colour throughout")
                elif p["whole"] and not whole(grey, p, bars):
                    no.append(f"{on}, place {k} cuts a letter")
    finally:
        doc.close()
    return no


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


def _before(page: Any, was: dict[str, Any] | None, sure: bool, on: list[dict[str, Any]], grain: bytes
            ) -> tuple[np.ndarray, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """The page's picture, and the places hidden on it before: those that stay, those taken back now, and those that are
    ``lost``, where the paper has changed since. ``sure``: it has not."""
    dots, n = _picture(page), page.number + 1
    old = [dict(p) for p in ((was or {"pages": {}})["pages"].get(str(n)) or {"places": []})["places"]]
    back = {p["uncover"]: " ".join(str(p["why"]).split()) for p in on if "uncover" in p}
    if wrong := [k for k in back if not 1 <= k <= len(old)]:
        raise No(f"page {n}: no place {wrong[0]} was hidden on it before.")
    freed = [{"page": n, "was": p["why"], "why": back[k], "under": p["under"], "words": p["words"]}
             for k, p in enumerate(old, 1) if k in back]  # fmt: skip
    left = [p for k, p in enumerate(old, 1) if k not in back]
    stay = [p for p in left if sure or dots_at(grain, dots, p["hidden"]) == p["under"]]
    return dots, stay, freed, [p | {"page": n} for p in left if p not in stay]


def _made(home: Path, source: Path, places: Path) -> list[str]:
    doc, data, text = opened(source, places)
    said, (was, copy), sha = list[str](), earlier(home, source, data), hashlib.sha256(data).hexdigest()
    try:
        want, sure = asked(text, doc.page_count), copy or bool(was and was["source_sha256"] == sha)
        if was and places_of(was) and not any(want.values()):
            raise No(f"places are hidden in this paper, and {was['file']} stays as it is. Where the whole paper was asked "
                     "for as well, copy it under a name of its own and run this on that.")  # fmt: skip
        if copy and any("uncover" in p for on in want.values() for p in on):
            raise No(
                f"nothing is under a place in the hidden copy. To uncover one, run it on {(was or {})['source_path']}."
            )
        said += ["It was signed: the new file is not. Say so in the reply."] if _signed(doc) else []
        if doc.is_form_pdf:
            doc.bake(annots=False, widgets=True)
            said.append("Its fill-in fields are now fixed print: nobody can type in the new file.")
        grain, pictures = salt(home), dict[int, np.ndarray]()
        pages, freed, fresh = dict[str, dict[str, Any]](), list[dict[str, Any]](), list[dict[str, Any]]()
        old = {int(n): page for n, page in was["pages"].items() if sure or page["places"]} if was else {}
        lost = [p | {"page": n} for n, page in old.items() if n > doc.page_count for p in page["places"]]
        for n in sorted({*want, *(n for n in old if n <= doc.page_count)}):
            if copy and n not in want:
                pages[str(n)] = old[n]  # it is that picture already
                continue
            dots, stay, back, gone = _before(doc[n - 1], was, sure, want.get(n, []), grain)
            lost, freed, kept = lost + gone, freed + back, len(stay)
            on = [p for p in want.get(n, []) if "uncover" not in p]
            pictures[n], pages[str(n)] = _hide(doc[n - 1], on, stay, dots, grain)
            fresh += pages[str(n)]["places"][kept:]
            if copy and n in old:
                pages[str(n)]["words"] = old[n]["words"]  # the picture has none
            release()
        new, turned = _whole_file(doc, pictures, pages, grain)
        said += [f"Page {n} would not have printed as it does, or would have brought hidden parts along: it is a picture "
                 "too, and its words cannot be copied." for n in turned]  # fmt: skip
        marks = [t for _l, t, _p in _marks(doc)]
    finally:
        doc.close()
    record: dict[str, Any] = {"source_path": was["source_path"] if was else str(source.resolve())}
    record |= {"source": Path(record["source_path"]).name}
    record |= {"source_sha256": was["source_sha256"] if was and copy else sha}
    record |= {"pages": {k: pages[k] for k in sorted(pages, key=int)}, "proof": "ok"}
    past = was or {"lost": [], "uncovered": []}
    record |= {"lost": unsettled([*past["lost"], *lost], fresh)}
    record |= {"uncovered": unsettled([*past["uncovered"], *freed], fresh)}
    if no := unproven(new, record):
        raise No(f"what was made does not pass its proof ({'; '.join(no)}). Run it once more, then say so.")
    others = [r for r in papers(home) if r["source_path"] != record["source_path"]]
    record["beside"] = [r["file"] for r in others if holds(home, new, r)]
    said += [f"Page {p['page']}: a place hidden before ({p['why']}) is NOT hidden now: the paper changed there. Find it, and "
             "hide it again if it still shows." for p in record["lost"]]  # fmt: skip
    said += [f"Page {p['page']}: a place hidden before ({p['was']}) is uncovered: {p['why']}." for p in freed]
    said += [f"A page of it is one that places are hidden on in {at}: see that what was hidden there may show here."
             for at in record["beside"]]  # fmt: skip
    return said + _kept(home, source, was, new, record, want, marks, grain)


def _whole_file(doc: Any, pictures: dict[int, np.ndarray], pages: dict[str, Any], grain: bytes
                ) -> tuple[bytes, list[int]]:  # fmt: skip
    """The new file, and the pages nobody named that had to be made pictures as well: put into ``pages``."""

    def built() -> bytes:
        pale = [int(n) for n, page in pages.items() if any(p["pale"] for p in page["places"])]
        return _built(doc, pictures, pale)

    new = built()
    with pdf(new) as made:
        turned = [n + 1 for n in changed(doc, made, [n for n in range(doc.page_count) if n + 1 not in pictures])]
    release()
    for n in turned:
        was = pages.get(str(n)) or {"places": []}
        pictures[n], now = _hide(doc[n - 1], [], was["places"], _picture(doc[n - 1]), grain)
        pages[str(n)] = now | ({"words": was["words"]} if "words" in was else {})
    return (built() if turned else new), turned


def _kept(home: Path, source: Path, was: dict[str, Any] | None, new: bytes, record: dict[str, Any],
          want: dict[int, list[dict[str, Any]]], marks: list[str], grain: bytes) -> list[str]:  # fmt: skip
    """The file, its close-ups and its record written, the record last; and what to say."""
    folder = home / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SALT).write_bytes(grain)
    out, sha, n = Path(was["file"]) if was else folder / source.name, hashlib.sha256(new).hexdigest(), 1
    while not was and str(out) in {r["file"] for r in papers(home)}:  # another paper of the same name keeps its own
        n += 1
        out = folder / f"{source.stem} ({n}){source.suffix}"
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
                     + " (NOTHING WAS PRINTED THERE: see that it is the right place)" * p["blank"]
                     + " (IT ALSO COVERS something beside the place or on another line: see that it may go)" * p["more"]
                     + (f" (cut or crossed at its edge: {p['cuts']})" if p.get("cuts") else "") for p in page["places"]]  # fmt: skip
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
    (folder / f"{sha}.pdf").write_bytes(new)  # known again wherever the other is moved to
    record |= {"file": str(out), "file_sha256": sha}
    (folder / f"{sha}.json").write_text(json.dumps(record, indent=1))
    return said
