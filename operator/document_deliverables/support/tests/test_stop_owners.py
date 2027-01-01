"""Who finishes a task that ends on a stop is declared where the stop is defined (12-14): every ``[stops.<code>]``
of every kind.toml carries ``owner = "workspace" | "smd"``, and the one rule both sides call
(``workspace_broker/stop_owners.py``) holds every one of those declarations. It also holds the stops of kinds since
removed: a task that ended on one is still a row on the seat, and its owner must not change because its kind went."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from document_deliverables.runs.core import declaration
from document_deliverables.runs.core.registry import Registry
from workspace_broker import stop_owners

OPERATOR = Path(__file__).resolve().parents[3]
PACKS = OPERATOR / "packs"
EVERY_KIND = sorted(p for p in OPERATOR.rglob("kind.toml") if "node_modules" not in p.parts)


def test_there_are_kinds_to_read() -> None:
    assert len(EVERY_KIND) >= 4 and any("law_ca" in str(p) for p in EVERY_KIND)


@pytest.mark.parametrize("path", EVERY_KIND, ids=lambda p: str(p.relative_to(OPERATOR)))
def test_every_stop_of_every_kind_declares_its_owner(path: Path) -> None:
    """FALSIFIER: add a stop with no owner, or a misspelt one, and this fails for that kind."""
    stops = tomllib.loads(path.read_text()).get("stops") or {}
    bad = sorted(c for c, e in stops.items() if e.get("owner") not in declaration.STOP_OWNERS)
    assert bad == [], f"{path}: [stops.<code>] owner must be one of {declaration.STOP_OWNERS}: {bad}"


def _declared() -> dict[str, set[str]]:
    """code -> the owners the packs' kinds declare for it (the general kind aside: it is never handed)."""
    reg = Registry([p for p in sorted(PACKS.glob("*/kinds")) if p.parent.name != "general"])
    assert not reg.refused
    found: dict[str, set[str]] = {}
    for name in reg.names():
        kind = reg.get(name)
        assert kind is not None
        for code, owner in kind.decl.stop_owners.items():
            found.setdefault(code, set()).add(owner)
    return found


def test_a_stop_has_one_owner_in_every_kind_that_declares_it() -> None:
    split = {c: o for c, o in _declared().items() if len(o) > 1}
    assert split == {}, f"one code, two owners across kinds: {split}"


def test_the_shared_rule_holds_every_kinds_declarations() -> None:
    """FALSIFIER: change an owner in a kind.toml without the shared table, or add a stop and leave it out, and this
    fails, printing what workspace_broker/stop_owners.py lacks."""
    declared = _declared()
    workspace = {c for c, o in declared.items() if o == {"workspace"}}
    smd = {c for c, o in declared.items() if o == {"smd"}}
    lacks = (sorted(workspace - stop_owners.WORKSPACE_STOPS), sorted(smd - stop_owners.SMD_STOPS))
    assert lacks == ([], []), f"to add to (WORKSPACE_STOPS, SMD_STOPS): {lacks}"
    assert workspace and smd and not stop_owners.WORKSPACE_STOPS & stop_owners.SMD_STOPS


def test_a_misspelt_owner_is_refused_at_load() -> None:
    raw = tomllib.loads(
        (OPERATOR / "document_deliverables" / "runs" / "reference" / "kinds" / "scripted" / "kind.toml").read_text()
    )
    raw["stops"]["scripted_block"]["owner"] = "workpsace"
    with pytest.raises(declaration.DeclarationError):
        declaration.parse(raw)


@pytest.mark.parametrize(
    ("code", "hands"),
    [
        ("revise_not_pinned", True),
        ("revise_no_such_number", True),
        ("placeholder_in_paper", True),
        ("records_unreadable", True),
        ("revise_form_by_hand", False),
        # the kind's own accuracy checks, which the workspace does not re-check
        ("bar_not_met", False),
        ("entry_held", False),
        ("citation_impossible", False),
        ("citation_missing", False),
        ("exhibits_missing", False),
        ("layout_refused", False),
        ("value_not_on_page", False),
        ("date_not_cited", False),
        ("revise_which_document", False),  # a question for the firm
        ("not_an_attorney", False),
        ("walled_text", False),
        ("held_for_smd", False),
        ("held_for_smd_discarded", False),
        ("a_code_no_kind_declares", False),
        ("", False),
        ("Revise_Not_Pinned", False),
    ],
)
def test_the_one_rule(code: str, hands: bool) -> None:
    assert stop_owners.hands_over(code) is hands
