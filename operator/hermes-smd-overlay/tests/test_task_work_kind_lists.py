"""Every kind of work list the gateway holds equals operator/contracts/work-kinds.yaml.

The declaration is generated into ``shared/work_kinds.py``. Each list below was a
hand copy; this compares it with the generated constant (by the column that
says how it differs), so a kind of work added to the yaml and missed here, or a hand
list edited alone, fails. Where the module now reads the generated constant the
check still holds the name it exports to its callers.
"""

from __future__ import annotations

import re

from core.caretaker import firm_inputs as applier
from core.caretaker import fleet_facts, heartbeat

from shared import capabilities, request_cards, turn_sources
from shared import work_kinds as jl
from tests.conftest import load_plugin


def test_capabilities_names_every_work_kind_with_its_skill_in_declared_order() -> None:
    # The order is the tool-registration order hermes-smd-tasks walks.
    assert list(capabilities.WORK_KINDS.items()) == list(jl.KIND_SKILL.items())


def test_every_work_kind_writes_a_delivery_proof_row() -> None:
    assert heartbeat.DELIVERY_PROOF_WORK_KINDS == frozenset(jl.WORK_KINDS)


def test_request_card_work_kinds() -> None:
    assert set(request_cards.WORK_KINDS) == set(jl.REQUEST_CARD_KINDS)
    assert len(request_cards.WORK_KINDS) == len(jl.REQUEST_CARD_KINDS)


def test_firm_input_work_kinds_the_heartbeat_reports() -> None:
    assert set(fleet_facts.FIRM_INPUT_KINDS) == set(jl.FIRM_INPUT_KINDS) | set(jl.FIRM_INPUT_EXTRAS)
    assert len(fleet_facts.FIRM_INPUT_KINDS) == len(jl.FIRM_INPUT_KINDS) + len(jl.FIRM_INPUT_EXTRAS)


def test_wake_words_and_scheduled_kinds() -> None:
    assert turn_sources.TASK_KIND == jl.WAKE_WORD_TASK_KIND
    assert turn_sources.SCHEDULED_KINDS == frozenset(jl.SCHEDULED_TASK_KINDS)
    words = re.search(r"\(([a-z|]+)\) \(\?:job\|task\)", turn_sources.WAKE_TASK.pattern)
    assert words is not None and set(words.group(1).split("|")) == set(jl.WAKE_WORD_TASK_KIND)


def test_the_firm_inputs_applier_work_kinds() -> None:
    by_name = {work_kind.name: work_kind for work_kind in applier.WORK_KINDS}
    assert set(by_name) == set(jl.FIRM_INPUT_KINDS) | set(jl.FIRM_INPUT_EXTRAS)
    for name in jl.FIRM_INPUT_KINDS:
        work_kind = by_name[name]
        assert work_kind.marker == f"{name}-firm.yaml"
        assert work_kind.single_file is (name in jl.FIRM_INPUT_FILE_KINDS)
        assert work_kind.broker_copy == (
            f"{name}-broker-firm.yaml" if name in jl.BROKER_FIRM_COPY_KINDS else None
        )


def test_the_work_kinds_plugin_offers_tools_for_every_work_kind() -> None:
    plugin = load_plugin("hermes-smd-tasks")
    assert list(plugin.WORK_KIND_TOOLS) == list(jl.WORK_KINDS)
