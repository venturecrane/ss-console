"""What a formatting revision changed in effect, not in its XML: each paragraph's formatting as Word resolves it.

WHY (2026-12-14). The real-document proof of a "fix the formatting" revision counted every paragraph of both
documents as changed (141 of 141, 87 of 87): the writer (format_apply.py) stamps each paragraph's own properties
even where the value Word shows does not move, so a count of rewritten XML cannot tell a real change from
re-stamping. Here a paragraph is compared by its effective values, the ones format_check reads, through its own
properties, its style chain and the document defaults:

- spacing: before, after, the line and its rule (format_check.layout_of);
- indent: left, right, the first line's (layout_of);
- alignment (layout_of);
- underline, bold, caps, typeface and size: each character's, as runs of equal value, so a run split or merged
  without a change of look is no change.

``restored`` puts back the delivered XML of every paragraph whose effective values the writer did not move, so
what is filed differs from what was delivered only where the formatting does.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from typing import Any

from packs.law_ca.documents import format_check
from packs.law_ca.wordxml import WordError, read_xml, spans, with_xml

PROPS = ("spacing", "indent", "alignment", "underline", "bold", "caps", "typeface", "size")
_W = format_check.W
_OFF = ("0", "false", "off", "none")


def _run_layers(r: Any, p: Any, styles: format_check.Styles) -> list[Any]:
    r_pr = r.find(f"{_W}rPr")
    layers = [
        r_pr,
        *(s.find(f"{_W}rPr") for s in format_check._chain(styles, format_check._val(r_pr, "rStyle", "val"))),
    ]
    layers += [s.find(f"{_W}rPr") for s in format_check._chain(styles, format_check._para_style(p, styles))]
    return [*layers, styles.r_default]


def _toggle(layers: list[Any], tag: str) -> bool:
    for layer in layers:
        el = layer.find(f"{_W}{tag}") if layer is not None else None
        if el is not None:
            return (el.get(f"{_W}val") or "true").lower() not in _OFF
    return False


def _typeface(layers: list[Any]) -> str:
    """The typeface Word shows a run in, as read from its layers (a measurement: this module writes nothing)."""
    for layer in layers:
        el = layer.find(f"{_W}rFonts") if layer is not None else None
        if el is None:
            continue
        for attr in ("ascii", "hAnsi", "asciiTheme"):
            value = el.get(f"{_W}{attr}")
            if value:
                return f"{attr}:{value}"
    return "default"


def _size(layers: list[Any]) -> str:
    for layer in layers:
        value = format_check._val(layer, "sz", "val") if layer is not None else None
        if value:
            return value
    return "default"


def _runs_of(p: Any, styles: format_check.Styles) -> dict[str, tuple[tuple[Any, int], ...]]:
    """Each run property over the paragraph's characters, as (value, length) runs merged where equal."""
    out: dict[str, list[list[Any]]] = {k: [] for k in ("underline", "bold", "caps", "typeface", "size")}
    for r, text in format_check._runs(p):
        if not text:
            continue
        layers = _run_layers(r, p, styles)
        values = {
            "underline": format_check._underlined(r, p, styles),
            "bold": _toggle(layers, "b"),
            "caps": _toggle(layers, "caps"),
            "typeface": _typeface(layers),
            "size": _size(layers),
        }
        for key, value in values.items():
            seq = out[key]
            if seq and seq[-1][0] == value:
                seq[-1][1] += len(text)
            else:
                seq.append([value, len(text)])
    return {k: tuple((v, n) for v, n in seq) for k, seq in out.items()}


def effective(data: bytes) -> list[dict[str, Any]] | None:
    """Each paragraph's effective formatting by PROPS (every w:p, in document order); None when unreadable."""
    got = format_check._read(data)
    if got is None:
        return None
    root, styles = got
    out = []
    for p in root.iter(f"{_W}p"):
        layout = format_check.layout_of(p, styles)
        out.append({
            "spacing": (layout["before"], layout["after"], layout["line"], layout["lineRule"]),
            "indent": (layout["left"], layout["right"], layout["first"]),
            "alignment": layout["jc"],
            **_runs_of(p, styles),
        })  # fmt: skip
    return out


def changed(before: bytes, after: bytes | None) -> dict[str, Any]:
    """Codes only: the paragraphs whose effective formatting moved, counted by property, beside the paragraphs
    whose XML was rewritten at all."""
    was = effective(before)
    if was is None:
        return {"effective": "unreadable"}
    if after is None:
        return {"paragraphs_total": len(was), "xml_changed": 0, "effective_changed": 0, "effective_by_property": {}}
    now = effective(after)
    if now is None or len(now) != len(was):
        return {"paragraphs_total": len(was), "effective": "paragraphs_moved"}
    a, b = read_xml(before), read_xml(after)
    xml = sum(a[p.start : p.end] != b[q.start : q.end] for p, q in zip(spans(a, "w:p"), spans(b, "w:p")))
    moved = [i for i, (x, y) in enumerate(zip(was, now)) if x != y]
    by = Counter(k for i in moved for k in PROPS if was[i][k] != now[i][k])
    return {
        "paragraphs_total": len(was),
        "xml_changed": xml,
        "effective_changed": len(moved),
        "effective_by_property": dict(sorted(by.items())),
        "first_effective": moved[0] if moved else None,
        "last_effective": moved[-1] if moved else None,
    }


def _styles_moved(before: bytes, after: bytes) -> int:
    """How many styles (and the document defaults, counted as one) the writer changed in styles.xml."""

    def styles(data: bytes) -> dict[str, str]:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/styles.xml").decode("utf-8") if "word/styles.xml" in z.namelist() else ""
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError):
            return {}
        out = {m.group(1): m.group(0) for m in _STYLE.finditer(xml)}
        out["<defaults>"] = "".join(re.findall(r"<w:docDefaults>.*?</w:docDefaults>", xml, re.S))
        return out

    a, b = styles(before), styles(after)
    return sum(a.get(k) != b.get(k) for k in set(a) | set(b))


_STYLE = re.compile(r'<w:style\b[^>]*w:styleId="([^"]+)"[^>]*>.*?</w:style>', re.S)


def restored(before: bytes, after: bytes, keep: frozenset[int] = frozenset()) -> tuple[bytes, str]:
    """``after`` with the delivered XML put back on every paragraph whose effective formatting it did not move
    (none of ``keep``), and why any rewritten paragraph was not put back, as a code ("" when all were):
    ``unreadable``, ``paragraphs_moved`` or ``nested`` (nothing put back), or ``style_changed:<styles>:kept:<n>``
    (n paragraphs whose delivered XML would show differently under a style the writer changed; kept as
    written, each found by putting back and reading again)."""
    was, now = effective(before), effective(after)
    if was is None or now is None:
        return after, "unreadable"
    a, b = read_xml(before), read_xml(after)
    ps, qs = spans(a, "w:p"), spans(b, "w:p")
    if not (len(was) == len(now) == len(ps) == len(qs)):
        return after, "paragraphs_moved"
    if any(x.start < y.end for x, y in zip(ps[1:], ps)) or any(x.start < y.end for x, y in zip(qs[1:], qs)):
        return after, "nested"  # a paragraph inside another's (a text box): never spliced
    rewritten = {i for i, (p, q) in enumerate(zip(ps, qs)) if a[p.start : p.end] != b[q.start : q.end]}
    held = set(keep) | {i for i in rewritten if was[i] != now[i]}
    back = after
    for _ in range(4):  # a paragraph that would read differently put back is kept as written, then read again
        chosen = sorted(rewritten - held)
        out, at = [], 0
        for i in chosen:
            out += [b[at : qs[i].start], a[ps[i].start : ps[i].end]]
            at = qs[i].end
        try:
            back = with_xml(after, "".join([*out, b[at:]])) if chosen else after
        except WordError:
            return after, "unwritable"
        seen = effective(back)
        moved = {i for i in chosen if seen is None or seen[i] != now[i]}
        if not moved:
            break
        held |= moved
    else:
        return after, f"style_changed:{_styles_moved(before, after)}:unsettled"
    left = held - set(keep) - {i for i in rewritten if was[i] != now[i]}
    return back, f"style_changed:{_styles_moved(before, after)}:kept:{len(left)}" if left else ""


__all__ = ["PROPS", "changed", "effective", "restored"]
