"""Who finishes a job that ends on a stop is declared where the stop is defined (12-14): every ``[stops.<code>]``
of every kind.toml carries ``owner = "workspace" | "smd"``, and the one rule both sides call
(``workspace_broker/stop_owners.py``) holds exactly those declarations."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from workrunner.core import declaration
from workrunner.core.registry import Registry
from workspace_broker import stop_owners

OPERATOR = Path(__file__).resolve().parents[2]
PACKS = OPERATOR / "packs"
EVERY_KIND = sorted(p for p in OPERATOR.rglob("kind.toml") if "node_modules" not in p.parts)


def test_there_are_kinds_to_read() -> None:
    assert len(EVERY_KIND) >= 12 and any("law_ca" in str(p) for p in EVERY_KIND)


@pytest.mark.parametrize("path", EVERY_KIND, ids=lambda p: str(p.relative_to(OPERATOR)))
def test_every_stop_of_every_kind_declares_its_owner(path: Path) -> None:
    """FALSIFIER: add a stop with no owner, or a misspelt one, and this fails for that kind."""
    stops = tomllib.loads(path.read_text()).get("stops") or {}
    bad = sorted(c for c, e in stops.items() if e.get("owner") not in declaration.STOP_OWNERS)
    assert bad == [], f"{path}: [stops.<code>] owner must be one of {declaration.STOP_OWNERS}: {bad}"


def _declared() -> dict[str, set[str]]:
    """code -> the owners the packs' kinds declare for it (the general kind aside: it never hands over)."""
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


def test_the_shared_rule_holds_exactly_the_kinds_declarations() -> None:
    """FALSIFIER: change an owner in a kind.toml without the shared table (or the reverse) and this fails, printing
    the tables to paste into workspace_broker/stop_owners.py."""
    declared = _declared()
    workspace = {c for c, o in declared.items() if o == {"workspace"}}
    smd = {c for c, o in declared.items() if o == {"smd"}}
    assert (stop_owners.WORKSPACE_STOPS, stop_owners.SMD_STOPS) == (workspace, smd), (
        f"WORKSPACE_STOPS = {sorted(workspace)}\nSMD_STOPS = {sorted(smd)}"
    )


def test_a_misspelt_owner_is_refused_at_load() -> None:
    raw = tomllib.loads((OPERATOR / "workrunner" / "reference" / "kinds" / "scripted" / "kind.toml").read_text())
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
        # the kind's own accuracy checks, which the hand-over does not re-check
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
