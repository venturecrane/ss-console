"""The chronology's administrative-pages setting (``chronology.admin_pages``,
2026-12-02) is validated in the firm's config: `include` or `omit`, absent
meaning `include`. The prompts that carried the depth rule went with the
chronology's seat run (2026-12-12); the firm's workspace makes every
chronology.
"""

from __future__ import annotations

import copy

import pytest
import yaml


def _cfg(firm_config_path, tmp_path=None, routine=None):
    from tasks.medchron import config as config_mod

    if tmp_path is None:
        return config_mod.load(str(firm_config_path))
    data = copy.deepcopy(yaml.safe_load(firm_config_path.read_text(encoding="utf-8")))
    if routine is None:
        data["chronology"].pop("admin_pages", None)
    else:
        data["chronology"]["admin_pages"] = routine
    p = tmp_path / "firm.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return config_mod.load(str(p))


def test_the_setting_is_validated(firm_config_path, tmp_path):
    from tasks.medchron import config as config_mod

    assert _cfg(firm_config_path, tmp_path, "omit").admin_pages == "omit"
    assert _cfg(firm_config_path, tmp_path, "include").admin_pages == "include"
    assert _cfg(firm_config_path, tmp_path, None).admin_pages == "include"
    data = yaml.safe_load(firm_config_path.read_text(encoding="utf-8"))
    data["chronology"]["admin_pages"] = "short"
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(Exception) as err:
        config_mod.load(str(p))
    assert "admin_pages" in str(err.value)
