"""No picture goes out larger than the Messages API takes: one that is, is drawn smaller first.

Every paid call passes ``request_size.fit``, alone and in a batch, and that is where this is asked. A request with
more than ``MANY`` pictures is refused whole (HTTP 400) when any side of any one of them is over the API's limit for
such requests; a loose photograph from a phone is sent as the file it is, so it is over it. A request the API would
take as it stands is not touched, so its bytes, its cached prefix and its price stay what they were.

The limits: https://platform.claude.com/docs/en/build-with-claude/vision (read 2026-12-29).
"""

from __future__ import annotations

import base64
import io
from collections.abc import Callable
from typing import Any

#: More pictures than this in one request, and each is held to a smaller size.
MANY = 20
#: The longest side one may have then. The page said 3,000 on 2026-12-29 and 2,000 to an earlier reader; the records'
#: own page pictures are drawn at 2,000 at most (stages/vision.py), so a photograph is held to what a page is.
MANY_SIDE = 2_000
#: The longest side, and the most characters of base64, of any picture at all.
ONE_SIDE, ONE_B64 = 8_000, 10_000_000
#: The most bytes of pixels a picture may take while it is drawn smaller: a Machine that does it has 1 to 2 GB.
MOST_MEMORY = 400_000_000


def _pictures(value: Any) -> int:
    if isinstance(value, dict):
        return 1 if value.get("type") == "image" else _pictures(value.get("content"))
    return sum(_pictures(v) for v in value) if isinstance(value, list | tuple) else 0


def _opened(data: bytes) -> Any:
    """The picture, its pixels not yet read. A JPEG is opened as one by name, so Pillow's own limit on pixels is not
    asked of it (``_affordable`` is); its end mark is added, so one that was cut short reads as far as it goes."""
    from PIL import Image, JpegImagePlugin

    if data[:3] == b"\xff\xd8\xff":
        return JpegImagePlugin.JpegImageFile(io.BytesIO(data + b"\xff\xd9"))
    return Image.open(io.BytesIO(data))


def _affordable(held: Any) -> None:
    """Raises where reading the pixels could fill the Machine's memory. A JPEG is read at down to an eighth of its
    size (``thumbnail``), unless it is progressive: that one is held whole while it is read."""
    if held.format == "JPEG":
        each = 6 if held.info.get("progressive") else 0
    else:
        each = 8 if _clear(held) else {"1": 2, "L": 1}.get(held.mode, 4)
    if held.width * held.height * each > MOST_MEMORY:
        raise ValueError(f"{held.width} by {held.height} is too large to open here")


def _clear(held: Any) -> bool:
    return held.mode in ("P", "PA", "LA", "La", "RGBA", "RGBa") or "transparency" in held.info


def _eight_bits(held: Any) -> Any:
    """A greyscale of more than 8 bits a dot with its own range kept: converted as it is, all but black goes white."""
    high = held.getextrema()[1]
    top = 65_535 if held.mode == "I;16" else next((t for t in (1, 255, 65_535) if high <= t), high)
    return held.convert("F").point(lambda v: v * (255 / top) + 0).convert("L")


def _drawn(held: Any) -> Any:
    """The picture on white paper, upright, no side of it over ``MANY_SIDE``."""
    from PIL import Image, ImageOps

    try:  # which way up a photograph is stands in the file's own notes, which a new file has not
        turned = held.getexif().get(0x0112)
    except Exception:  # noqa: BLE001 - damaged notes raise anything: the picture as it is stored
        turned = None
    if held.mode == "1":
        held = held.convert("L")
    elif held.mode[0] in "IF":
        held = held if held.mode in ("I;16", "I", "F") else held.convert("I")  # the others ``thumbnail`` does not take
    elif _clear(held):
        held = held.convert("RGBA")
    held.thumbnail((MANY_SIDE, MANY_SIDE), Image.Resampling.LANCZOS)
    if held.mode[0] in "IF":
        held = _eight_bits(held)
    if held.mode == "RGBA":
        held = Image.alpha_composite(Image.new("RGBA", held.size, "white"), held)
    drawn = held.convert("RGB")
    drawn.info = {}  # a photograph's notes could turn it a second time
    drawn.getexif()[0x0112] = turned
    return ImageOps.exif_transpose(drawn)


def _smaller(block: dict[str, Any], most: int) -> dict[str, Any]:
    """The block with its picture inside the limits; itself when it is already."""
    source = block.get("source") or {}
    data = source.get("data")
    if source.get("type") != "base64" or not isinstance(data, str):
        return block
    with _opened(base64.b64decode(data)) as held:
        if max(held.size) <= most and len(data) <= ONE_B64:
            return block
        _affordable(held)
        out = io.BytesIO()
        _drawn(held).save(out, "JPEG", quality=92)
    small = {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(out.getvalue()).decode()}
    return {**block, "source": small}


def fit(params: dict[str, Any], log: Callable[[str], None]) -> dict[str, Any]:
    """``params`` with every picture inside the API's limits; the very same object when each is already. Never raises
    for a picture: one that cannot be drawn smaller is said in the log and sent as it is, for the API to answer."""
    messages = params.get("messages") or []
    most = MANY_SIDE if _pictures(messages) > MANY else ONE_SIDE
    drawn, left = 0, []

    def walk(value: Any) -> Any:
        nonlocal drawn
        if isinstance(value, list | tuple):
            return [walk(v) for v in value]
        if not isinstance(value, dict):
            return value
        if value.get("type") == "image":
            try:
                got = _smaller(value, most)
            except Exception as exc:  # noqa: BLE001 - whatever a damaged file raises
                left.append(f"{type(exc).__name__}: {str(exc).split('<')[0][:80]}")  # no address in memory
                return value
            drawn += got is not value
            return got
        return {**value, "content": walk(value["content"])} if isinstance(value.get("content"), list) else value

    held = walk(messages)
    if left:
        log(f"  {len(left)} picture(s) could not be drawn smaller, sent as they are: {'; '.join(sorted(set(left)))}")
    if not drawn:
        return params
    log(f"  {drawn} picture(s) drawn smaller to fit the request")
    return {**params, "messages": held}


__all__ = ["MANY", "MANY_SIDE", "ONE_B64", "ONE_SIDE", "fit"]
