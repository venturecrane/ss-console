"""How large a bar must be, told from the ink: out to where the paper is blank, and whether one cuts a letter. The size is
worked out and judged by one reading of the page (:func:`fitted`), which says what is a letter and what is a form's
ruled line, dotted, dashed or solid (:func:`letters`); where such a line goes on from a bar is written down, and the
finished file is held to that (:func:`whole`)."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from itertools import islice
from typing import Any

import numpy as np

PT = 200 / 72  # dots to the point, at :data:`.hide.DPI`
INK = 48  # a dot this far from its paper (of 255) is ink: a scanner's grain is not
PALE = 20  # looked for first, where the paper is clean enough to tell: print at a tenth of black
GRAIN = 0.2  # where more of the paper than this is all but white, that is the scan's grain and no print
RULED = 0.9  # a row or column that is ink for this much of its length is a ruled line, not a letter
MARGIN = round(2 * PT)  # past the last letter, where the paper is blank
LINE = 14.0  # points a side may always move, however thin the place asked for: a line of print
THIN = round(3 * PT)  # no ruled line is thicker, dot, dash or stroke
LONG = round(60 * PT)  # a stroke this long is no letter's
DASH, GAP = round(14 * PT), round(9 * PT)  # a rule's longest dash, and the longest paper between two
MANY = 8  # dots or dashes in a row, alike and evenly spaced
AROUND = round(180 * PT)  # how far about a place its lines are followed

Px = tuple[int, int, int, int]


def _runs(line: np.ndarray) -> np.ndarray:
    """Where each run of ink on a row starts and ends."""
    turns = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
    return turns.reshape(-1, 2)


def marks(ink: np.ndarray) -> list[tuple[Px, int]]:
    """Each connected mark of ink: its box and how many dots it has."""
    top, held, above = list[int](), list[list[int]](), list[tuple[int, int, int]]()

    def root(n: int) -> int:
        while top[n] != n:
            top[n] = n = top[top[n]]
        return n

    for y in range(ink.shape[0]):
        now, at = list[tuple[int, int, int]](), 0
        for a, b in _runs(ink[y]).tolist():
            me = len(top)
            top.append(me)
            held.append([a, y, b, y + 1, b - a])
            while at < len(above) and above[at][1] < a:
                at += 1
            for x0, _x1, other in islice(above, at, None):
                if x0 > b:
                    break
                one, two = root(me), root(other)
                if one != two:
                    p, q = held[one], held[two]
                    held[two] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3]), p[4] + q[4]]
                    top[one] = two
            now.append((a, b, me))
        above = now
    return [((x0, y0, x1, y1), n) for i, (x0, y0, x1, y1, n) in enumerate(held) if top[i] == i]


def _strokes(ink: np.ndarray, over: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The dots of long thin strokes across, also where they touch a letter or go under a bar (``over``); and with them
    those where something crosses one."""
    out, crossed = np.zeros_like(ink), np.zeros_like(ink)
    ends = np.pad(ink, ((1, 1), (0, 0))).astype(np.int32)
    down = np.zeros_like(ends)
    for y in range(1, ends.shape[0]):
        down[y] = (down[y - 1] + 1) * ends[y]
    tall = down.copy()
    for y in range(ends.shape[0] - 2, 0, -1):
        tall[y] = np.where((ends[y] > 0) & (ends[y + 1] > 0), tall[y + 1], tall[y])
    tall = tall[1:-1]
    for y in np.flatnonzero((ink | over).sum(axis=1) >= LONG):
        near = _runs(ink[y] | over[y])
        breaks = np.flatnonzero(near[1:, 0] - near[:-1, 1] > 2)
        for a, b in zip(
            near[np.concatenate(([0], breaks + 1)), 0], near[np.concatenate((breaks, [-1])), 1], strict=True
        ):
            seen = ink[y, a:b]
            if b - a < LONG or seen.sum() < LONG // 2:
                continue
            usual = np.median(tall[y, a:b][seen])  # how thick this line is: where print hangs through it, it is thicker
            if usual <= THIN:
                crossed[y, a:b] = seen
                out[y, a:b] = seen & (tall[y, a:b] <= usual + 1)
    return out, crossed


def _even(chain: list[Px]) -> bool:
    """Whether these marks, left to right, are the dots or dashes of one line: enough, alike and evenly spaced."""
    wide = np.array([m[2] - m[0] for m in chain])
    step = np.diff([(m[0] + m[2]) / 2 for m in chain])
    pitch, usual = float(np.median(step)), float(np.median(wide))
    far = float(step.sum()) / max(pitch, 1)  # what a bar covers counts as if it were seen
    even = (np.abs(step / pitch - np.maximum(np.rint(step / pitch), 1)) < 0.35).mean()
    return bool(far + 1.5 > MANY and even >= 0.8 and (np.abs(wide - usual) <= 2 + usual / 3).mean() >= 0.8)


def _next(rows: dict[int, list[Px]], left: set[Px], last: Px, over: np.ndarray) -> Px | None:
    """The next small mark to the right of ``last`` on its line, near it or past a bar."""
    ahead = list[Px]()
    for row in range(last[1] + last[3] - 4, last[1] + last[3] + 5):
        on = rows.get(row, [])
        k = bisect_left(on, (last[2],))
        ahead += [m for m in on[k : k + 4] if m in left][:1]
    if not ahead:
        return None
    m = min(ahead)
    return m if m[0] - last[2] <= GAP or over[last[1] : last[3], last[2] : m[0]].any() else None


def _dotted(ink: np.ndarray, over: np.ndarray) -> np.ndarray:
    """The dots of dotted and dashed lines across."""
    out, small = np.zeros_like(ink), list[Px]()
    for (x0, y0, x1, y1), _n in marks(ink):
        if y1 - y0 <= THIN and x1 - x0 <= DASH:
            small.append((x0, y0, x1, y1))
    small.sort()
    rows = dict[int, list[Px]]()  # by twice the height they lie at, each from left to right
    for m in small:
        rows.setdefault(m[1] + m[3], []).append(m)
    left, tried, found = set(small), set[Px](), list[list[Px]]()
    for first in small:
        if first not in left or first in tried:
            continue
        chain = [first]
        while m := _next(rows, left, chain[-1], over):
            chain.append(m)
        if len(chain) >= 4 and _even(chain):
            found.append(chain)
            left -= set(chain)
        else:
            tried |= set(chain[: len(chain) // 4])  # begun a little further on, it may be one
    for chain in found:  # and what is left of the same line where print stands on it
        x = np.array([(m[0] + m[2]) / 2 for m in chain])
        y = np.array([(m[1] + m[3]) / 2 for m in chain])
        slope, at = np.polyfit(x, y, 1)
        usual = float(np.median([m[2] - m[0] for m in chain]))
        ends = sorted((at, slope * ink.shape[1] + at))
        beside = (
            m for row in range(int(2 * ends[0]) - 4, int(2 * ends[1]) + 5) for m in rows.get(row, ()) if m in left
        )
        near = [m for m in beside if abs(slope * (m[0] + m[2]) / 2 + at - (m[1] + m[3]) / 2) <= 1.5]
        for x0, y0, x1, y1 in chain + [m for m in near if m[2] - m[0] <= usual + 2]:
            out[y0:y1, x0:x1] |= ink[y0:y1, x0:x1]
    return out


def letters(grey: np.ndarray, box: Px, least: int = INK, bars: Sequence[Sequence[int]] = ()) -> np.ndarray:
    """The dots of ink round ``box``, told from the paper it lies on, dark or light. A lone speck is none, nor is a ruled
    line, across or down, however it is drawn. All the rest of the page counts as blank."""
    ink, lines = _told(grey, box, least, bars)
    return ink & ~lines


def _told(
    grey: np.ndarray, box: Px, least: int, bars: Sequence[Sequence[int]], follow: bool = True
) -> tuple[np.ndarray, np.ndarray]:
    """The dots of ink round ``box``, and those of them that are ruled lines, which are told only if ``follow``. ``bars``
    are places painted already: what they cover is not known."""
    x0, y0, x1, y1 = box
    out, ruled = np.zeros(grey.shape, bool), np.zeros(grey.shape, bool)
    reach = max(y1 - y0, x1 - x0, 20) + 20
    top, left = max(y0 - max(reach, AROUND), 0), max(x0 - max(reach, AROUND), 0)
    wide = grey[top : y1 + max(reach, AROUND), left : x1 + max(reach, AROUND)].astype(int)
    over = np.zeros(wide.shape, bool)
    for a, b, c, d in bars:
        over[max(b - top, 0) : max(d - top, 0), max(a - left, 0) : max(c - left, 0)] = True
    at = (slice(max(y0 - reach, 0), y1 + reach), slice(max(x0 - reach, 0), x1 + reach))
    here = (slice(at[0].start - top, at[0].stop - top), slice(at[1].start - left, at[1].stop - left))
    seen = wide[here][~over[here]]
    paper = int(np.bincount(seen if seen.size else wide.ravel(), minlength=256).argmax())
    ink = np.pad((np.abs(wide - paper) > least) & ~over, 1)
    beside = sum(np.roll(ink, (a, b), (0, 1)).astype(int) for a in (-1, 0, 1) for b in (-1, 0, 1))
    ink = (ink & (beside > 1))[1:-1, 1:-1]
    out[at] = ink[here]
    if not follow:
        return out, ruled
    # a line across is followed to both sides of the place, one down above and below it: each in its own strip
    lines = np.zeros_like(ink)
    across, met = _strokes(ink[here[0]], over[here[0]])
    lines[here[0]] |= across | _dotted(ink[here[0]], over[here[0]])
    strip, hid = ink[:, here[1]].T, over[:, here[1]].T
    down, met_down = _strokes(strip, hid)
    lines[:, here[1]] |= (down | _dotted(strip, hid)).T
    lines[here] |= met[:, here[1]] & met_down.T[here[0]]  # the corners of a form's boxes
    ruled[at] = lines[here]
    return out, ruled


def _side(ink: np.ndarray, box: Px, side: int, step: int = 1) -> int:
    """How many dots of ink the row or column ``step`` outside ``side`` (left, top, right, bottom) of ``box`` has: 0 where
    the paper is blank, -1 where it is a ruled line. A line that crosses it (the side of a form's box) is no ink of it."""
    x0, y0, x1, y1 = box
    at = (box[side] - step) if side < 2 else box[side] + step - 1
    if at < 0 or at >= ink.shape[1 - side % 2] or x0 >= x1 or y0 >= y1:
        return 0  # the page's edge
    tall, wide = slice(max(y0 - 2, 0), y1 + 2), slice(max(x0 - 2, 0), x1 + 2)
    more = (
        (y1 - y0) // 2 if side % 2 == 0 else (x1 - x0) // 2
    )  # a line goes on past the box, and a letter's stem does not
    if side % 2:
        line, crossed = ink[at, x0:x1], ink[tall, x0:x1].mean(axis=0) >= RULED
        along = ink[at, max(x0 - more, 0) : x1 + more]
    else:
        line, crossed = ink[y0:y1, at], ink[y0:y1, wide].mean(axis=1) >= RULED
        along = ink[max(y0 - more, 0) : y1 + more, at]
    if line.mean() >= RULED and along.mean() >= RULED:
        return -1
    long = crossed if line.size > 8 * max(int(crossed.sum()), 1) else np.zeros_like(crossed)
    return int((line & ~long).sum())


def grown(ink: np.ndarray, box: Px, line: int) -> Px:
    """``box`` made to hold whole letters: each side out to the first blank row or column, up and down for the dots and
    accents beyond it too, by its own height or ``line`` at most, and a little more while the paper is blank.
    Sideways it stops between letters: what is named may be part of a number. A side that finds no blank (a line drawn by
    hand goes through it) stops where there is least ink, never at its limit."""
    now, room = list(box), max(box[3] - box[1], line)
    stuck, done = set[int](), False
    while not done:
        done = True
        for side in (1, 3, 0, 2):
            way, seen = (1 if side > 1 else -1), list[tuple[int, int]]()
            while side not in stuck and (n := _side(ink, _px(now), side)):
                seen.append((n if n > 0 else ink.size, now[side]))
                if abs(now[side] - box[side]) >= room:
                    stuck.add(side)
                    least = min(n for n, _at in seen)
                    now[side] = next(at for n, at in seen if n <= least + 2)
                    break
                now[side] += way
                done = False
        for side in {1, 3} - stuck:
            if apart := _apart(ink, _px(now), side):
                now[side] += apart if side > 1 else -apart
                done = False
    for side in range(4):
        for _ in range(MARGIN):
            if _side(ink, _px(now), side) == _side(ink, _px(now), side, 2) == 0:
                now[side] += 1 if side > 1 else -1
    h, w = ink.shape
    return max(now[0], 0), max(now[1], 0), min(now[2], w), min(now[3], h)


def _apart(ink: np.ndarray, box: Px, side: int) -> int:
    """How far above or below ``box`` a mark that belongs to its letters ends (the dot of an i, an accent), 0 for none.
    It is near and low, with paper beyond it; the next line of print is neither."""
    tall = box[3] - box[1]
    if _side(ink, box, side) or not ink[box[1] : box[3], box[0] : box[2]].any():
        return 0
    rows = [_side(ink, box, side, n) > 0 for n in range(1, tall * 3 // 5 + 3)]
    if True not in rows[: tall // 4 + 1]:
        return 0
    first = rows.index(True)
    after = rows[first:]
    low = after.index(False) if False in after else tall
    return first + low if low <= tall // 4 + 1 and not any(after[low : low + 2]) else 0


def _px(v: Sequence[int]) -> Px:
    return v[0], v[1], v[2], v[3]


def _edges(ink: np.ndarray, box: Px) -> list[np.ndarray]:
    """The dots just outside each side of ``box``: left, top, right, bottom."""
    x0, y0, x1, y1 = box
    h, w = ink.shape
    none = np.zeros(0, bool)
    return [ink[y0:y1, x0 - 1] if x0 else none, ink[y0 - 1, x0:x1] if y0 else none,
            ink[y0:y1, x1] if x1 < w else none, ink[y1, x0:x1] if y1 < h else none]  # fmt: skip


def whole(grey: np.ndarray, place: dict[str, Any], bars: Sequence[Sequence[int]]) -> bool:
    """Whether the painted ``place``, one of the ``bars`` on the page, cuts nothing: about it is blank paper, another bar,
    or a ruled line just where the page had one before it was painted. ``grey`` is the page as the finished file has it."""
    edges = _edges(
        _told(grey, _px(place["hidden"]), PALE if place["pale"] else INK, bars, follow=False)[0], _px(place["hidden"])
    )
    for edge, lines in zip(edges, place["lines"], strict=True):
        for a, b in lines:
            edge[max(a - 1, 0) : b + 1] = False
    return not any(edge.any() for edge in edges)


def fitted(grey: np.ndarray, box: Px, line: int, bars: Sequence[Sequence[int]] = ()) -> dict[str, Any]:
    """The bar ``box`` needs, as ``hidden``, and what is so of it: ``whole``, it cuts nothing; ``lines``, where along each
    side a ruled line goes on from it; ``more``, it covers ink that was not asked for; ``pale``, what it covers is all but
    white, and is judged as such; ``blank``, nothing is printed there."""
    x0, y0, x1, y1 = box
    ink, faint = letters(grey, box, INK, bars), letters(grey, box, PALE, bars)
    dark, light = (int(np.count_nonzero(of[y0:y1, x0:x1])) for of in (ink, faint))
    near = faint[max(y0 - 60, 0) : y1 + 60, max(x0 - 60, 0) : x1 + 60]
    pale = bool(0 < light and dark * 3 < light and (not dark or near.mean() < GRAIN))
    seen, tries = faint if pale else ink, list[tuple[Px, bool, bool]]()
    for of in (faint,) if pale else (faint, ink):  # what is all but white too, unless it leads past what was asked for
        to = grown(of, box, line)
        tries.append((to, all(_side(seen, to, side) <= 0 for side in range(4)), _more(seen, box, to)))
        if tries[-1][1:] == (True, False):
            break
    to, clean, more = next((t for t in tries if t[1] and not t[2]), next((t for t in tries if t[1]), tries[-1]))
    all_ink = _told(grey, box, PALE if pale else INK, bars, follow=False)[0]
    lines = [_runs(edge).tolist() for edge in _edges(all_ink, to)] if clean else [[]] * 4
    return {"hidden": list(to), "whole": clean, "lines": lines, "more": more, "pale": pale,
            "blank": not faint[y0:y1, x0:x1].any()}  # fmt: skip


def _more(ink: np.ndarray, box: Px, to: Px) -> bool:
    """Whether the bar ``to`` covers a letter of another line, or one a good part of which lies beside the ``box`` asked for."""
    x0, y0, x1, y1 = to
    reach = 3 * (y1 - y0)
    top, left = max(y0 - reach, 0), max(x0 - reach, 0)
    near = [(a + left, b + top, c + left, d + top) for (a, b, c, d), n in marks(ink[top : y1 + reach, left : x1 + reach])
            if n > 6]  # fmt: skip
    under = [m for m in near if m[0] < x1 and m[2] > x0 and m[1] < y1 and m[3] > y0]
    rows = list[list[int]]()  # the lines of print the box itself lies on
    for m in sorted((m for m in under if m[1] < box[3] and m[3] > box[1] and m[0] < box[2] and m[2] > box[0]),
                    key=lambda m: m[1]):  # fmt: skip
        if rows and m[1] < rows[-1][1]:
            rows[-1][1] = max(rows[-1][1], m[3])
        else:
            rows.append([m[1], m[3]])
    if not rows:
        return bool(under)
    share = [(min(b, box[3]) - max(a, box[1])) / (b - a) for a, b in rows]
    most = max(rows, key=lambda r: min(r[1], box[3]) - max(r[0], box[1]))
    tall = most[1] - most[0]
    asked = [r for r, s in zip(rows, share, strict=True) if r == most or s >= 0.5]
    high, low = min(r[0] for r in asked) - tall // 3 - 2, max(r[1] for r in asked) + tall // 3 + 2
    for m in under:
        beside = max(box[0] - m[0], 0) + max(m[2] - box[2], 0)
        if beside > max(2, (m[2] - m[0]) / 4) or not high <= (m[1] + m[3]) / 2 <= low:
            return True
    return False
