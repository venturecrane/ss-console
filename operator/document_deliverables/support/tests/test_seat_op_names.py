"""No two mixins of a seat define one op name (2026-12-13).

RealSeat is composed of one mixin per kind of work, and it answers an op by ``getattr(self, f"op_{op}")``. When
two unrelated mixins both define ``op_<name>``, the method resolution order quietly picks one and the other is
unreachable: the request planner's listing (OrderOps, ``{matter_id, dest}``) was shadowed by TakeOps' listing
(``{matter_id}``), and every fresh planned draft ended on a TypeError before any work. A subclass overriding its
own base's op (ChronOps over TakeOps) is a deliberate override and allowed; two classes that are not each
other's base defining one name is the fault.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any

import document_deliverables.support
from document_deliverables.seat.calls import seat_order
from document_deliverables.support.dry_sitting import READ_OPS, DrySeat
from document_deliverables.seat.calls.seat_calls import READS, RealSeat


def _shadowed(cls: type) -> dict[str, list[str]]:
    """Each op name defined by two classes in ``cls``'s MRO where neither is a subclass of the other."""
    owners: dict[str, list[type]] = {}
    for klass in cls.__mro__:
        for name in vars(klass):
            if name.startswith("op_"):
                owners.setdefault(name, []).append(klass)
    out = {}
    for name, classes in owners.items():
        clash = [
            (a, b)
            for i, a in enumerate(classes)
            for b in classes[i + 1 :]
            if not (issubclass(a, b) or issubclass(b, a))
        ]
        if clash:
            out[name] = sorted({k.__name__ for pair in clash for k in pair})
    return out


def _seat_classes() -> list[type]:
    """Every class in the loaded support and seat modules (RealSeat's and DrySeat's imports pull in every op
    mixin) whose MRO holds op_* from more than one class: the composed seats."""
    found: dict[str, type] = {}
    for name, mod in list(sys.modules.items()):
        if (
            not name.startswith(("document_deliverables.support.", "document_deliverables.seat."))
            or ".tests" in name
            or mod is None
        ):
            continue
        for _, cls in inspect.getmembers(mod, inspect.isclass):
            defining = [k for k in cls.__mro__ if any(n.startswith("op_") for n in vars(k))]
            if len(defining) > 1:
                found[f"{cls.__module__}.{cls.__qualname__}"] = cls
    return list(found.values())


def test_no_two_mixins_of_the_real_seat_define_one_op_name() -> None:
    assert _shadowed(RealSeat) == {}


def test_no_composed_seat_class_anywhere_in_the_adapters_shadows_an_op() -> None:
    """The variation the fix was not built from: every composed seat class, not only RealSeat."""
    classes = _seat_classes()
    assert RealSeat in classes  # the walk finds the composition it guards
    assert {c.__qualname__: _shadowed(c) for c in classes if _shadowed(c)} == {}


def test_the_check_itself_catches_two_unrelated_mixins_sharing_a_name() -> None:
    """FALSIFIER: the walk must fail on the shape of the 2026-12-13 fault."""

    class A:
        def op_x(self, matter_id: str) -> None: ...

    class B:
        def op_x(self, matter_id: str, dest: str) -> None: ...

    class Base:
        def op_y(self) -> None: ...

    class Child(Base):
        def op_y(self) -> None: ...  # an override of its own base: allowed

    class Seat(Child, A, B): ...

    assert _shadowed(Seat) == {"op_x": ["A", "B"]}


def test_the_real_seat_answers_the_planners_listing_with_its_dest(tmp_path: Path) -> None:
    class Listing:
        def folder_tree(self, matter_id: str) -> list[dict[str, Any]]:
            return [{"id": "f1", "path": "/Discovery"}]

        def list_files(self, matter_id: str) -> list[dict[str, Any]]:
            return [{"id": "z", "name": "Notice", "ext": "pdf", "folderId": "f1"}]

    repo = Path(document_deliverables.support.__file__).resolve().parents[3]
    seat = RealSeat("hermes-example", repo, log=lambda _: None, scratch=tmp_path)
    seat._ssh_seat = lambda: Listing()  # type: ignore[method-assign]
    dest = tmp_path / seat_order.LISTING
    assert seat("order_listing", {"matter_id": "m-1", "dest": str(dest)}) == {"ok": True, "files": 1}
    assert json.loads(dest.read_text()) == [{"id": "z", "name": "Notice.pdf", "folder": "Discovery"}]
    # a read both seats pass and retry
    assert "order_listing" in READS and "order_listing" in READ_OPS
    seen: list[str] = []

    def inner(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seen.append(op)
        return {"ok": True}

    dry = DrySeat(inner, tmp_path / "dry")
    for op in ("order_listing", "matter_parties"):
        dry(op, {"matter_id": "m"})
    assert seen == ["order_listing", "matter_parties"] and dry.writes == []  # passed to the real seat, never a write
