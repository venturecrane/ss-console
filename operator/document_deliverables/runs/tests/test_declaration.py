"""kind.toml's closed key set and the checks that refuse a kind. Builder C hardens the defect rows."""

from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import declaration
from document_deliverables.runs.core.declaration import DeclarationError
from document_deliverables.runs.core.registry import Registry

KINDS = Path(__file__).resolve().parents[1] / "reference" / "kinds"


def _raw(kind: str) -> dict[str, Any]:
    with (KINDS / kind / "kind.toml").open("rb") as fh:
        return tomllib.load(fh)


def test_every_reference_kind_loads() -> None:
    reg = Registry([KINDS])
    assert reg.refused == []
    assert reg.names() == ("advised", "batches", "lookup", "paper", "posting", "quick_answer", "scripted")


def test_a_stop_marked_second_is_one_the_second_agent_attends() -> None:
    raw = copy.deepcopy(_raw("scripted"))
    assert declaration.parse(copy.deepcopy(raw)).second_stops == ()
    raw["stops"]["scripted_block"]["second"] = True
    raw["help"]["second_rounds"] = 3
    decl = declaration.parse(raw)
    assert decl.second_stops == ("scripted_block",) and decl.second_rounds == 3


@pytest.mark.parametrize(
    ("where", "code"),
    [("value", "invalid_value"), ("question", "unknown_key"), ("effect", "unknown_key")],
)
def test_second_is_true_or_false_and_only_on_a_stop(where: str, code: str) -> None:
    raw = copy.deepcopy(_raw("scripted"))
    target = {
        "value": raw["stops"]["scripted_block"],
        "question": raw["questions"]["detail_needed"],
        "effect": next(iter(raw["effects"].values())),
    }[where]
    target["second"] = 1 if where == "value" else True
    with pytest.raises(DeclarationError) as err:
        declaration.parse(raw)
    assert err.value.code == code


@pytest.mark.parametrize(
    "where",
    ["top", "cost", "help", "step", "question", "input"],
)
def test_an_unknown_key_refuses_the_kind(where: str) -> None:
    raw = copy.deepcopy(_raw("scripted"))
    declaration.parse(copy.deepcopy(raw))  # Falsifier: the same declaration loads without the extra key.
    target = {
        "top": raw,
        "cost": raw["cost"],
        "help": raw["help"],
        "step": raw["step"][1],
        "question": raw["questions"]["detail_needed"],
        "input": raw["inputs"]["label"],
    }[where]
    target["priority"] = 1
    with pytest.raises(DeclarationError) as err:
        declaration.parse(raw)
    assert err.value.code == "unknown_key"


@pytest.mark.parametrize(
    ("code", "edit"),
    [
        ("undeclared_effect_verb", lambda raw: raw["step"][2]["effects"].append("launch")),
        ("undeclared_question_code", lambda raw: raw["step"][1]["asks"].append("favourite_colour")),
        ("step_cycle", lambda raw: raw["step"][0].__setitem__("after", ["send"])),
        ("agent_step_without_check", lambda raw: raw["step"][1].__setitem__("check", False)),
        ("runner_stop_code", lambda raw: raw.setdefault("stops", {}).__setitem__("kind_defect", {"text": "x"})),
        ("undeclared_reason_code", lambda raw: raw.setdefault("reasons", {}).__setitem__("bored", {"text": "x"})),
    ],
)
def test_a_defect_refuses_the_kind(code: str, edit: Any) -> None:
    raw = copy.deepcopy(_raw("scripted"))
    edit(raw)
    with pytest.raises(DeclarationError) as err:
        declaration.parse(raw)
    assert err.value.code == code


def test_a_refused_kind_is_listed_not_loaded(tmp_path: Path) -> None:
    good = tmp_path / "quick_answer"
    good.mkdir()
    text = (KINDS / "quick_answer" / "kind.toml").read_text()
    (good / "kind.toml").write_text(text + "\npriority = 3\n")
    (good / "plugin.py").write_text((KINDS / "quick_answer" / "plugin.py").read_text())
    reg = Registry([tmp_path])
    assert reg.get("quick_answer") is None
    assert [r.code for r in reg.refused] == ["unknown_key"]


def test_inputs_are_checked_at_submit() -> None:
    decl = declaration.parse(_raw("quick_answer"))
    decl.validate_inputs({"question": "q"})
    for bad in ({}, {"question": 3}, {"question": "q", "colour": "red"}):
        with pytest.raises(ValueError):
            decl.validate_inputs(bad)


def test_retry_backoff_defaults_to_thirty_seconds() -> None:
    raw = _raw("quick_answer")
    del raw["retry_backoff_s"]
    assert declaration.parse(raw).retry_backoff_s == 30


def test_a_kind_may_declare_its_own_wall_and_no_stop_declares_a_hand_over() -> None:
    """The design for handed requests: a wall per kind ([limits] wall_s). A stop marked ``handover`` is refused: every
    held ending hand by one rule (document_deliverables/support/handed_stops.py), never one declared stop at a time."""
    raw = copy.deepcopy(_raw("scripted"))
    assert declaration.parse(copy.deepcopy(raw)).wall_s == 0
    raw["limits"] = {"wall_s": 3600}
    assert declaration.parse(copy.deepcopy(raw)).wall_s == 3600
    raw["stops"]["scripted_block"]["handover"] = True
    with pytest.raises(declaration.DeclarationError):
        declaration.parse(raw)


@pytest.mark.parametrize("limits", [{"wall_s": -1}, {"wall_s": "3600"}, {"wall_s": True}, {"cap": 1}])
def test_a_wall_that_is_not_a_whole_number_or_an_unknown_limit_refuses_the_kind(limits) -> None:
    raw = copy.deepcopy(_raw("scripted"))
    raw["limits"] = limits
    with pytest.raises(declaration.DeclarationError):
        declaration.parse(raw)


def test_a_handed_flag_that_is_not_true_or_false_refuses_the_kind() -> None:
    raw = copy.deepcopy(_raw("scripted"))
    raw["stops"]["scripted_block"]["handover"] = "yes"
    with pytest.raises(declaration.DeclarationError):
        declaration.parse(raw)
