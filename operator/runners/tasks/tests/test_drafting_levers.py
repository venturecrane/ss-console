"""The firm's workspace drafting switches, ``levers`` in drafting-firm.yaml (tasks/drafting/levers.py):
``check_scope: full | cited`` and ``fill_marks: on | off``, each absent meaning its default (full, on). A wrong value is
refused when the firm's settings are checked, so a mistyped switch never silently means the default. Invented
settings only."""

from __future__ import annotations

import copy

from drafting_testkit import firm_data

from tasks.drafting import firm as firm_mod
from tasks.drafting import levers


def _problems(data: dict) -> list[str]:
    return [p for p in firm_mod.validate(data) if p.startswith("levers")]


def test_each_value_of_each_switch_is_accepted_and_read() -> None:
    base = {**firm_data(), "inputs": {}}
    assert levers.of(base) == {"check_scope": "full", "fill_marks": "on"}  # absent: the defaults
    for scope in levers.CHECK_SCOPES:
        for marks in levers.FILL_MARKS:
            data = copy.deepcopy(base)
            data["levers"] = {"check_scope": scope, "fill_marks": marks}
            assert _problems(data) == [], (scope, marks)
            assert levers.of(data) == {"check_scope": scope, "fill_marks": marks}


def test_yaml_on_and_off_read_as_true_and_false_mean_the_same_switch() -> None:
    data = {**firm_data(), "inputs": {}, "levers": {"fill_marks": False}}
    assert _problems(data) == [] and levers.of(data)["fill_marks"] == "off"
    data["levers"] = {"fill_marks": True}
    assert levers.of(data) == {"check_scope": "full", "fill_marks": "on"}


def test_a_mistyped_switch_is_refused() -> None:
    data = {**firm_data(), "inputs": {}, "levers": {"check_scope": "everything"}}
    assert any("levers.check_scope" in p for p in _problems(data))
    data["levers"] = {"fill_marks": "maybe"}
    assert any("levers.fill_marks" in p for p in _problems(data))
    data["levers"] = {"fill": "on"}
    assert any("unknown key" in p for p in _problems(data))
