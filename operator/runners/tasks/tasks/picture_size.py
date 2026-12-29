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


def _pictures(value: Any) -> int:
    if isinstance(value, dict):
        return 1 if value.get("type") == "image" else _pictures(value.get("content"))
    return sum(_pictures(v) for v in value) if isinstance(value, list | tuple) else 0


def _smaller(block: dict[str, Any], most: int) -> dict[str, Any]:
    """The block with its picture inside the limits; itself when it is already, or is none that can be read here."""
    source = block.get("source") or {}
    data = source.get("data")
    if source.get("type") != "base64" or not isinstance(data, str):
        return block
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(base64.b64decode(data))) as held:
            if max(held.size) <= most and len(data) <= ONE_B64:
                return block
            # upright first: which way up a photograph is stands in the file's own notes, which a new file has not
            upright = ImageOps.exif_transpose(held).convert("RGBA")
            drawn = Image.alpha_composite(Image.new("RGBA", upright.size, "white"), upright).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return block  # the API says what is wrong with it
    drawn.thumbnail((min(most, MANY_SIDE), min(most, MANY_SIDE)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    drawn.save(out, "JPEG", quality=92)
    small = {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(out.getvalue()).decode()}
    return {**block, "source": small}


def fit(params: dict[str, Any], log: Callable[[str], None]) -> dict[str, Any]:
    """``params`` with every picture inside the API's limits; the very same object when each is already."""
    messages = params.get("messages") or []
    most = MANY_SIDE if _pictures(messages) > MANY else ONE_SIDE
    drawn = 0

    def walk(value: Any) -> Any:
        nonlocal drawn
        if isinstance(value, list | tuple):
            return [walk(v) for v in value]
        if not isinstance(value, dict):
            return value
        if value.get("type") == "image":
            got = _smaller(value, most)
            drawn += got is not value
            return got
        return {**value, "content": walk(value["content"])} if isinstance(value.get("content"), list) else value

    held = walk(messages)
    if not drawn:
        return params
    log(f"  {drawn} picture(s) drawn smaller to fit the request")
    return {**params, "messages": held}


__all__ = ["MANY", "MANY_SIDE", "ONE_B64", "ONE_SIDE", "fit"]
