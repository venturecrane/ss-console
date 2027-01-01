"""The official form interrogatory text, as data (``tools/forms/build_catalog.py`` makes it).

``load()`` returns the catalogue of one form revision: per interrogatory
number its section, the official text exactly as printed (whitespace
normalised, line-break hyphenation repaired), its lettered subparts, the
defined terms it uses, what it repeats over where the form's words say so,
and the page and rectangle of its checkbox; a hash of each page's text, which
the blank check holds every blank to; and per blank (keyed by its sha256: the
court's, and each firm copy added by the build tool) its ``form_spec.Layout``:
the text field of each role (``ROLES``) and the checkbox of each box, as that
blank names them. ``disc001.spec`` makes the form's ``FormSpec`` from it.
The data ships as a JSON file in this package, beside this module (the wheel
ships non-Python package files, as the chronology kind's prompts and drug
list show).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from .form_spec import Layout, SpecError, parse_layout

DISC_001 = "DISC-001"
#: form id -> revision -> the catalogue file in this package.
_FILES: Mapping[str, Mapping[str, str]] = {
    DISC_001: {
        "Rev. January 1, 2024": "disc001-rev-2024-01-01.json",
        "Rev. January 1, 2008": "disc001-rev-2008-01-01.json",
    }
}
#: The revision a served DISC-001 prints today.
CURRENT = "Rev. January 1, 2024"
#: The revision before it, which the firm served for years: read for its boxes
#: and printed text only, never filled (its caption is free lines, not labelled
#: fields), so its layouts are box-only. A set on it counts for box choice
#: through ``revision_map``.
REV_2008 = "Rev. January 1, 2008"
#: The revisions the filler fills: their layouts carry every role.
FILLABLE: frozenset[str] = frozenset({CURRENT})
REPEATS = frozenset({"provider", "employer", "person", "item", "vehicle", "none", "unknown"})
#: Every text field a propounding party fills, by role (the build tool finds
#: each one from the label printed beside it; its FIELD_LABELS keys are these).
ROLES = (
    "attorney_name", "bar_number", "firm_name", "street", "city", "state", "zip", "telephone", "fax",
    "email", "attorney_for", "county", "short_title", "case_number", "asking_party", "answering_party",
    "set_number", "date", "definition_text", "signature_name",
)  # fmt: skip
#: The roles a read-only revision's layout carries: the caption lines a set
#: count reads (``blank_layout.READ_ROLES``).
READ_ROLES = ("asking_party", "answering_party", "set_number")
#: Roles a blank may lack: the court's blank has no signature-name field.
OPTIONAL_ROLES: frozenset[str] = frozenset({"signature_name"})


class CatalogueError(SpecError):
    """An unknown form or revision, or a number the form does not carry."""


def ws(text: str) -> str:
    """Whitespace normalised: the comparison every check makes."""
    return " ".join(text.split())


@dataclass(frozen=True)
class Box:
    page: int  # 0-based page of the official form
    rect: tuple[float, float, float, float]  # the printed box, PDF points, origin top-left
    widget: tuple[float, float, float, float]  # the AcroForm checkbox inside it


@dataclass(frozen=True)
class Interrogatory:
    number: str
    section: str
    stem: str
    subparts: tuple[tuple[str, str], ...]
    text: str
    defined_terms: tuple[str, ...]
    repeats_over: str
    box: Box

    @property
    def letters(self) -> tuple[str, ...]:
        return tuple(k for k, _ in self.subparts)


@dataclass(frozen=True)
class Section:
    number: str
    title: str  # as the form's own table of contents prints it
    heading: str  # as printed above the section in the body


@dataclass(frozen=True)
class Catalogue:
    form: str
    revision: str
    sha256: str
    sections: tuple[Section, ...]
    interrogatories: tuple[Interrogatory, ...]
    definitions: tuple[tuple[str, str], ...]
    instructions_answering: tuple[tuple[str, str], ...]
    definition_boxes: Mapping[str, Box]
    page_size: tuple[float, float]
    blanks: Mapping[str, Layout]  # blank sha256 -> its layout
    page_text_sha256: tuple[str, ...]  # each page's text layer, whitespace normalised
    #: Each page's printed lines that reach into its top or bottom band: a mark
    #: there that touches none of them may be removed (``firm_blank.remove_margin_marks``).
    page_band_lines: tuple[tuple[tuple[float, ...], ...], ...] = ()
    #: Each page's lines the court's blank draws through its widgets (its
    #: buttons' captions): (text, rectangle). A copy that prints one flattened, in
    #: its place, has it removed (``firm_blank.remove_margin_marks``).
    page_widget_lines: tuple[tuple[tuple[str, tuple[float, ...]], ...], ...] = ()
    #: Each page's push buttons on the court's blank: (rectangle, clear), clear
    #: when the court's page draws nothing inside it. A copy must render blank in
    #: every clear one; a flattened caption there is removed with its whole button.
    page_push_buttons: tuple[tuple[tuple[tuple[float, ...], bool], ...], ...] = ()
    #: Each page's pictures as the court's own blank draws them (rectangles): a
    #: firm copy that draws any other is refused (``firm_blank.layout_of``).
    page_images: tuple[tuple[tuple[float, ...], ...], ...] = ()

    @property
    def pages(self) -> int:
        return len(self.page_text_sha256)

    @property
    def box_keys(self) -> tuple[str, ...]:
        """Every box on the form, in form order: the interrogatories, then Sec. 4(a)."""
        return (*self.numbers, *self.definition_boxes)

    @property
    def numbers(self) -> tuple[str, ...]:
        return tuple(i.number for i in self.interrogatories)

    def get(self, number: str) -> Interrogatory:
        for i in self.interrogatories:
            if i.number == number:
                return i
        raise CatalogueError(f"{number} is not an interrogatory on {self.form} [{self.revision}]")

    def has(self, number: str) -> bool:
        return number in self.numbers

    def position(self, number: str) -> int:
        """Form order: the index of ``number`` among the form's interrogatories."""
        try:
            return self.numbers.index(number)
        except ValueError:
            raise CatalogueError(f"{number} is not an interrogatory on {self.form} [{self.revision}]") from None

    def section_of(self, number: str) -> Section:
        sec = self.get(number).section
        return next(s for s in self.sections if s.number == sec)


def _box(raw: Mapping[str, Any]) -> Box:
    return Box(int(raw["page"]), tuple(float(v) for v in raw["rect"]), tuple(float(v) for v in raw["widget"]))  # type: ignore[arg-type]


def from_data(data: Mapping[str, Any]) -> Catalogue:
    items = tuple(
        Interrogatory(
            number=str(i["number"]),
            section=str(i["section"]),
            stem=str(i["stem"]),
            subparts=tuple((str(k), str(t)) for k, t in i["subparts"]),
            text=str(i["text"]),
            defined_terms=tuple(str(t) for t in i["defined_terms"]),
            repeats_over=str(i["repeats_over"]),
            box=_box(i["box"]),
        )
        for i in data["interrogatories"]
    )
    bad = [i.number for i in items if i.repeats_over not in REPEATS]
    if bad:
        raise CatalogueError(f"repeats_over not one of {sorted(REPEATS)}: {bad}")
    pages = tuple(str(h) for h in data["source"]["page_text_sha256"])
    if len(pages) != int(data["source"]["pages"]):
        raise CatalogueError("the catalogue holds a page text hash for some pages only")
    buttons = data["source"].get("page_push_buttons")
    if buttons is not None and len(buttons) != len(pages):
        raise CatalogueError("the catalogue holds push buttons for some pages only")
    captions = data["source"].get("page_widget_lines")
    if captions is not None and len(captions) != len(pages):
        raise CatalogueError("the catalogue holds widget lines for some pages only")
    band = data["source"].get("page_band_lines")
    if band is not None and len(band) != len(pages):
        raise CatalogueError("the catalogue holds band lines for some pages only")
    images = data["source"].get("page_images")
    if images is not None and len(images) != len(pages):
        raise CatalogueError("the catalogue holds a picture record for some pages only")
    keys = (*(i.number for i in items), *(str(k) for k in data["definition_boxes"]))
    fills = str(data["revision"]) in FILLABLE
    roles = ROLES if fills else READ_ROLES
    try:
        blanks = {
            str(sha): parse_layout(str(sha), raw, roles=roles, optional=OPTIONAL_ROLES, keys=keys, read_only=not fills)
            for sha, raw in data["blanks"].items()
        }
    except SpecError as exc:
        raise CatalogueError(str(exc)) from None
    court = blanks.get(str(data["source"]["sha256"]))
    if court is None or court.kind != "court":
        raise CatalogueError("the catalogue holds no court layout for its own source blank")
    return Catalogue(
        form=str(data["form"]),
        revision=str(data["revision"]),
        sha256=str(data["source"]["sha256"]),
        sections=tuple(Section(str(s["number"]), str(s["title"]), str(s["heading"])) for s in data["sections"]),
        interrogatories=items,
        definitions=tuple((str(k), str(t)) for k, t in data["definitions"]),
        instructions_answering=tuple((str(k), str(t)) for k, t in data["instructions_answering"]),
        definition_boxes={str(k): _box(v) for k, v in data["definition_boxes"].items()},
        page_size=(float(data["page_size"][0]), float(data["page_size"][1])),
        blanks=blanks,
        page_text_sha256=pages,
        page_images=tuple(
            tuple(tuple(float(v) for v in r) for r in page) for page in data["source"].get("page_images") or ()
        ),
        page_push_buttons=tuple(
            tuple((tuple(float(v) for v in r), bool(c)) for r, c in page)
            for page in data["source"].get("page_push_buttons") or ()
        ),
        page_widget_lines=tuple(
            tuple((str(t), tuple(float(v) for v in r)) for t, r in page)
            for page in data["source"].get("page_widget_lines") or ()
        ),
        page_band_lines=tuple(
            tuple(tuple(float(v) for v in r) for r in page) for page in data["source"].get("page_band_lines") or ()
        ),
    )


def revisions(form: str = DISC_001) -> tuple[str, ...]:
    """Every catalogued revision of ``form``, newest first as listed, read-only ones included."""
    return tuple(_FILES.get(form, {}))


def fillable(cat: Catalogue) -> bool:
    return cat.revision in FILLABLE


def raw_data(form: str = DISC_001, revision: str = CURRENT, *, read_only: bool = False) -> dict[str, Any]:
    """A revision's catalogue data. Only a fillable revision unless ``read_only``:
    the answering kind of work and the filler never take a revision read for its boxes only."""
    name = _FILES.get(form, {}).get(revision)
    if name is None or not (read_only or revision in FILLABLE):
        raise CatalogueError(f"no catalogue for {form} [{revision}]")
    return json.loads((Path(__file__).resolve().parent / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def load(form: str = DISC_001, revision: str = CURRENT) -> Catalogue:
    """A fillable revision's catalogue (the answering kind of work and the filler)."""
    return from_data(raw_data(form, revision))


@lru_cache(maxsize=4)
def load_any(form: str = DISC_001, revision: str = CURRENT) -> Catalogue:
    """Any catalogued revision, a read-only one included (the firm's own past
    sets, read for their boxes, ``pattern`` and ``set_count``)."""
    return from_data(raw_data(form, revision, read_only=True))
