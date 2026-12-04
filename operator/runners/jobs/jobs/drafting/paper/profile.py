"""A firm's style profile for one document type (design.md section 2).

Learned by code at $0 from the firm's own finished papers (``learn.py``), one
JSON per firm per type. Each field holds the values the firm was SEEN to use,
measured off the read ``Paper``, never guessed:

* ``definitions.present``: the paper has definitions (true/false);
* ``definitions.numbered``: the firm numbers its definitions (true/false);
* ``<region>.marker``: how a region's title is marked in Word, ``heading``
  (a heading style), ``bold`` (a bold-only paragraph), ``caps`` (a capitals
  line) or ``plain``; ``definitions.marker`` is the definitions title's;
* ``term_quote.mark`` (``straight`` / ``curly``) and ``term_quote.punct``
  (the comma ``inside`` or ``outside`` the closing quote, or ``none``);
* ``plural_form``: ``or`` ("X" or "XS"), ``paren`` ("X(S)") or ``none``;
  ``plural_join``: the word between the two forms of an ``or`` plural as
  written, ``or`` ("X" or "XS" means) or ``and`` ("X" and "XS" mean);
* ``declaration.count_mentions``: how many times the declaration states the
  count; ``declaration.reason_lists``: ``lettered``, ``whole``, ``both`` or
  ``none``; ``declaration.list_style`` (``written`` out or ``ranges``) and the
  noun before a list of one (``list_noun_one``) and of several
  (``list_noun_many``), "No."/"Nos.";
* ``signature.form`` (``table``, ``textbox``, ``lines``) and
  ``signature.position`` (``after_last_item``, or ``absent``);
* ``notes.title``: the title words of the notes for the attorney.

A firm keeps more than one layout of a type (numbered definitions with curly
quotes in one, unnumbered with straight quotes in the other), so the profile
holds a list of ``Template``s: the learner groups the papers by their values
on the ``CORE`` fields (whether definitions are present at all, numbered or
not, curly or straight quotes), and each group is a template whose fields hold
one value where its papers agree. The corpus is the firm's own finished
papers, so every layout in it is the firm's: a group of one paper is a
template too, and the report shows each template's paper count.

Read with a profile, a paper is held to ONE template: the one it fits on the
most fields among those it fits on its core fields, and only that template's
departures are reported (``Unread(region, block, "profile: <field> expected
<v> got <w> (template <name>)")``). A paper that fits no template on its core
fields, a mix of two templates included, is Unread naming the nearest
template and every field it differs on; the nearest is one that agrees on
whether definitions are present, so a paper with definitions is never
explained by a template without them (nor the reverse). A field a template has no value for
(its papers never had a declaration, say) expects nothing. ``detectors``
records which generic detector (``detect.TITLE``, ``detect.ITEMS``) read the
templates' papers; the reader tries only those, in that order.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from . import vocab
from .model import Block, Paper, Unread

Value = str | int | float | bool
#: One observation: the value and the block it was measured on.
Seen = tuple[Value, str | None]

SCHEMA = 3
#: The fields that say which template a paper is: a paper whose values here
#: fit no template is read as none of them. Presence comes first: a template
#: without definitions never fits a paper with them, nor the reverse.
CORE = ("definitions.present", "definitions.numbered", "term_quote.mark")
_MARKED = ("definitions", "instructions", "front", *vocab.ATTACHMENTS)
#: Every field, in the order a paper is checked against it.
FIELDS = (
    "type",
    "definitions.present",
    "definitions.numbered",
    *(f"{r}.marker" for r in _MARKED),
    "term_quote.mark",
    "term_quote.punct",
    "plural_form",
    "plural_join",
    "declaration.count_mentions",
    "declaration.reason_lists",
    "declaration.list_style",
    "declaration.list_noun_one",
    "declaration.list_noun_many",
    "signature.form",
    "signature.position",
    "notes.title",
)
_REGION_OF = {"term_quote": "definitions", "plural_form": "definitions", "plural_join": "definitions"}
_REGION_OF["signature"] = "closing"


def region_of(name: str) -> str:
    head = name.split(".", 1)[0]
    return _REGION_OF.get(head, head)


def _known(values: dict[str, Any], fields: tuple[str, ...] = FIELDS) -> dict[str, list[Any]]:
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise ValueError(f"style profile names unknown fields {unknown}")
    return {k: _as_list(v) for k, v in values.items()}


def _written(values: dict[str, list[Value]], fields: tuple[str, ...] = FIELDS) -> dict[str, Any]:
    return {k: _one_or_list(values[k]) for k in fields if values.get(k)}


@dataclass
class Template:
    """One layout the firm keeps for the type: the values its papers showed.
    Where those papers agree a field holds one value. ``fields`` is the field
    list of the profile's kind (a letter profile keeps its own,
    ``letter_profile.FIELDS``)."""

    fields: ClassVar[tuple[str, ...]] = FIELDS

    name: str
    documents: int = 0
    #: Field (``FIELDS``) to the values seen, in the order first seen.
    values: dict[str, list[Value]] = field(default_factory=dict)

    def variants(self, name: str) -> list[Value]:
        return self.values.get(name, [])

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "documents": self.documents, "values": _written(self.values, self.fields)}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Template:
        return cls(str(data["name"]), int(data.get("documents", 0)), _known(data.get("values", {}), cls.fields))


@dataclass
class StyleProfile:
    """What one firm's papers of one type look like, one ``Template`` per
    layout it keeps."""

    template_cls: ClassVar[type[Template]] = Template
    schema: ClassVar[int] = SCHEMA

    type: str
    firm: str = ""
    documents: int = 0
    #: Detector kind ("title", "items") to the detectors that read the
    #: templates' papers, in the order first seen: the reader's pin order.
    detectors: dict[str, list[str]] = field(default_factory=dict)
    templates: list[Template] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "type": self.type,
            "firm": self.firm,
            "documents": self.documents,
            "detectors": {k: _one_or_list(v) for k, v in self.detectors.items() if v},
            "templates": [t.to_json() for t in self.templates],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> StyleProfile:
        if data.get("schema") != cls.schema:
            raise ValueError(f"style profile schema {data.get('schema')!r}, expected {cls.schema}")
        return cls(
            type=str(data["type"]),
            firm=str(data.get("firm", "")),
            documents=int(data.get("documents", 0)),
            detectors={k: _as_list(v) for k, v in data.get("detectors", {}).items()},
            templates=[cls.template_cls.from_json(t) for t in data.get("templates", [])],
        )

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> StyleProfile:
        return cls.from_json(json.loads(path.read_text(encoding="utf-8")))


def _one_or_list(v: list[Any]) -> Any:
    return v[0] if len(v) == 1 else list(v)


def _as_list(v: Any) -> list[Any]:
    return list(v) if isinstance(v, list) else [v]


def marker(b: Block) -> str:
    if b.heading > 0:
        return "heading"
    if b.bold:
        return "bold"
    return "caps" if b.caps else "plain"


def _region_ids(paper: Paper, name: str) -> list[str]:
    if name == "declaration":
        return paper.declaration.ids if paper.declaration else []
    regions = {
        "definitions": paper.definitions_region,
        "instructions": paper.instructions,
        "front": paper.front,
        "verification": paper.verification,
        "index": paper.index,
        "service": paper.service,
        "notes": paper.notes,
    }
    return regions[name].ids


def _title(paper: Paper, by_id: dict[str, Block], name: str) -> Block | None:
    """The region's title block: its first block when that names the region."""
    ids = _region_ids(paper, name)
    b = by_id.get(ids[0]) if ids else None
    return b if b is not None and vocab.title_region(b.text) == name else None


def _notes_words(text: str) -> str:
    t = vocab.norm(text)
    return next((w for w in vocab.TITLES["notes"] if t == w or t.startswith(w + " ")), t)


def _markers(paper: Paper, by_id: dict[str, Block], out: dict[str, list[Seen]]) -> None:
    for name in _MARKED:
        b = _title(paper, by_id, name)
        if b is not None:
            out[f"{name}.marker"] = [(marker(b), b.id)]
            if name == "notes":
                out["notes.title"] = [(_notes_words(b.text), b.id)]


def _definitions(paper: Paper, out: dict[str, list[Seen]]) -> None:
    if not paper.definitions:
        at = (paper.definitions_region.ids or paper.title.ids or [None])[0]
        out["definitions.present"] = [(False, at)]
        return
    out["definitions.present"] = [(True, paper.definitions[0].ids[0])]
    first = paper.definitions[0].ids[0]
    out["definitions.numbered"] = [(any(d.number is not None for d in paper.definitions), first)]
    out["term_quote.mark"] = [("curly" if d.quote != '"' else "straight", d.ids[0]) for d in paper.definitions]
    out["term_quote.punct"] = [(d.punct, d.ids[0]) for d in paper.definitions]
    out["plural_form"] = [(d.plural_form, d.ids[0]) for d in paper.definitions]
    joins: list[Seen] = [(d.plural_join, d.ids[0]) for d in paper.definitions if d.plural_join]
    if joins:
        out["plural_join"] = joins


def _declaration(paper: Paper, out: dict[str, list[Seen]]) -> None:
    d = paper.declaration
    if d is None:
        return
    head = d.ids[0] if d.ids else None
    out["declaration.count_mentions"] = [(len(d.count_mentions), head)]
    lettered = any(r.reason for r in d.reason_lists)
    whole = any(not r.reason for r in d.reason_lists)
    form = "both" if lettered and whole else "lettered" if lettered else "whole" if whole else "none"
    out["declaration.reason_lists"] = [(form, head)]
    many = [r for r in d.reason_lists if len(r.numbers) > 1]
    out["declaration.list_style"] = [("ranges" if r.ranged else "written", r.id) for r in many]
    out["declaration.list_noun_one"] = [(r.noun, r.id) for r in d.reason_lists if len(r.numbers) == 1]
    out["declaration.list_noun_many"] = [(r.noun, r.id) for r in many]


def _signature(paper: Paper, by_id: dict[str, Block], out: dict[str, list[Seen]]) -> None:
    own = [by_id[i] for i in paper.closing.ids if i in by_id]
    if not own:
        last = paper.items[-1].ids[-1] if paper.items else None
        out["signature.position"] = [("absent", last)]
        return
    form = "table" if any(b.in_table for b in own) else "textbox" if any(b.in_textbox for b in own) else "lines"
    out["signature.form"] = [(form, own[0].id)]
    out["signature.position"] = [("after_last_item", own[0].id)]


def measure(paper: Paper) -> dict[str, list[Seen]]:
    """Every style value this paper shows, per field, with the block each was
    measured on. A field the paper gives no evidence for is absent."""
    by_id = {b.id: b for b in paper.blocks}
    title = paper.title.ids[0] if paper.title.ids else None
    out: dict[str, list[Seen]] = {"type": [(paper.type, title)]}
    _markers(paper, by_id, out)
    _definitions(paper, out)
    _declaration(paper, out)
    if paper.items:
        _signature(paper, by_id, out)
    return {k: v for k, v in out.items() if v}


def _has(values: list[Value], v: Value) -> bool:
    """``v`` is among ``values``, a bool never equal to an int (True is not 1)."""
    return any(v == w and type(v) is type(w) for w in values)


def _fmt(v: Value) -> str:
    return json.dumps(v, ensure_ascii=False) if isinstance(v, bool) else str(v)


def _expected(want: list[Value]) -> str:
    return _fmt(want[0]) if len(want) == 1 else "one of [" + ", ".join(_fmt(w) for w in want) + "]"


@dataclass(frozen=True)
class _Miss:
    name: str
    want: list[Value]
    got: Value
    block: str | None

    def text(self) -> str:
        return f"{self.name} expected {_expected(self.want)} got {_fmt(self.got)}"


@dataclass(frozen=True)
class _Fit:
    template: Template
    #: Fields the template holds every value of the paper's for.
    fits: int
    misses: list[_Miss]

    @property
    def core_misses(self) -> list[_Miss]:
        return [m for m in self.misses if m.name in CORE]


def _fit(t: Template, seen: dict[str, list[Seen]]) -> _Fit:
    fits, misses = 0, []
    for name in FIELDS[1:]:
        want, obs = t.variants(name), seen.get(name, [])
        if not want or not obs:
            continue
        bad = [(v, b) for v, b in obs if not _has(want, v)]
        if bad:
            misses.append(_Miss(name, want, bad[0][0], bad[0][1]))
        else:
            fits += 1
    return _Fit(t, fits, misses)


def _best(fits: list[_Fit]) -> _Fit:
    """The template fitting the most fields; the profile's order on a tie."""
    return max(fits, key=lambda f: f.fits)


def _nearness(f: _Fit) -> tuple[bool, int, int]:
    """How near a template the paper fits on no core field is: agreeing on
    whether definitions are present first, then the fewest core fields
    differing, then the most fields fitted (the profile's order on a tie)."""
    presence = not any(m.name == "definitions.present" for m in f.core_misses)
    return presence, -len(f.core_misses), f.fits


def check(profile: StyleProfile, paper: Paper) -> Unread | None:
    """The first way ``paper`` departs from the firm's style, or None (see the
    module docstring: one template, chosen on its core fields then on the
    most fields fitted)."""
    seen = measure(paper)
    got, at = seen["type"][0]
    if got != profile.type:
        return Unread("type", at, f"profile: type expected {profile.type} got {_fmt(got)}")
    if not profile.templates:
        return None
    fits = [_fit(t, seen) for t in profile.templates]
    in_core = [f for f in fits if not f.core_misses]
    if not in_core:
        near = max(fits, key=_nearness)
        why = "; ".join(m.text() for m in near.misses)
        first = near.misses[0]
        core = ", ".join(CORE)
        return Unread(
            region_of(first.name),
            first.block,
            f"profile: fits no template on {core}; nearest {near.template.name}: {why}",
        )
    best = _best(in_core)
    if not best.misses:
        return None
    m = best.misses[0]
    return Unread(region_of(m.name), m.block, f"profile: {m.text()} (template {best.template.name})")


def add(t: Template, paper: Paper) -> None:
    """Add what ``paper`` shows to template ``t``: a value its papers have not
    shown becomes a variant."""
    t.documents += 1
    for name, obs in measure(paper).items():
        got = t.values.setdefault(name, [])
        for value, _ in obs:
            if not _has(got, value):
                got.append(value)


def core_key(paper: Paper) -> tuple[tuple[str, ...] | None, ...]:
    """The paper's values on the ``CORE`` fields: papers sharing it are one layout."""
    seen = measure(paper)
    return tuple(tuple(sorted({_fmt(v) for v, _ in seen[n]})) if n in seen else None for n in CORE)
