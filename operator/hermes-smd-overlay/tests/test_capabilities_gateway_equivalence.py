"""Equivalence gate for ADR 0100 Wave 1: what each REAL seat's gateway loads.

Every seat under ``operator/customers/`` is registered against its own authored
customer.yaml and compared with what it loaded before tools were gated on
authorship. Before, every seat loaded everything; so "today" is computed, not
hard-coded, as the full set each plugin defines. The seats that author
everything must see no change at all; the seats that author nothing must see
none of the gated surface.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import webhook_gate as gate
from bootstrap.permission_words import permission_section
from shared import capabilities
from tests.conftest import FakePluginContext, load_plugin, offered

CUSTOMERS = Path(__file__).resolve().parents[2] / "customers"
# Not a seat: an ``_`` scaffold, or a decommissioned seat's
# ``<slug>.decommissioned.<date>`` tombstone (operator/bin/lib/seat_dirs.py).
SEATS = sorted(
    p.parent.name
    for p in CUSTOMERS.glob("*/customer.yaml")
    if not p.parent.name.startswith("_") and ".decommissioned." not in p.parent.name
)
CASEWORK = {"reply_verdicts"}
NO_WORK_KIND_SEATS = {"captain-mark", "smd-office", "brokery", "ashton-price-marketing"}


def _medchron_today() -> set[str]:
    """Every tool the plugin defines: what register() offered every seat before."""
    m = load_plugin("hermes-smd-tasks")
    return set(
        {
            **m.TOOLS,
            **m.demand.TOOLS,
            **m.drafting.TOOLS,
            **m.library_setup.TOOLS,
            **m.litigation.TOOLS,
            **m.staff_reassign.TOOLS,
            **m.negotiation.TOOLS,
            **m.records.TOOLS,
        }
    )


def _authored(plugin, work_kinds, doc: dict) -> set[str]:
    """Every tool of the kinds of work the seat authors, the two about drafting cost only with a limit."""
    tools = {name for kind in work_kinds for name in plugin.WORK_KIND_TOOLS[kind]}
    return tools if "drafting_cost_limit" in doc else tools - set(plugin.drafting_usage.TOOLS)


def _registered(plugin_name: str) -> set[str]:
    ctx = FakePluginContext()
    load_plugin(plugin_name).register(ctx)
    return set(ctx.tools)


def _destructive_line(doc: dict, *, as_today: bool) -> bool:
    """Whether any persona's SOUL renders the destructive act line. ``as_today``
    renders as before the gate: as if the seat authored Smokeball."""
    customer = dict(doc)
    if as_today:
        customer["connectors"] = {"smokeball": {"backend": "mcp:smokeball"}}
    return any(
        "mcp_smokeball_delete_events" in permission_section(p, customer)
        for p in doc.get("personas") or []
        if isinstance(p, dict)
    )


@pytest.fixture
def seat(monkeypatch):
    def use(name: str) -> dict:
        path = CUSTOMERS / name / "customer.yaml"
        monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
        doc = capabilities.read(path)
        assert doc is not None, name
        return doc

    return use


def test_the_real_seats_are_present():
    assert {"ashton-price", "pilot-smokeball"} | NO_WORK_KIND_SEATS <= set(SEATS), SEATS


@pytest.mark.parametrize("name", SEATS)
def test_each_seat_loads_exactly_its_authored_surface(seat, name):
    doc = seat(name)
    work_kinds = capabilities.authored_work_kinds(doc)
    smokeball = capabilities.authors_connector(doc, "smokeball")
    work_kinds_plugin = load_plugin("hermes-smd-tasks")
    assert _registered("hermes-smd-tasks") == offered(_authored(work_kinds_plugin, work_kinds, doc))
    escalation = _registered("hermes-smd-escalation")
    assert (CASEWORK <= escalation) is smokeball
    assert not (CASEWORK & escalation) or smokeball
    # The drafting kind's exit stays registered on every seat: it authorizes
    # writes to non-Smokeball seams too (local_file, session_output).
    assert _registered("hermes-smd-drafting") == {"smd_deliver_draft"}
    assert gate._route_served("smokeball") is smokeball
    assert _destructive_line(doc, as_today=False) is (
        _destructive_line(doc, as_today=True) and smokeball
    )


def test_ashton_price_loads_exactly_what_it_loads_today(seat):
    doc = seat("ashton-price")
    # Every kind of work, the records kind included (ADR 0102 amendment 4, switched on
    # 2026-11-03 after the release that carried it), and the two about what
    # drafting has cost (the firm's limit, 2026-12-30).
    assert capabilities.authored_work_kinds(doc) == list(capabilities.WORK_KINDS)
    assert _registered("hermes-smd-tasks") == offered(
        _medchron_today() | set(load_plugin("hermes-smd-tasks").drafting_usage.TOOLS)
    )
    assert _registered("hermes-smd-escalation") == set(load_plugin("hermes-smd-escalation").TOOLS)
    assert gate._route_served("smokeball") is True
    assert _destructive_line(doc, as_today=False) == _destructive_line(doc, as_today=True)


def test_the_demo_seat_loads_no_work_kind_and_keeps_its_smokeball_surface(seat):
    """pilot-smokeball is SMD's demo seat (ADR 0107): it queues no task, so no kind
    tool registers, while its Smokeball reads and casework stay; it authors no
    destructive class, so there is no destructive line."""
    doc = seat("pilot-smokeball")
    assert capabilities.authored_work_kinds(doc) == []
    assert _registered("hermes-smd-tasks") == set()
    assert _registered("hermes-smd-escalation") == set(load_plugin("hermes-smd-escalation").TOOLS)
    assert gate._route_served("smokeball") is True
    assert _destructive_line(doc, as_today=False) is False


def test_a_seat_with_work_kinds_and_no_smokeball_loads_only_its_work_kinds(
    seat, monkeypatch, tmp_path
):
    """A seat that authors kinds of work but not the Smokeball connector: exactly its
    authored lanes' tools, no casework, no Smokeball route, no destructive line.
    smd-staging was that seat until its decommission (2026-11-11); no live seat
    has the shape now, so it is derived from ap-staging with every Smokeball
    connector removed, which keeps the kinds of work and drops only the connector."""
    import yaml

    base = seat("ap-staging")
    smokeball = capabilities.CONNECTOR_BACKENDS["smokeball"]
    connectors = {
        k: v
        for k, v in (base.get("connectors") or {}).items()
        if not (isinstance(v, dict) and v.get("backend") in smokeball)
    }
    path = tmp_path / "customer.yaml"
    path.write_text(
        yaml.safe_dump({**base, "connectors": connectors}, sort_keys=False), encoding="utf-8"
    )
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    doc = capabilities.read(path)
    assert doc is not None
    work_kinds_plugin = load_plugin("hermes-smd-tasks")
    work_kinds = capabilities.authored_work_kinds(doc)
    assert work_kinds, "the derived seat authors at least one lane"
    assert capabilities.authors_connector(doc, "smokeball") is False
    assert _registered("hermes-smd-tasks") == offered(_authored(work_kinds_plugin, work_kinds, doc))
    assert not (CASEWORK & _registered("hermes-smd-escalation"))
    assert gate._route_served("smokeball") is False
    assert _destructive_line(doc, as_today=False) is False


@pytest.mark.parametrize("name", sorted(NO_WORK_KIND_SEATS))
def test_seats_that_author_nothing_load_none_of_the_gated_surface(seat, name):
    doc = seat(name)
    assert capabilities.authored_work_kinds(doc) == []
    assert _registered("hermes-smd-tasks") == set()
    assert not (CASEWORK & _registered("hermes-smd-escalation"))
    assert gate._route_served("smokeball") is False
    assert _destructive_line(doc, as_today=False) is False
