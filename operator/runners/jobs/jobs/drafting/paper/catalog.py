"""One recipe per PI discovery document type (design.md sections 1 (a) and 4).

This is the vertical layer: California law-level facts, the same for every
firm. A recipe names the type's item label words, the regions every paper of
the type must have, the operations a lane may run on it, whether the 35-limit
binds it and which statute its declaration for additional discovery cites, and
the proof key each lane's jobs of the type wait on
(``document-drafter.<type>.<lane>``). How a firm lays any of this out is its
style profile (``profile.py``), never here.

The 35-limit (CCP 2030.030 for specially prepared interrogatories, 2033.030
for requests for admission) binds a set of those two types only: over 35 to
one party, counting what was already propounded to it, the set needs the
declaration (CCP 2030.050, 2033.050). A request for production has no limit
and never a declaration.

Shadow only: the revise lane reads ``LIMITED`` and ``ADDABLE`` from here
(``revise/propounded.py``); nothing live reads a recipe yet.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..counts import STATUTORY_LIMIT as LIMIT

#: The regions a paper has, in order (``model.Paper``).
REGIONS = (
    "caption",
    "title",
    "ident",
    "front",
    "definitions",
    "instructions",
    "items",
    "closing",
    "declaration",
    "verification",
    "index",
    "service",
    "notes",
)
_SET_REGIONS = ("caption", "title", "ident", "items", "closing")
_RESPONSE_REGIONS = (*_SET_REGIONS, "verification")

#: Operations, by the lane that runs them (design.md section 4).
_SET_DRAFT = ("new", "add_items", "define", "attach_declaration")
_SET_REVISE = ("define", "add", "follow_up", "cut", "reword")
_RESPONSE_DRAFT = ("new", "restate", "answer", "object", "verification")
_RESPONSE_REVISE = ("answer", "object", "reword")


@dataclass(frozen=True)
class Recipe:
    type: str
    #: The item label words ("SPECIAL INTERROGATORY"); a response restates them.
    label: str
    #: "set" (propounded), "response", or "amended".
    kind: str
    regions: tuple[str, ...]
    #: Lane name to the operations it may run on a paper of this type.
    operations: dict[str, tuple[str, ...]]
    #: The statute that limits the type to 35 without a declaration, or None.
    limit_statute: str | None = None
    #: The statute the declaration for additional discovery cites, or None.
    declaration_statute: str | None = None
    #: Requests may be added to a filed set of this type by the revise lane.
    addable: bool = False
    #: The type the paper answers, for a response ("special_interrogatories").
    answers: str | None = None

    @property
    def limited(self) -> bool:
        return self.limit_statute is not None

    @property
    def lanes(self) -> tuple[str, ...]:
        return tuple(self.operations)

    def proof_key(self, lane: str) -> str:
        """The lane key its jobs on this type wait on (``lane_proof.py``)."""
        if lane not in self.operations:
            raise KeyError(f"{self.type} has no {lane} lane")
        return f"document-drafter.{self.type}.{lane}"

    def needs_declaration(self, count: int, prior: int = 0) -> bool:
        """A set of ``count`` to a party already propounded ``prior`` of the
        type needs the declaration: a limited type, over 35 in all."""
        return self.limited and count + max(prior, 0) > LIMIT

    def allows(self, lane: str, op: str) -> bool:
        return op in self.operations.get(lane, ())


def _set(type_: str, label: str, limit: str | None, decl: str | None, addable: bool = False) -> Recipe:
    ops = {"first_draft": _SET_DRAFT, "revise": _SET_REVISE}
    if decl is None:
        ops = {lane: tuple(o for o in got if o != "attach_declaration") for lane, got in ops.items()}
    return Recipe(type_, label, "set", _SET_REGIONS, ops, limit, decl, addable)


def _response(answers: str, label: str, index: bool = False) -> Recipe:
    draft = (*_RESPONSE_DRAFT, "build_index") if index else _RESPONSE_DRAFT
    ops = {"first_draft": draft, "revise": _RESPONSE_REVISE}
    return Recipe(f"responses_to_{answers}", label, "response", _RESPONSE_REGIONS, ops, answers=answers)


RECIPES: dict[str, Recipe] = {
    r.type: r
    for r in (
        _set("special_interrogatories", "SPECIAL INTERROGATORY", "2030.030", "2030.050", addable=True),
        _set("requests_for_production", "REQUEST FOR PRODUCTION", None, None),
        _set("requests_for_admission", "REQUEST FOR ADMISSION", "2033.030", "2033.050"),
        _response("special_interrogatories", "SPECIAL INTERROGATORY"),
        _response("requests_for_production", "REQUEST FOR PRODUCTION", index=True),
        _response("requests_for_admission", "REQUEST FOR ADMISSION"),
        _response("form_interrogatories", "FORM INTERROGATORY"),
        Recipe(
            "amended_responses",
            "",
            "amended",
            _RESPONSE_REGIONS,
            {"amended": ("subset", "answer")},
        ),
    )
}

#: The set types the 35-limit binds (CCP 2030.030, 2033.030).
LIMITED = frozenset(t for t, r in RECIPES.items() if r.kind == "set" and r.limited)
#: The set types the revise lane adds requests to.
ADDABLE = frozenset(t for t, r in RECIPES.items() if r.addable)
#: The propounded set types.
SET_TYPES = tuple(t for t, r in RECIPES.items() if r.kind == "set")


def recipe(type_: str) -> Recipe:
    got = RECIPES.get(type_)
    if got is None:
        raise KeyError(f"no recipe for {type_!r}: the catalog has {', '.join(RECIPES)}")
    return got


__all__ = ["ADDABLE", "LIMIT", "LIMITED", "RECIPES", "REGIONS", "SET_TYPES", "Recipe", "recipe"]
