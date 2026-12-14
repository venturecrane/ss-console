"""The gate a filled form passes before it is filed: two reads and a control,
for any form with a ``FormSpec`` (``form_spec.py``).

``check(pdf, spec, expected)`` reopens the saved bytes and reads them twice:

* the FIELDS (``read_fields``), through the layout of the blank the plan was
  made for: the set of checkboxes that are on must equal the plan exactly,
  every role must read its planned string (a role the plan leaves out must be
  empty), no field outside the plan may carry a value, the page count must be
  the form's, and the XFA copy must be gone;
* the PIXELS (``spec.read_pixels``): the rendered pages, an independent
  second read of the boxes; the boxes it sees checked must equal the plan too.

Then, on every call, the CONTROL: a scratch copy with one planned box turned
off and one unplanned box turned on is read the same two ways, and each read
must report exactly those two changes. A read that cannot see a planted
change measures nothing, so the gate itself refuses (a stub that sees nothing,
or one that echoes the plan, fails here; so does a plan that leaves no box to
plant the change in).

The result is named: ``ok``, or ``form_fill_mismatch`` with one sentence per
difference. The sentences name boxes, roles and fields, never the text typed
into them (the gate's words reach logs; the client's names stay in the PDF).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from .form_fill import (
    Planned,
    has_value,
    is_checkbox,
    is_on,
    is_value_field,
    open_pdf,
    save,
    set_widget,
    widgets,
)
from .form_clean import acroform, get_key
from .form_spec import FormSpec, Layout, PixelReader, PixelSeen, SpecError

OK = "ok"
MISMATCH = "form_fill_mismatch"


@dataclass(frozen=True)
class FieldRead:
    """What the saved PDF's fields say."""

    on: frozenset[str]  # box keys whose checkbox is on
    values: Mapping[str, str]  # role -> the text its field holds
    stray: tuple[str, ...]  # fields outside the layout that carry a value
    pages: int
    xfa: bool  # the form still carries an XFA copy


@dataclass(frozen=True)
class GateResult:
    code: str  # OK or MISMATCH
    differences: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return self.code == OK


def _has_xfa(doc: Any) -> bool:
    acro = acroform(doc)  # None for none, or a dangling one (read as null)
    return acro is not None and get_key(doc, acro, "XFA")[0] not in ("null", "")


def read_fields(pdf: bytes, lay: Layout) -> FieldRead:
    """The saved PDF's fields, read back by box key and role through the
    layout of the blank it was filled on."""
    on: set[str] = set()
    values: dict[str, str] = {}
    stray: list[str] = []
    with open_pdf(pdf) as doc:
        for pi, w in widgets(doc):
            if not is_value_field(w):
                continue
            key, role = lay.key_of(pi, w.field_name), lay.role_of(pi, w.field_name)
            if key is not None and is_checkbox(w):
                if is_on(w):
                    on.add(key)
            elif role is not None and not is_checkbox(w):
                values[role] = str(w.field_value or "")
            elif has_value(w):
                stray.append(str(w.field_name))
        return FieldRead(frozenset(on), values, tuple(sorted(stray)), doc.page_count, _has_xfa(doc))


def _box_differences(source: str, expected: frozenset[str], seen: frozenset[str]) -> list[str]:
    out = [f"the {source} show box {k} empty, but the plan checks it" for k in sorted(expected - seen)]
    out += [f"the {source} show box {k} checked, but the plan leaves it empty" for k in sorted(seen - expected)]
    return out


def _field_differences(expected: Planned, read: FieldRead, spec: FormSpec, lay: Layout) -> list[str]:
    out: list[str] = []
    if read.pages != spec.pages:
        out.append(f"the filled form has {read.pages} pages, not the form's {spec.pages}")
    if read.xfa:
        out.append("the filled form still carries its XFA copy, which some viewers show instead of the fields")
    for role in lay.fields:
        want, got = expected.values.get(role, ""), read.values.get(role)
        if got is None:
            out.append(f"the {role} field is missing from the filled form")
        elif got != want:
            out.append(
                f"the {role} field holds {len(got)} characters that are not the planned {len(want)}"
                if want
                else f"the {role} field holds text the plan leaves empty"
            )
    out += [f"the field {name} carries a value no plan put there" for name in read.stray]
    return out


def differences(expected: Planned, fields: FieldRead, pixels: PixelSeen, spec: FormSpec, lay: Layout) -> list[str]:
    """Every way the two reads differ from the plan, one sentence each."""
    out = _field_differences(expected, fields, spec, lay)
    out += _box_differences("fields", expected.on, fields.on)
    out += [f"page {p + 1}'s image did not register, so its boxes were not read" for p in pixels.unreadable]
    out += _box_differences("page images", expected.on, pixels.on)
    return out


def control_boxes(expected: Planned, spec: FormSpec) -> tuple[str, str] | None:
    """(a planned box to turn off, an unplanned box to turn on), first in form
    order; None when the plan leaves no such pair."""
    off = next((k for k in spec.box_keys if k in expected.on), None)
    on = next((k for k in spec.box_keys if k not in expected.on), None)
    return None if off is None or on is None else (off, on)


def flipped(pdf: bytes, lay: Layout, off: str, on: str) -> bytes:
    """A scratch copy of ``pdf`` with box ``off`` turned off and box ``on`` turned on."""
    with open_pdf(pdf) as doc:
        for pi, w in widgets(doc):
            key = lay.key_of(pi, w.field_name) if is_checkbox(w) else None
            if key in (off, on):
                set_widget(w, key == on)
        return save(doc)


def _control_reads(name: str, before: frozenset[str], after: frozenset[str], off: str, on: str) -> list[str]:
    removed, added = sorted(before - after), sorted(after - before)
    if (removed, added) == ([off], [on]):
        return []
    return [
        f"control: the {name} read of a copy with box {off} turned off and box {on} turned on "
        f"saw {removed or 'nothing'} turned off and {added or 'nothing'} turned on, so the gate cannot trust it"
    ]


def control(
    pdf: bytes, spec: FormSpec, lay: Layout, expected: Planned, fa: FieldRead, pa: PixelSeen, pixels: PixelReader
) -> list[str]:
    """The planted two-box change, read both ways: [] when both reads see exactly it."""
    pair = control_boxes(expected, spec)
    if pair is None:
        return ["control: the plan leaves no box to turn off and one to turn on, so neither read can be tested"]
    off, on = pair
    try:
        scratch = flipped(pdf, lay, off, on)
        fb, pb = read_fields(scratch, lay), pixels(scratch)
    except Exception as exc:  # noqa: BLE001 - a control that cannot run is a refusal, never a pass
        return [f"control: the scratch copy could not be made or read ({type(exc).__name__})"]
    out = _control_reads("field", fa.on, fb.on, off, on) + _control_reads("pixel", pa.on, pb.on, off, on)
    if dict(fb.values) != dict(fa.values):
        out.append("control: turning two boxes changed a text field, so the field read cannot be trusted")
    return out


def check(pdf: bytes, spec: FormSpec, expected: Planned, *, pixels: PixelReader | None = None) -> GateResult:
    """``ok`` only when both reads equal the plan and the control saw its planted change."""
    read_pixels = pixels or spec.read_pixels
    try:
        lay = spec.layout(expected.blank_sha256)
    except SpecError as exc:
        return GateResult(MISMATCH, (str(exc),))
    try:
        fa, pa = read_fields(pdf, lay), read_pixels(pdf)
    except Exception as exc:  # noqa: BLE001 - an unreadable filled form is a named mismatch, never a crash
        return GateResult(MISMATCH, (f"the filled form could not be read back ({type(exc).__name__})",))
    found = differences(expected, fa, pa, spec, lay) + control(pdf, spec, lay, expected, fa, pa, read_pixels)
    return GateResult(MISMATCH if found else OK, tuple(found))
