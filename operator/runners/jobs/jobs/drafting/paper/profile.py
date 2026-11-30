"""A firm's style profile for one document type (design.md section 2).

Learned by code at $0 from the firm's own finished papers (``learn.py``), one
JSON per firm per type. Each field holds the values the firm was SEEN to use,
measured off the read ``Paper``, never guessed:

* ``definitions.numbered``: the firm numbers its definitions (true/false);
* ``<region>.marker``: how a region's title is marked in Word, ``heading``
  (a heading style), ``bold`` (a bold-only paragraph), ``caps`` (a capitals
  line) or ``plain``; ``definitions.marker`` is the definitions title's;
* ``term_quote.mark`` (``straight`` / ``curly``) and ``term_quote.punct``
  (the comma ``inside`` or ``outside`` the closing quote, or ``none``);
* ``plural_form``: ``or`` ("X" or "XS"), ``paren`` ("X(S)") or ``none``;
* ``declaration.count_mentions``: how many times the declaration states the
  count; ``declaration.reason_lists``: ``lettered``, ``whole``, ``both`` or
  ``none``; ``declaration.list_style`` (``written`` out or ``ranges``) and the
  noun before a list of one (``list_noun_one``) and of several
  (``list_noun_many``), "No."/"Nos.";
* ``signature.form`` (``table``, ``textbox``, ``lines``) and
  ``signature.position`` (``after_last_item``, or ``absent``);
* ``notes.title``: the title words of the notes for the attorney.

A field whose value differed across the corpus holds every value seen (the
firm keeps two templates of the type); none is silently picked. Read with a
profile, a paper that departs from every value of a field is ``Unread``. A
field with no value (the corpus never had a declaration, say) expects nothing.
``detectors`` records which generic detector (``detect.TITLE``,
``detect.ITEMS``) read the corpus; the reader tries only those.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import vocab
from .model import Block, Paper, Unread

Value = str | int | bool
#: One observation: the value and the block it was measured on.
Seen = tuple[Value, str | None]

SCHEMA = 1
_MARKED = ("definitions", "instructions", "front", *vocab.ATTACHMENTS)
#: Every field, in the order a paper is checked against it.
FIELDS = (
    "type",
    "definitions.numbered",
    *(f"{r}.marker" for r in _MARKED),
    "term_quote.mark",
    "term_quote.punct",
    "plural_form",
    "declaration.count_mentions",
    "declaration.reason_lists",
    "declaration.list_style",
    "declaration.list_noun_one",
    "declaration.list_noun_many",
    "signature.form",
    "signature.position",
    "notes.title",
)
_REGION_OF = {"term_quote": "definitions", "plural_form": "definitions", "signature": "closing"}


def region_of(name: str) -> str:
    head = name.split(".", 1)[0]
    return _REGION_OF.get(head, head)


@dataclass
class StyleProfile:
    """What one firm's papers of one type look like."""

    type: str
    firm: str = ""
    documents: int = 0
    #: Detector kind ("title", "items") to the detectors that read the corpus.
    detectors: dict[str, list[str]] = field(default_factory=dict)
    #: Field (``FIELDS``) to the values seen, in the order first seen.
    values: dict[str, list[Value]] = field(default_factory=dict)

    def variants(self, name: str) -> list[Value]:
        return self.values.get(name, [])

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "type": self.type,
            "firm": self.firm,
            "documents": self.documents,
            "detectors": {k: _one_or_list(v) for k, v in self.detectors.items() if v},
            "values": {k: _one_or_list(self.values[k]) for k in FIELDS if self.values.get(k)},
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> StyleProfile:
        if data.get("schema") != SCHEMA:
            raise ValueError(f"style profile schema {data.get('schema')!r}, expected {SCHEMA}")
        unknown = sorted(set(data.get("values", {})) - set(FIELDS))
        if unknown:
            raise ValueError(f"style profile names unknown fields {unknown}")
        return cls(
            type=str(data["type"]),
            firm=str(data.get("firm", "")),
            documents=int(data.get("documents", 0)),
            detectors={k: _as_list(v) for k, v in data.get("detectors", {}).items()},
            values={k: _as_list(v) for k, v in data.get("values", {}).items()},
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
        return
    first = paper.definitions[0].ids[0]
    out["definitions.numbered"] = [(any(d.number is not None for d in paper.definitions), first)]
    out["term_quote.mark"] = [("curly" if d.quote != '"' else "straight", d.ids[0]) for d in paper.definitions]
    out["term_quote.punct"] = [(d.punct, d.ids[0]) for d in paper.definitions]
    out["plural_form"] = [(d.plural_form, d.ids[0]) for d in paper.definitions]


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


def check(profile: StyleProfile, paper: Paper) -> Unread | None:
    """The first way ``paper`` departs from every value the profile saw for a
    field, or None when it departs from none."""
    seen = measure(paper)
    for name in FIELDS:
        want = profile.variants(name)
        if not want:
            continue
        for value, bid in seen.get(name, []):
            if not _has(want, value):
                expected = _fmt(want[0]) if len(want) == 1 else "one of [" + ", ".join(_fmt(w) for w in want) + "]"
                return Unread(region_of(name), bid, f"profile: {name} expected {expected} got {_fmt(value)}")
    return None


def merge(profile: StyleProfile, paper: Paper) -> None:
    """Add what ``paper`` shows to ``profile``: a new value becomes a variant."""
    profile.documents += 1
    for kind, name in paper.detectors.items():
        got = profile.detectors.setdefault(kind, [])
        if name not in got:
            got.append(name)
    for name, obs in measure(paper).items():
        got_v = profile.values.setdefault(name, [])
        for value, _ in obs:
            if not _has(got_v, value):
                got_v.append(value)
