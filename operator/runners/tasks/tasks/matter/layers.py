"""One page's print, and the same page without some of what it draws: how :mod:`.shown` tells what a page holds and does
not show.

A thing on a page is shown where taking it away would change the print. That is asked of MuPDF itself: the page is played
once into a list, and the list is drawn as often as needed with some of its texts or pictures left out, or with those
alone. So a turned, cropped, tiled, stencilled or masked picture is laid exactly as the print lays it, and a cover is
known by what it does, never by its colour or shape."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

import numpy as np
import pymupdf
from pymupdf import _mupdf as raw
from pymupdf import mupdf as mu

DPI = 100
#: No drawing is larger than this many dots: a wall plan is looked at with fewer dots to the inch.
DOTS = 6_000_000
#: Text or pictures that lie over each other are asked of apart, in this many turns at most.
TURNS = 4
#: This much of the smaller one under the other, and the two are asked of apart.
OVER = 0.25

_ALL = (
    "fill_path stroke_path clip_path clip_stroke_path fill_text stroke_text clip_text clip_stroke_text ignore_text "
    "fill_shade fill_image fill_image_mask clip_image_mask pop_clip begin_mask end_mask begin_group end_group "
    "begin_tile end_tile set_default_colorspaces"
).split()


#: Kept here, not made at each use: the drawing library is handed their insides, and those go when they do.
_ONE, _PLAIN = mu.FzRect(mu.FzRect.Fixed_UNIT), mu.FzColorParams()
_BLACK = mu.new_floats(4)
for _n in range(4):
    mu.floats_setitem(_BLACK, _n, 0.0)


class _Player(mu.FzDevice2):  # type: ignore[misc]
    """Passes a page on to a drawing. Its texts and pictures are counted as they come: ``skip`` leaves some out,
    ``only`` draws those alone, texts and stencils in black, and nothing cropped unless ``cropped``."""

    def __init__(
        self, to: Any, skip: Collection[int] = (), only: Collection[int] | None = None, cropped: bool = False
    ) -> None:
        super().__init__()
        self.held, self.to, self.skip, self.only = to, to.m_internal if to else None, skip, only
        self.cropped = cropped or only is None
        self.n, self.stack, self.mask = -1, list[bool](), 0
        self.met: list[tuple[str, tuple[float, float, float, float]]] = []
        for name in _ALL:
            getattr(self, "use_virtual_" + name)()

    def _drawn(self, kind: str, box: Any) -> bool:
        self.n += 1
        self.met.append(("mask" if self.mask else kind, (box.x0, box.y0, box.x1, box.y1)))
        if self.to is None or self.n in self.skip:
            return False
        return self.only is None or (self.n in self.only and not self.mask)

    def _clip(self, call: Any, *a: Any, always: bool = False) -> None:
        self.stack.append(goes := self.to is not None and (always or self.cropped))
        if goes:
            call(self.to, *a)

    def _pass(self, call: Any, *a: Any) -> None:
        if self.to is not None and self.only is None:
            call(self.to, *a)

    def fill_path(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_fill_path, *a)

    def stroke_path(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_stroke_path, *a)

    def fill_shade(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_fill_shade, *a)

    def begin_group(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_begin_group, *a)

    def end_group(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_end_group, *a)

    def begin_tile(self, _c: Any, area: Any, view: Any, xs: float, ys: float, ctm: Any, *_id: Any) -> int:
        self._pass(raw.ll_fz_begin_tile, area, view, xs, ys, ctm)
        return 0  # never "drawn before": what the tile holds is always played

    def end_tile(self, _c: Any, *a: Any) -> None:
        self._pass(raw.ll_fz_end_tile, *a)

    def set_default_colorspaces(self, _c: Any, *a: Any) -> None:
        if self.to is not None:
            raw.ll_fz_set_default_colorspaces(self.to, *a)

    def clip_path(self, _c: Any, *a: Any) -> None:
        self._clip(raw.ll_fz_clip_path, *a)

    def clip_stroke_path(self, _c: Any, *a: Any) -> None:
        self._clip(raw.ll_fz_clip_stroke_path, *a)

    def clip_text(self, _c: Any, *a: Any) -> None:
        self._clip(raw.ll_fz_clip_text, *a)

    def clip_stroke_text(self, _c: Any, *a: Any) -> None:
        self._clip(raw.ll_fz_clip_stroke_text, *a)

    def clip_image_mask(self, _c: Any, *a: Any) -> None:
        self._clip(raw.ll_fz_clip_image_mask, *a, always=not self.mask)  # a picture's own soft mask

    def begin_mask(self, _c: Any, *a: Any) -> None:
        self.stack.append(self.to is not None and self.only is None)
        self._pass(raw.ll_fz_begin_mask, *a)
        self.mask += 1

    def end_mask(self, _c: Any, fn: Any) -> None:
        self.mask -= 1
        self._pass(raw.ll_fz_end_mask_tr, fn)

    def pop_clip(self, _c: Any) -> None:
        if self.stack and self.stack.pop():
            raw.ll_fz_pop_clip(self.to)

    def fill_text(self, _c: Any, text: Any, ctm: Any, *a: Any) -> None:
        if self._drawn("text", raw.ll_fz_bound_text(text, None, ctm)):
            self._text(raw.ll_fz_fill_text, text, ctm, *a)

    def stroke_text(self, _c: Any, text: Any, stroke: Any, ctm: Any, *a: Any) -> None:
        if self._drawn("text", raw.ll_fz_bound_text(text, stroke, ctm)):
            if self.only is None:
                raw.ll_fz_stroke_text(self.to, text, stroke, ctm, *a)
            else:
                self._text(None, text, ctm)

    def _text(self, call: Any, text: Any, ctm: Any, *a: Any) -> None:
        if self.only is None:
            call(self.to, text, ctm, *a)
        else:
            raw.ll_fz_fill_text(self.to, text, ctm, mu.ll_fz_device_gray(), _BLACK, 1.0, _PLAIN.internal())

    def ignore_text(self, _c: Any, *_a: Any) -> None:
        """Words that are there to be searched and never drawn: :mod:`.shown` finds them by their place."""

    def fill_image(self, _c: Any, image: Any, ctm: Any, *a: Any) -> None:
        if self._drawn("picture", _unit(ctm)):
            raw.ll_fz_fill_image(self.to, image, ctm, *a)

    def fill_image_mask(self, _c: Any, image: Any, ctm: Any, *a: Any) -> None:
        if self._drawn("picture", _unit(ctm)):
            if self.only is None:
                raw.ll_fz_fill_image_mask(self.to, image, ctm, *a)
            else:
                raw.ll_fz_fill_image_mask(self.to, image, ctm, mu.ll_fz_device_gray(), _BLACK, 1.0, _PLAIN.internal())


def _unit(ctm: Any) -> Any:
    return mu.ll_fz_transform_rect(_ONE.internal(), ctm)


class Drawn:
    """One page as it prints (``print``), its texts and pictures each with a box in dots, and how it looks without."""

    def __init__(self, page: Any) -> None:
        self.list, r = page.get_displaylist(annots=1), page.rect
        dots = max(r.width * r.height, 1.0) * (DPI / 72) ** 2
        self.zoom = DPI / 72 * min(1.0, (DOTS / dots) ** 0.5)
        self.at = mu.FzMatrix(self.zoom, 0, 0, self.zoom, 0, 0)
        self.box = mu.fz_round_rect(mu.fz_transform_rect(mu.fz_bound_display_list(self.list.this), self.at))
        teller = _Player(None)
        self._play(teller)
        self.kinds = [k for k, _b in teller.met]
        self.boxes = np.array([b for _k, b in teller.met], dtype=float).reshape(-1, 4) * self.zoom
        self.boxes -= [self.box.x0, self.box.y0] * 2
        self.print = self.without(())

    def _play(self, player: Any) -> None:
        everywhere, cookie = mu.FzRect(mu.FzRect.Fixed_INFINITE), mu.FzCookie()
        mu.fz_run_display_list(self.list.this, player, mu.FzMatrix(), everywhere, cookie)
        if cookie.m_internal.errors:  # a drawing that stopped half way would pass for a page with less on it
            raise RuntimeError("a page could not be drawn")

    def _draw(self, **how: Any) -> np.ndarray:
        pix = mu.fz_new_pixmap_with_bbox(mu.FzColorspace(mu.FzColorspace.Fixed_GRAY), self.box, mu.FzSeparations(), 0)
        mu.fz_clear_pixmap_with_value(pix, 0xFF)
        to = mu.fz_new_draw_device(self.at, pix)
        self._play(_Player(to, **how))
        mu.fz_close_device(to)
        p = pymupdf.Pixmap("raw", pix)
        return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.stride)[:, : p.w].copy()

    def without(self, some: Collection[int]) -> np.ndarray:
        return self._draw(skip=frozenset(some))

    def alone(self, some: Collection[int], cropped: bool = False) -> np.ndarray:
        return self._draw(only=frozenset(some), cropped=cropped)

    def turns(self, kind: str) -> list[list[int]]:
        """The page's texts, or its pictures, in as few groups as keep any two that lie over each other apart."""
        groups: list[list[int]] = []
        area = np.maximum(self.boxes[:, 2] - self.boxes[:, 0], 0) * np.maximum(self.boxes[:, 3] - self.boxes[:, 1], 0)
        for i in (n for n, k in enumerate(self.kinds) if k == kind):
            for g in groups:
                b, o = self.boxes[i], self.boxes[g]
                w = np.minimum(b[2], o[:, 2]) - np.maximum(b[0], o[:, 0])
                h = np.minimum(b[3], o[:, 3]) - np.maximum(b[1], o[:, 1])
                both = np.maximum(w, 0) * np.maximum(h, 0)
                if not (both > OVER * np.maximum(np.minimum(area[i], area[g]), 1.0)).any():
                    g.append(i)
                    break
            else:
                if len(groups) < TURNS:
                    groups.append([i])
                else:
                    groups[-1].append(i)
        return groups
