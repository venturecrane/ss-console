from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from tasks.medchron import config as config_mod
from jobs_testkit import FIRM_CONFIG


def test_valid_config_loads(firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    assert cfg.slug == "example-firm"
    assert cfg.per_task_cap_usd == 150.0
    assert cfg.compiled("providers", "aliases")[0][1] == "Example Clinic"


def test_unknown_key_is_refused(tmp_path: Path) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["budget"]["per_matter_cap"] = 400  # not a key; a typo must not silently vanish
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match="budget.per_matter_cap: unknown key"):
        config_mod.load(str(p))


def test_unknown_section_is_refused(tmp_path: Path) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["extras"] = {"x": 1}
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match="extras: unknown section"):
        config_mod.load(str(p))


def test_audit_is_never_batchable(tmp_path: Path) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["levers"]["batch_stages"] = ["vision", "audit"]
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match="audit"):
        config_mod.load(str(p))


@pytest.mark.parametrize(
    "model",
    ["claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2", "claude-mythos-5-2"],
)
def test_audit_tier_refuses_a_model_that_rejects_forced_tool_use(model: str) -> None:
    """The audit forces its verdict tool; on these models that is an HTTP 400 on
    every claim, so the gate would fail every chronology."""
    data = copy.deepcopy(FIRM_CONFIG)
    data["models"]["tiers"]["audit"] = model
    problems = config_mod.validate(data)
    assert any("models.tiers.audit" in p and "forced tool_choice" in p for p in problems)


def test_fable_5_0_still_takes_a_forced_tool_so_the_audit_tier_accepts_it() -> None:
    """The family match starts at 5.1: bare claude-fable-5 accepts a forced call."""
    data = copy.deepcopy(FIRM_CONFIG)
    data["models"]["tiers"]["audit"] = "claude-fable-5"
    assert not [p for p in config_mod.validate(data) if "forced tool_choice" in p]


def test_opus_5_5_is_accepted_on_the_tiers_that_do_not_force_a_tool() -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["models"]["tiers"]["composition"] = "claude-opus-5-5"
    data["models"]["tiers"]["judgment"] = "claude-opus-5-5"
    assert not [p for p in config_mod.validate(data) if "models.tiers" in p]


def test_missing_file_is_a_refusal_not_a_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(config_mod.ENV_PATH, raising=False)
    with pytest.raises(config_mod.ConfigError, match="no built-in firm"):
        config_mod.load(str(tmp_path / "absent.yaml"))


@pytest.mark.parametrize("policy", ["include", "summarize_only", "itemize_all"])
def test_every_pre_incident_policy_loads(tmp_path: Path, policy: str) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["chronology"]["pre_incident_history"] = policy
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    cfg = config_mod.load(str(p))
    assert cfg.itemize_all_pre_incident is (policy == "itemize_all")


def test_an_unknown_pre_incident_policy_is_refused(tmp_path: Path) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["chronology"]["pre_incident_history"] = "itemise_everything"
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match="chronology.pre_incident_history: expected one of"):
        config_mod.load(str(p))


def test_bad_regex_is_named(tmp_path: Path) -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    data["coverage"]["exclusions"].append({"match": "(", "reason": "x"})
    problems = config_mod.validate(data)
    assert any("coverage.exclusions[2].match: invalid regex" in p for p in problems)


# ---- the routine-11 cost controls (2026-09-09; per-matter line removed 09-10) -
COST_KEYS = ("monthly_budget_usd", "usd_per_scanned_page", "usd_per_audit_claim")


@pytest.mark.parametrize("key", COST_KEYS)
def test_each_cost_control_is_required_not_defaulted(tmp_path: Path, key: str) -> None:
    """A firm.yaml that predates these keys must REFUSE to run, not run
    unmetered. Defaulting them would let a stale config produce a package
    nobody was metering, which is the state routine 11 was in."""
    data = copy.deepcopy(FIRM_CONFIG)
    del data["budget"][key]
    p = tmp_path / f"missing-{key}.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match=f"budget.{key}: required"):
        config_mod.load(str(p))


@pytest.mark.parametrize("key", COST_KEYS)
def test_a_zero_cost_control_is_refused(tmp_path: Path, key: str) -> None:
    """Zero is not "no limit": a zero budget or threshold refuses every task,
    and a zero rate projects every page and every claim at no cost, so the
    projection can never trip anything."""
    data = copy.deepcopy(FIRM_CONFIG)
    data["budget"][key] = 0
    p = tmp_path / f"zero-{key}.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(config_mod.ConfigError, match=f"budget.{key}: must be > 0"):
        config_mod.load(str(p))


def test_the_cost_controls_are_read_back_as_typed_values(firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    assert cfg.monthly_budget_usd == 500.0
    assert cfg.usd_per_scanned_page == 0.03 and cfg.usd_per_audit_claim == 0.06
