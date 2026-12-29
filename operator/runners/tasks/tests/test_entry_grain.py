"""The writer's entry grain is a firm setting (`chronology.entry_detail`).

`full` is the form every chronology before 2026-11-21 was written in, one entry
per signing clinician per date; a firm without the key gets it, so nothing
changes for a firm that has not chosen. `standard` is one entry per facility
per date, the form the firm asked for. These tests go through the real config
loader. The chronology prompts the setting filled went with the chronology's
seat run (2026-12-12); the firm's workspace makes every chronology.
"""

from __future__ import annotations

import copy

import pytest
import yaml

from tasks.medchron import config as config_mod


def _cfg(firm_config_path, tmp_path, detail):
    data = yaml.safe_load(firm_config_path.read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    if detail is None:
        data["chronology"].pop("entry_detail", None)
    else:
        data["chronology"]["entry_detail"] = detail
    p = tmp_path / "firm.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return config_mod.load(str(p))


def test_an_absent_key_is_the_full_form(firm_config_path, tmp_path):
    assert _cfg(firm_config_path, tmp_path, None).entry_detail == "full"
    assert _cfg(firm_config_path, tmp_path, "standard").entry_detail == "standard"


def test_a_value_outside_the_two_is_refused(firm_config_path, tmp_path):
    data = yaml.safe_load(firm_config_path.read_text(encoding="utf-8"))
    data["chronology"]["entry_detail"] = "short"
    p = tmp_path / "firm.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(Exception) as err:
        config_mod.load(str(p))
    assert "entry_detail" in str(err.value)
