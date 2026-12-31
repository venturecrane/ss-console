"""Which library slot a row's drafted paper is of, and what that slot holds: the one home the format check
(result_format.py), the structure check (result_structure.py) and the checking agent's structure question
(structure_question.py) take a paper's references from.

WHY (2026-12-22, the first real checked request). A complaint was drafted; the row's own slot was laid with nothing
(its choice record listing no base and no example) while two other slots the lead had pulled held examples of other
kinds. The format check took the examples of the lead's last pull that held any (result_format ``examples_dirs``,
asked.json, which an empty pull never replaces), the structure check every slot's (result_structure ``references``),
so the complaint was measured against another kind's papers and refused for differing from them. A paper is
compared only with references of its own slot.

The paper's slot comes from the row and the lead's own pulls, never from what the paper looks like:

* the row's own slots (handover_job ``library_slots``: its document class, else its lane's), with each library folder
  the lead pulled under another name for the same slot (handover_job ``same_slot``);
* a row that names none: the one slot the lead pulled (its choice records, ``library/<slot>/examples/choice.json``,
  and asked.json); with none pulled, what the claim laid out at ``inputs/examples`` and ``inputs/base``;
* a row that names none with several slots pulled: not known (:data:`UNKNOWN`), and nothing is compared by code.

A slot's papers are what ``library`` laid in ``library/<slot>/``; for a slot ``library`` never answered, what the
claim laid of it (library_lead ``answered``). A known slot holding no base and no example is :data:`EMPTY`: nothing
is compared, and one note says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

from packs.law_ca.documents.chosen import CHOICE

EMPTY, UNKNOWN = "no_firm_example_of_this_kind", "slot_not_known"
SAY = {
    EMPTY: (
        "The firm's Document Library holds no form and no finished example of this kind, so its format and its "
        "sections were compared with nothing: draft it from the firm's closest own paper and say so."
    ),
    UNKNOWN: (
        "Which kind of the firm's papers this one is could not be told (the row names no kind and several kinds were "
        "laid out), so its format was compared with nothing: run row_tools library for its own kind."
    ),
}


class Slot(NamedTuple):
    """A library slot by its folder name, and its base and examples folders holding a Word file (None: none)."""

    name: str
    base: Path | None
    examples: Path | None


class Own(NamedTuple):
    """The paper's slot(s) (``known``), or the slots the lead pulled when it is not known, which are not its own."""

    known: bool
    slots: tuple[Slot, ...]

    @property
    def examples(self) -> list[Path]:
        return [s.examples for s in self.slots if s.examples is not None] if self.known else []

    @property
    def bases(self) -> list[Path]:
        return [s.base for s in self.slots if s.base is not None] if self.known else []

    @property
    def empty(self) -> bool:
        """A slot named, and none of its own holds a paper."""
        return self.known and bool(self.slots) and not self.examples and not self.bases

    @property
    def alone(self) -> bool:
        """A paper of the row is compared with nothing of its own: its slot named and empty, or not known."""
        return self.empty or not self.known

    def note(self, file: str) -> dict[str, Any] | None:
        """The one note of a paper compared with nothing for its slot, None when it has papers to compare with."""
        if not self.known:
            return {"code": UNKNOWN, "file": file, "say": SAY[UNKNOWN]}
        if self.empty:
            return {"code": EMPTY, "file": file, "slot": self.slots[0].name, "say": SAY[EMPTY]}
        return None


def _docx(folder: Path) -> bool:
    return folder.is_dir() and any(p.suffix.lower() == ".docx" for p in folder.iterdir())


def _held(folder: Path) -> Path | None:
    """``folder`` when it holds a Word file, or cannot be listed (its reader says so); None when it holds none."""
    try:
        return folder if _docx(folder) else None
    except OSError:
        return folder


def pulled(home: Path) -> list[str]:
    """Every slot the lead's own ``library`` calls laid out in the row's home, by folder name."""
    from document_deliverables.support.result_format import _asked

    lib = home / "library"
    names = {p.parent.parent.name for p in lib.glob(f"*/examples/{CHOICE}")}
    return sorted(names | {sub or kind for kind, sub in _asked(home) if (lib / (sub or kind)).is_dir()})


def _slot(home: Path, name: str, laid: str | None) -> Slot:
    """A slot's papers: ``library``'s once it answered for it, else what the claim laid of it (``laid``, its sub-folder
    of ``inputs/examples`` and ``inputs/base``; None for none)."""
    lib, inputs = home / "library" / name, home / "inputs"
    if (lib / "examples" / CHOICE).is_file() or laid is None:
        return Slot(name, _held(lib / "base"), _held(lib / "examples"))
    base, examples = _held(lib / "base"), _held(lib / "examples")
    return Slot(name, base or _held(inputs / "base" / laid), examples or _held(inputs / "examples" / laid))


def own(home: Path, row: dict[str, Any]) -> Own:
    """The paper's own slot(s) and their papers (module doc)."""
    from document_deliverables.support.handover_job import library_slots, same_slot
    from document_deliverables.support.result_format import _asked

    rows, lead = library_slots(row), pulled(home)
    if rows:
        names = {sub or kind: sub for kind, sub in rows}
        for p in lead:
            match = next((sub for kind, sub in rows if same_slot(sub or kind, p) or same_slot(kind, p)), None)
            if p not in names and match is not None:
                names[p] = match
        slots = tuple(_slot(home, n, sub) for n, sub in names.items())
        asked = {sub or kind for kind, sub in _asked(home)}  # of a kind's several slots, the one the lead last asked
        chose = tuple(s for s in slots if s.name in asked and (s.base or s.examples))
        return Own(True, chose if len(slots) > 1 and chose else slots)
    if len(lead) == 1:
        return Own(True, (_slot(home, lead[0], None),))
    if lead:
        return Own(False, tuple(_slot(home, n, None) for n in lead))
    inputs = home / "inputs"
    root = Slot("", _held(inputs / "base"), _held(inputs / "examples"))
    return Own(True, (root,) if root.base or root.examples else ())


def laid(home: Path, row: dict[str, Any]) -> list[Slot]:
    """Every slot laid out in the row's home: each ``library/<slot>``, and the row's own as :func:`own` reads them."""
    lib, mine = home / "library", own(home, row)
    out = {s.name: s for s in mine.slots if mine.known}
    for d in sorted(lib.iterdir()) if lib.is_dir() else []:
        if d.is_dir() and d.name not in out:
            out[d.name] = _slot(home, d.name, None)
    return list(out.values())


class Pair(NamedTuple):
    """The slots one paper is compared with (each holding a paper), the note when it is compared with none, and
    whether it was paired by carrying a slot's own sections (``carried``) rather than by the row's record."""

    slots: tuple[Slot, ...]
    note: dict[str, Any] | None
    carried: bool = False


def folder(slot: Slot) -> Path:
    """The folder a slot is compared by: its examples, or its base standing alone as its one paper."""
    return slot.examples or slot.base  # type: ignore[return-value]


def pair(home: Path, row: dict[str, Any], name: str, data: bytes, memo: Any = None) -> Pair:
    """The slots paper ``name`` is compared with, in this order: the row's record naming its slot and that slot
    holding nothing (:data:`EMPTY`, compared with nothing, whatever other kinds hold); another slot laid out whose own
    sections the paper carries (result_structure ``share`` at least ``KIN``) where it carries under that of its own
    slot's (a checklist made on a brief's row is held to the checklist); its own slots (:func:`own`); its slot not known
    (:data:`UNKNOWN`) unless it carries a slot's sections; else none laid at all."""
    from document_deliverables.support import result_structure as rs

    mine = own(home, row)
    if mine.empty:
        return Pair((), mine.note(name))
    memo = memo or rs._Memo()
    ours = [s for s in mine.slots if (s.base or s.examples) and mine.known]
    shares = [(rs.share(data, memo.papers(folder(s))[2], memo), s) for s in laid(home, row) if s.base or s.examples]
    held = max((p for p, s in shares if s in ours), default=0.0)
    best = max((p for p, s in shares if s not in ours), default=0.0)
    if best >= rs.KIN and held < rs.KIN:  # of another kind by its sections, and not of its own
        return Pair(tuple(s for p, s in shares if p == best and s not in ours), None, True)
    if not mine.known:
        return Pair((), mine.note(name))
    return Pair(tuple(ours), None)


__all__ = ["EMPTY", "SAY", "UNKNOWN", "Own", "Pair", "Slot", "folder", "laid", "own", "pair", "pulled"]
