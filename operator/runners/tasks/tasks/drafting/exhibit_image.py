"""A picture placed in an exhibit (a photograph, a screenshot, a fax or scan saved as a picture), as a PDF. $0.

WHY (2026-12-16): a delivered set left out the photographs its plan called for. They were picture files; MuPDF opens
some of them, as a page the size of the picture (a phone photograph came out 31 by 41 inches), gives only the first
page of a multi-page TIFF, and does not open an iPhone's HEIC at all.

THE PICTURE KEEPS ITS PIXELS; the page is what is sized. Each picture is drawn whole and upright (its own orientation
mark followed) inside the margins of a Letter page turned to its shape, in the proportions its own resolution gives it
(a fax has twice as many dots across as down). A photograph's JPEG goes in byte for byte. A picture more than
:data:`LONG` times as tall as it is wide (a long screenshot) is cut into pages that repeat :data:`OVERLAP` of each
other, so it can be read on paper. The same file always makes the same bytes, so a page read once is found again.

A page Pillow cannot read is drawn by MuPDF; one that cannot be read whole is said (:func:`notes`), and the pages after
it still come. Top-level imports are the standard library's: the workspace adapters load this file by its path.
"""

from __future__ import annotations

import importlib.util
import io
import json
import math
from pathlib import Path
from typing import Any, NamedTuple

DIR = "exhibit-image"
LETTER, MARGIN = (612.0, 792.0), 36.0
LONG, OVERLAP = 3.0, 0.05
#: A picture larger than twice this many pixels is refused, by Pillow's own guard against a file made to fill memory.
MAX_PIXELS = 200_000_000
#: The kinds whose file holds pages; any other's further frames are an animation or a phone's depth map.
PAGED = frozenset({"TIFF", "HEIF"})
#: The brands a HEIC's header names.
_HEIC = frozenset({b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"})
#: An EXIF orientation that is only a turn: how far ``insert_image`` turns it back. The mirrored ones are redrawn.
_TURN = {1: 0, 3: 180, 6: 270, 8: 90}
#: :func:`notes`: a page drawn as far as its file could be read, one nothing of which could, and the first picture of a
#: file that moves (an animated GIF), whose others are not pages.
PART, LOST, FIRST = "part", "lost", "first"


class Frame(NamedTuple):
    """One picture of the file, upright: its pixels, and its height in units of its pixel width."""

    width: int
    height: int
    tall: float

    def cuts(self) -> list[tuple[int, int]]:
        """The rows of each page it makes: one page, or a long picture's, each twice as tall as it is wide."""
        if self.tall <= LONG * self.width:
            return [(0, self.height)]
        each = round(2 * self.width * self.height / self.tall)
        step = max(1, round(each * (1 - OVERLAP)))
        count = 1 + math.ceil(max(0, self.height - each) / step)
        return [(i * step, min(self.height, i * step + each)) for i in range(count)]


def _open(path: Path) -> Any:
    from PIL import Image

    try:
        import pillow_heif  # pyright: ignore[reportMissingImports] - the tasks venv has it

        pillow_heif.register_heif_opener()
    except ImportError:
        pass  # a venv from before this pin: every other picture still opens, and a HEIC is refused by name
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    return Image.open(path)


def _measured(im: Any) -> Frame:
    across, down = im.info.get("dpi") or im.info.get("resolution") or (1, 1)
    ratio = float(across) / float(down) if across and down else 1.0
    w, h = im.size
    if int(im.getexif().get(0x0112) or 1) >= 5:  # shown on its side
        w, h = (w, h) if im.format == "TIFF" else (h, w)  # Pillow gives a TIFF's size already turned, its dots not
        ratio = 1 / ratio
    return Frame(w, h, h * (ratio if 0.25 <= ratio <= 4 else 1.0))


def _by_pillow(path: Path) -> list[Frame | None]:
    out: list[Frame | None] = []
    with _open(path) as im:
        for n in range(int(getattr(im, "n_frames", 1)) if im.format in PAGED else 1):
            try:
                im.seek(n)
                out.append(_measured(im))
            except Exception:  # noqa: BLE001 - one page Pillow cannot read: MuPDF is asked for it, the next still comes
                out.append(None)
    return out


def _by_mupdf(path: Path) -> list[Frame | None]:
    import pymupdf

    out: list[Frame | None] = []
    with pymupdf.open(str(path)) as doc:
        if (doc.metadata or {}).get("format") != "Image":
            return []
        for page in doc:
            info = page.get_image_info()
            w, h = (info[0]["width"], info[0]["height"]) if info else (0, 0)
            if page.rect.width and (w > h) != (page.rect.width > page.rect.height) and w != h:
                w, h = h, w  # MuPDF turned it upright
            drawable = 0 < w * h <= 2 * MAX_PIXELS  # Pillow's own limit, which refused the file before this was asked
            out.append(Frame(w, h, w * page.rect.height / page.rect.width) if drawable else None)
    return out


def _frames(path: Path) -> list[Frame | None]:
    """The file's pictures, by Pillow, and by MuPDF for any Pillow cannot read; [] when it is no picture."""
    got: list[list[Frame | None]] = []
    for ask in (_by_pillow, _by_mupdf):
        try:
            got.append(ask(path))
        except Exception:  # noqa: BLE001 - not a picture, a damaged one, or no library here: the other is asked
            got.append([])
        if got == [got[0]] and len(got[0]) == 1 and got[0][0] is not None:
            return got[0]  # one picture, read
    pillow, mupdf = got
    return [(pillow[n] if n < len(pillow) else None) or (mupdf[n] if n < len(mupdf) else None)
            for n in range(max(len(pillow), len(mupdf)))]  # fmt: skip


def pages(path: Path) -> int | None:
    """The pages a picture file makes; None when it is no picture this can open."""
    frames = _frames(path)
    return sum(len(f.cuts()) if f else 1 for f in frames) if any(frames) else None


def unread_heic(path: Path) -> bool:
    """Whether the file is an iPhone's HEIC, by its first bytes, and this Python has no reader for one."""
    try:
        with Path(path).open("rb") as fh:
            head = fh.read(12)
    except OSError:
        return False
    return head[4:8] == b"ftyp" and head[8:12] in _HEIC and importlib.util.find_spec("pillow_heif") is None


def _moves(path: Path) -> bool:
    """Whether the file holds further pictures that are no pages; a phone's depth map (MPO) is no picture."""
    try:
        with _open(path) as im:
            return im.format not in (*PAGED, "MPO") and int(getattr(im, "n_frames", 1)) > 1
    except Exception:  # noqa: BLE001 - not read by Pillow: it has the pages MuPDF gave
        return False


# ---- drawing --------------------------------------------------------------------------------
def _upright(im: Any) -> Any:
    from PIL import Image, ImageOps

    if im.mode.startswith(("I", "F")):
        raise ValueError("a 16-bit picture, which Pillow would clip to white")
    im = ImageOps.exif_transpose(im)
    if "A" in im.getbands() or "transparency" in im.info:
        im = im.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")
    if im.mode in ("1", "L", "RGB"):
        return im
    im.info.pop("icc_profile", None)  # it describes the colours converted from
    return im.convert("RGB")


def _drawn_by_mupdf(path: Path, n: int, frame: Frame) -> tuple[Any, str | None]:
    """The picture as MuPDF draws it, and what of it is missing (:data:`PART`, :data:`LOST`)."""
    import pymupdf
    from PIL import Image

    try:
        pymupdf.TOOLS.reset_mupdf_warnings()
        with pymupdf.open(str(path)) as doc:
            rect = doc[n].rect
            zoom = pymupdf.Matrix(frame.width / rect.width, frame.height / rect.height)
            pix = doc[n].get_pixmap(matrix=zoom, colorspace=pymupdf.csRGB, alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), bytes(pix.samples))
    except Exception:  # noqa: BLE001 - neither library draws it: said, and the next page still comes
        return None, LOST
    if not pymupdf.TOOLS.mupdf_warnings():
        return im, None
    return im, LOST if all(lo == hi for lo, hi in im.getextrema()) else PART


def _picture(path: Path, n: int, frame: Frame) -> tuple[bytes | Any, int, str | None]:
    """The picture's own JPEG and the turn it needs, or the picture read upright; and what of it is missing."""
    try:
        with _open(path) as im:
            im.seek(n)
            turn = _TURN.get(int(im.getexif().get(0x0112) or 1))
            if im.format in ("JPEG", "MPO") and im.mode in ("L", "RGB") and turn is not None and len(frame.cuts()) == 1:
                im.draft(im.mode, (im.width // 8, im.height // 8))
                im.load()  # read through once, small: a cut-off file raises
                return Path(path).read_bytes(), turn, None
            lossy = im.format == "HEIF"
            im = _upright(im)
            im.load()
            im.info["lossy"] = lossy
            return im, 0, None
    except Exception:  # noqa: BLE001 - what Pillow cannot read, MuPDF draws
        im, missing = _drawn_by_mupdf(path, n, frame)
        return im, 0, missing


def _bytes(im: Any, info: dict[str, Any]) -> bytes:
    out = io.BytesIO()
    icc = info.get("icc_profile")
    if info.get("lossy"):  # a HEIC is eight times smaller than the same pixels unpacked
        im.save(out, "JPEG", quality=95, subsampling=0, icc_profile=icc)
    else:
        im.save(out, "PNG", compress_level=1, icc_profile=icc)
    return out.getvalue()


def _draw(doc: Any, frame: Frame, rows: tuple[int, int], got: Any, turn: int) -> None:
    import pymupdf

    cut = rows != (0, frame.height)  # a piece of a long picture: every piece at one size, from the top of its page
    tall = frame.tall * (rows[1] - rows[0]) / frame.height
    w, h = LETTER if cut or tall >= frame.width else LETTER[::-1]
    page = doc.new_page(width=w, height=h)
    if got is None:
        return  # a page nothing of which could be read: it keeps its number, and is never put in an exhibit
    scale = min(
        (w - 2 * MARGIN) / frame.width, (h - 2 * MARGIN) / (2 * frame.width if cut else tall), 1.0
    )  # never blown up past 72 dots an inch
    pw, ph = frame.width * scale, tall * scale
    x, y = (w - pw) / 2, MARGIN if cut else (h - ph) / 2
    stream = got
    if not isinstance(stream, bytes):
        piece = got.crop((0, rows[0], got.width, rows[1])) if cut else got
        stream = _bytes(piece, got.info)
    page.insert_image(pymupdf.Rect(x, y, x + pw, y + ph), stream=stream, rotate=turn, keep_proportion=False)


def as_pdf(data: Path, fid: str, path: Path) -> Path | None:
    """The picture's pages as a PDF (made once, kept in the task's data); None when it is no picture this can open."""
    out = Path(data) / DIR / f"{fid}.pdf"
    if out.is_file():
        return out
    frames = _frames(path)
    if not any(frames):
        return None
    import pymupdf

    said: dict[int, str] = {1: FIRST} if _moves(path) else {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        for n, frame in enumerate(frames):
            got, turn, missing = _picture(path, n, frame) if frame else (None, 0, LOST)
            frame = frame or Frame(1, 1, 1.0)
            for rows in frame.cuts():
                _draw(doc, frame, rows, None if missing == LOST else got, turn)
                said |= {len(doc): missing} if missing else {}
        part = out.with_suffix(".part")
        doc.save(str(part), no_new_id=True, deflate=True, deflate_images=True)
    out.with_suffix(".json").write_text(json.dumps(said), encoding="utf-8")
    part.replace(out)
    return out


def notes(made: Path) -> dict[int, str]:
    """The pages of a PDF :func:`as_pdf` made that are not all the file holds: page -> :data:`PART`, :data:`LOST` or
    :data:`FIRST`."""
    side = made.with_suffix(".json")
    return {int(n): str(w) for n, w in json.loads(side.read_text(encoding="utf-8")).items()} if side.is_file() else {}


__all__ = ["DIR", "FIRST", "LOST", "PART", "as_pdf", "notes", "pages", "unread_heic"]
