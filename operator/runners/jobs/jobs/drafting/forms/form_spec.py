"""What the filler (``form_fill.py``) and the gate (``form_gate.py``) need to
know about one fillable court form: its ``FormSpec``.

A spec is data plus the form's own rules, never code that fills:

* ``blanks``: the form's blanks, each keyed by its sha256 (the catalogue's,
  plus a firm blank derived at run time, ``with_blank``),
  each a ``Layout``: the text field of every role and the checkbox of every
  box, as THAT blank names them (the court's blank and a firm's own copy are
  different builds of one printed form);
* ``page_text_sha256``: each page's printed text, which every blank must print;
* ``box_keys``: every box of the form, in form order;
* the field plan: ``roles`` a plan may type, ``never_typed`` roles a plan may
  never fill (a line the firm serves empty), ``multiline`` roles that may
  hold line breaks;
* ``rules``: the form's own plan rules (DISC-001: one definition box, at
  least one interrogatory), one sentence per problem;
* ``read_pixels``: which boxes a filled PDF's rendered pages show checked,
  the gate's second read.

DISC-001 is the first spec (``disc001.spec``). No pymupdf here: a spec is
pure data, so a form's spec can be built and checked anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping

BLANK_KINDS = frozenset({"court", "firm"})


class SpecError(ValueError):
    """A spec, a layout, or a blank the spec has no layout for."""


@dataclass(frozen=True)
class Field:
    """A text field of the form, by the role its printed label gives it."""

    role: str
    name: str  # the AcroForm field name, as that blank has it
    page: int
    rect: tuple[float, float, float, float]
    label: str  # the label printed beside it


@dataclass(frozen=True)
class Widget:
    """A checkbox of one blank, by the box of the form it sits in."""

    key: str
    name: str
    page: int
    rect: tuple[float, float, float, float]


@dataclass(frozen=True)
class Layout:
    """One blank's fields, keyed by its sha256: "court" (the Judicial Council's)
    or "firm" (a firm's own copy, which may carry no widget that is not a form
    field). A push button holding no value (the court blank's Print, Save,
    Reset) is never in a layout, not even as an extra
    (``blank_layout.is_push_button``)."""

    sha256: str
    kind: str
    fields: Mapping[str, Field]  # role -> its text field
    boxes: Mapping[str, Widget]  # box key -> its checkbox
    extras: tuple[str, ...]  # every other widget's name, push buttons aside

    def role_of(self, page: int, name: str) -> str | None:
        return next((r for r, f in self.fields.items() if f.page == page and f.name == name), None)

    def key_of(self, page: int, name: str) -> str | None:
        return next((k for k, w in self.boxes.items() if w.page == page and w.name == name), None)


@dataclass(frozen=True)
class PixelSeen:
    """What the rendered pages show: boxes with ink inside, pages that did not register."""

    on: frozenset[str]
    unreadable: tuple[int, ...] = ()


PlanRules = Callable[[Mapping[str, str], tuple[str, ...]], list[str]]
PixelReader = Callable[[bytes], PixelSeen]


@dataclass(frozen=True)
class FormSpec:
    form: str  # the form and revision, as refusals name it ("DISC-001 [Rev. January 1, 2024]")
    blanks: Mapping[str, Layout]  # blank sha256 -> its layout
    page_text_sha256: tuple[str, ...]
    box_keys: tuple[str, ...]  # every box, in form order
    roles: tuple[str, ...]  # every text role of the form
    never_typed: frozenset[str]
    multiline: frozenset[str]
    rules: PlanRules
    read_pixels: PixelReader

    @property
    def pages(self) -> int:
        return len(self.page_text_sha256)

    def layout(self, sha256: str) -> Layout:
        try:
            return self.blanks[sha256]
        except KeyError:
            raise SpecError(
                f"no layout for the blank {sha256}: derive it from the firm's stocked copy "
                "(firm_blank.derive) and add it with with_blank"
            ) from None

    def with_blank(self, lay: Layout) -> "FormSpec":
        """This spec with one more blank's layout, derived at run time from a
        firm's stocked copy (``firm_blank.derive``) and never committed: a
        firm's blank is kept beside its stocked copy, not in the catalogue."""
        return replace(self, blanks={**self.blanks, lay.sha256: lay})


def _rect(raw: Any) -> tuple[float, float, float, float]:
    a, b, c, d = (float(v) for v in raw)
    return (a, b, c, d)


def parse_layout(
    sha: str,
    raw: Mapping[str, Any],
    *,
    roles: tuple[str, ...],
    optional: frozenset[str],
    keys: tuple[str, ...],
    read_only: bool = False,
) -> Layout:
    """One blank's layout from its catalogue entry, or ``SpecError`` naming
    every way it is not the form's: a required role missing, an unknown role,
    not one checkbox per box in form order, a firm copy with extra widgets
    (allowed in a ``read_only`` layout: a revision read, never filled)."""
    fields = {
        str(r): Field(str(r), str(f["name"]), int(f["page"]), _rect(f["rect"]), str(f["label"]))
        for r, f in raw["fields"].items()
    }
    boxes = {str(k): Widget(str(k), str(w["name"]), int(w["page"]), _rect(w["rect"])) for k, w in raw["boxes"].items()}
    lay = Layout(sha, str(raw["kind"]), fields, boxes, tuple(str(n) for n in raw["extras"]))
    problems = []
    if lay.kind not in BLANK_KINDS:
        problems.append(f"kind {lay.kind!r} is not one of {sorted(BLANK_KINDS)}")
    known: set[str] = set(roles)
    if not known - optional <= set(fields) <= known:
        problems.append(f"roles {sorted(fields)} are not the form's")
    if tuple(boxes) != keys:
        problems.append("its checkboxes are not one per box of the form, in form order")
    if lay.kind == "firm" and lay.extras and not read_only:  # a read-only layout is read, never filled
        problems.append("a firm's blank carries widgets that are not form fields")
    if problems:
        raise SpecError(f"the layout of blank {sha}: " + "; ".join(problems))
    return lay
