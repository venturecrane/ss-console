"""The box read: one closed answer per checkbox, for form pages the pixel read cannot read.

WHY (2026-12-02). Eight discovery requests on file had a served form
interrogatory set whose checks were drawn on a page the $0 pixel read
(``checkbox.py``) could not register (a print scanned back in, a page saved
slightly turned, a mark lighter than the threshold). The pixel read was the
falsifier in the three-source agreement (``reader.reconcile``), so with it
blind the set was held for SMD every time, and a person read the boxes by hand.

This read takes the pixel read's place on exactly those pages, and code owns
every decision in it:

* the keys asked are fixed by code: every box the catalogue puts on that form
  page (``page_items``), never a list the model chooses;
* the model returns, per key, one value from a closed list (``VALUES``):
  checked, not checked, or cannot tell. Any other reply shape is a failed read;
* control boxes with a known answer ride in every call: a control page code
  draws (``control_image``), some boxes marked (an X, a check or a filled box),
  some empty, chosen by a seed. A call whose answer misses ANY control is
  refused, and so is its whole page; a refused page is asked once more with
  new controls (``ATTEMPTS``) and then left unread;
* "cannot tell" on any key leaves that key unread. ``reader.reconcile`` then
  holds the set for SMD exactly as before: nothing here guesses a box.

Its cost is projected before any call (``plan_tokens``). Nothing here names a
firm, a client or a matter.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from .catalog import Catalogue
from .checkbox import geometry, gray

STAGE = "form_read_boxes"
CHECKED, NOT_CHECKED, CANNOT_TELL = "checked", "not_checked", "cannot_tell"
VALUES = (CHECKED, NOT_CHECKED, CANNOT_TELL)
#: Each page is asked at most this many times (a refused call is asked again with new controls).
ATTEMPTS = 2
#: Control boxes per call, half of them marked.
CONTROLS = 6
MAX_TOKENS = 900
#: Input tokens one page image costs at most (a 150 dpi page is resized to the
#: model's largest image, about 1,600 tokens), and the instruction's tokens.
IMAGE_TOKENS = 1_600
TEXT_TOKENS = 700
MARKS = ("x", "check", "fill")
#: The control page: letter size, in points, and where its boxes sit.
_PAGE = (612.0, 792.0)
_BOX = 9.0


class ReplyError(ValueError):
    """A box read reply that is not one closed value for each key asked."""


@dataclass(frozen=True)
class Control:
    """One control box: its key ("K1"), and the mark code drew in it ("" = empty)."""

    key: str
    mark: str

    @property
    def answer(self) -> str:
        return CHECKED if self.mark else NOT_CHECKED


def controls_for(seed: str) -> list[Control]:
    """``CONTROLS`` control boxes, exactly half marked, which and how chosen by
    ``seed`` (the same seed always gives the same controls)."""
    rng = random.Random(int(hashlib.sha256(seed.encode()).hexdigest()[:16], 16))
    marked = set(rng.sample(range(CONTROLS), CONTROLS // 2))
    return [Control(f"K{i + 1}", rng.choice(MARKS) if i in marked else "") for i in range(CONTROLS)]


def control_image(controls: Sequence[Control], dpi: int = 150) -> Any:
    """The control page as a grayscale image: each key printed beside a box the
    size of the form's checkbox, its mark drawn by code."""
    import pymupdf

    from ...matter import pdf as matter_pdf

    doc = pymupdf.open()
    page = doc.new_page(width=_PAGE[0], height=_PAGE[1])
    page.insert_text((72, 72), "CONTROL PAGE: boxes drawn for this check, not part of any served paper", fontsize=10)
    for i, c in enumerate(controls):
        x, y = 120.0 + (i % 2) * 220.0, 130.0 + (i // 2) * 90.0
        page.insert_text((x - 30, y + _BOX - 1), c.key, fontsize=9)
        r = pymupdf.Rect(x, y, x + _BOX, y + _BOX)
        page.draw_rect(r, color=(0, 0, 0), width=0.6)
        if c.mark == "x":
            page.draw_line(r.tl + (1.5, 1.5), r.br - (1.5, 1.5), width=1.1)
            page.draw_line(r.tr + (-1.5, 1.5), r.bl + (1.5, -1.5), width=1.1)
        elif c.mark == "check":
            page.draw_polyline([r.tl + (1.5, 5.0), r.tl + (3.8, 7.6), r.tr + (-1.2, 1.2)], width=1.1)
        elif c.mark == "fill":
            page.draw_rect(r + (1.5, 1.5, -1.5, -1.5), color=(0, 0, 0), fill=(0, 0, 0), width=0)
    data = doc.tobytes()
    doc.close()
    return gray(matter_pdf.page_grays(data, dpi)[0])


def page_items(cat: Catalogue, page: int) -> list[str]:
    """Every box the catalogue puts on form ``page`` (0-based), in form order:
    the Sec. 4(a) boxes first, then the interrogatory numbers."""
    geo = geometry(cat)
    boxes = sorted(k for k in cat.definition_boxes if geo[k].page == page)
    return [*boxes, *(n for n in cat.numbers if geo[n].page == page)]


def box_pages(cat: Catalogue) -> list[int]:
    """The form pages that carry a box."""
    return sorted({b.page for b in geometry(cat).values()})


def instruction(page: int, items: Sequence[str], controls: Sequence[Control], pages: int = 8) -> str:
    keys = ", ".join([*items, *(c.key for c in controls)])
    return (
        f"Image 1 is page {page + 1} of {pages} of a served California form, Form Interrogatories - General "
        "(DISC-001). Image 2 is a control page made for this check. Each key below names one checkbox. On "
        "image 1 a key is the interrogatory number printed beside its box (4(a)(1) and 4(a)(2) are the two "
        "boxes in Section 4(a)); on image 2 a key is printed beside its box.\n\n"
        f"Image 1 keys: {', '.join(items)}\nImage 2 keys: {', '.join(c.key for c in controls)}\n\n"
        "For each key, say whether its box is marked (an X, a check, or filled in). Reply with ONLY a JSON "
        f"object whose keys are exactly these keys ({keys}) and whose value for each is one of "
        f'"{CHECKED}", "{NOT_CHECKED}" or "{CANNOT_TELL}". Say "{CANNOT_TELL}" when you cannot find the box '
        "or cannot tell whether it is marked. Never guess. No other text."
    )


def parse(reply: str, keys: Sequence[str]) -> dict[str, str]:
    """The reply's value per key; ``ReplyError`` unless it is exactly the keys
    asked, each with one value from ``VALUES``."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        got = json.loads(m.group(0)) if m else None
    except ValueError:
        got = None
    if not isinstance(got, dict):
        raise ReplyError("the reply is not one JSON object")
    if set(got) != set(keys):
        missing, extra = sorted(set(keys) - set(got)), sorted(set(got) - set(keys))
        raise ReplyError(f"the reply's keys differ from the keys asked (missing {missing}, extra {extra})")
    bad = sorted(k for k, v in got.items() if v not in VALUES)
    if bad:
        raise ReplyError(f"keys {bad} carry a value outside {list(VALUES)}")
    return {k: str(got[k]) for k in keys}


def missed(got: Mapping[str, str], controls: Sequence[Control]) -> list[str]:
    """The controls the reply answered wrongly (a "cannot tell" is wrong)."""
    return [c.key for c in controls if got.get(c.key) != c.answer]


@dataclass(frozen=True)
class BoxRead:
    """The box read of some form pages: per key read, its value; the pages
    asked; the pages refused on every attempt; and every attempt as it came back."""

    values: Mapping[str, str]
    pages: tuple[int, ...]
    refused: tuple[int, ...]
    attempts: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def checked(self) -> frozenset[str]:
        return frozenset(k for k, v in self.values.items() if v == CHECKED)

    @property
    def seen(self) -> frozenset[str]:
        """The keys the read decided (checked or not checked)."""
        return frozenset(k for k, v in self.values.items() if v != CANNOT_TELL)

    @property
    def cannot_tell(self) -> tuple[str, ...]:
        return tuple(k for k, v in self.values.items() if v == CANNOT_TELL)

    @property
    def read_pages(self) -> tuple[int, ...]:
        """Pages whose read passed its controls (their keys are in ``values``)."""
        return tuple(p for p in self.pages if p not in self.refused)


def plan_tokens(pages: int) -> tuple[int, int]:
    """(input, output) tokens the box read of ``pages`` pages can cost at most:
    every page asked ``ATTEMPTS`` times, each call two images and the instruction."""
    calls = pages * ATTEMPTS
    return calls * (2 * IMAGE_TOKENS + TEXT_TOKENS), calls * MAX_TOKENS


def _one(
    doorway: Any, model: str, page_png: bytes, page: int, items: list[str], controls: list[Control],
    encode: Callable[[Any], bytes],
) -> tuple[dict[str, str] | None, dict[str, Any]]:  # fmt: skip
    import base64

    imgs = [page_png, encode(control_image(controls))]
    content: list[dict[str, Any]] = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b).decode()}}
        for b in imgs
    ]
    content.append({"type": "text", "text": instruction(page, items, controls)})
    res = doorway.call(STAGE, model=model, messages=[{"role": "user", "content": content}], max_tokens=MAX_TOKENS)
    text = str(getattr(res, "text", "") or "")
    row: dict[str, Any] = {"page": page + 1, "controls": {c.key: c.answer for c in controls}, "reply": text}
    try:
        got = parse(text, [*items, *(c.key for c in controls)])
    except ReplyError as exc:
        return None, {**row, "refused": str(exc)}
    wrong = missed(got, controls)
    if wrong:
        return None, {**row, "refused": f"it answered control(s) {', '.join(wrong)} wrongly"}
    return {k: got[k] for k in items}, row


def read(
    doorway: Any,
    model: str,
    images: Mapping[int, Any],
    pages: Sequence[int],
    cat: Catalogue,
    *,
    seed: str,
    encode: Callable[[Any], bytes],
) -> BoxRead:
    """The box read of form ``pages`` (0-based) from ``images`` (form page ->
    image): one call per page, controls in every call, a refused page asked
    once more with new controls, then left unread."""
    values: dict[str, str] = {}
    refused: list[int] = []
    rows: list[dict[str, Any]] = []
    for page in sorted(pages):
        items = page_items(cat, page)
        if page not in images or not items:
            refused.append(page)
            continue
        png = encode(images[page])
        for attempt in range(ATTEMPTS):
            got, row = _one(doorway, model, png, page, items, controls_for(f"{seed}:{page}:{attempt}"), encode)
            rows.append(row)
            if got is not None:
                values.update(got)
                break
        else:
            refused.append(page)
    return BoxRead(values, tuple(sorted(pages)), tuple(refused), tuple(rows))
