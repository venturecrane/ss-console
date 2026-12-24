"""Whether a reader can be trusted on this work: copies of some of its asks, with errors in them that code made, are
read beside the real ones (``Plants`` of control/checklist_run.py; this module is itself the part).

What a known error is belongs to the row that asks (``items/reasoning_form.py`` ``Reading.plant``). Here it is only
chosen where, and judged: one copy for each document of each row, and a reader that let one planted error in it pass
is trusted on nothing it said of that document. The same asks always get the same copies, so nothing is kept; the
second reading gets other errors than the first. A copy's answers are never findings.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from random import Random
from typing import Any

from control import checklist as cl
from control.checklist_run import Fault
from control.items.reasoning_form import Reading, ask_id, document_of
from control.ports import Ask


def _by_document(asks: Sequence[Ask]) -> list[list[Ask]]:
    out: dict[str, list[Ask]] = {}
    for a in asks:
        out.setdefault(document_of(a.items[0].item), []).append(a)
    return list(out.values())


def _copies(row: cl.Property, asks: Sequence[Ask], read: int) -> list[tuple[list[Ask], Ask, frozenset[str]]]:
    """For each document: its asks, the copy they are judged by, and the copy's items that must come back broken."""
    reading = cl.built(row)
    if not isinstance(reading, Reading):
        raise Fault(f"not_planted:{row.id}")
    out = []
    for of in _by_document(asks):
        rng = Random("\0".join([str(read), *(a.ask_id for a in of)]))
        one = rng.choice(of)
        made = reading.plant(one, rng)
        if not made.expect or not made.expect <= {i.item for i in made.items}:
            raise Fault(f"not_planted:{row.id}")
        name = ask_id(made.items, made.material, "copy", one.ask_id, str(read))
        out.append((of, replace(one, ask_id=name, items=made.items, material=made.material), made.expect))
    return out


def plant(row: cl.Property, asks: Sequence[Ask], read: int) -> list[Ask]:
    return [copy for _, copy, _ in _copies(row, asks, read)]


def missed(row: cl.Property, asks: Sequence[Ask], read: int, answers: Mapping[str, list[dict[str, Any]]]) -> set[str]:
    out: set[str] = set()
    for of, copy, expect in _copies(row, asks, read):
        caught = {a["item"] for a in answers.get(copy.ask_id, []) if a["answer"] == "broken"}
        if not expect <= caught:
            out |= {a.ask_id for a in of}
    return out


__all__ = ["missed", "plant"]
