"""A firm's demand and drafting settings load with no papers beside them.

The firm's formats and writing style live in its Document Library, so the
settings file alone is a whole delivery; a section that describes papers is
refused without them. Invented settings only.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Any

import demand_testkit
import drafting_testkit
import pytest
import yaml

from tasks.demand import firm as demand_firm
from tasks.drafting import firm as drafting_firm

WHOLE: dict[str, tuple[ModuleType, Any]] = {
    "demand": (demand_firm, demand_testkit.firm_data),
    "drafting": (drafting_firm, drafting_testkit.firm_data),
}


def _alone(kind: str) -> dict[str, Any]:
    module, whole = WHOLE[kind]
    return {k: v for k, v in whole().items() if k in module.SETTINGS}


@pytest.mark.parametrize("kind", WHOLE)
def test_settings_alone_load_and_answer(kind: str, tmp_path: Path) -> None:
    module, _ = WHOLE[kind]
    (tmp_path / module.CONFIG_NAME).write_text(yaml.safe_dump(_alone(kind)), encoding="utf-8")
    firm = module.load(tmp_path)
    assert firm.firm_domains and module.main([str(tmp_path)]) == 0
    assert list(tmp_path.iterdir()) == [tmp_path / module.CONFIG_NAME]


@pytest.mark.parametrize("kind", WHOLE)
def test_every_section_that_describes_papers_is_refused_without_them(kind: str) -> None:
    module, whole = WHOLE[kind]
    for section, body in whole().items():
        if section not in module.SETTINGS and section != "inputs":
            got = module.validate({**_alone(kind), section: body})
            assert got == [f"{section}: unknown section (closed key set)"], section


@pytest.mark.parametrize("kind", WHOLE)
def test_a_required_setting_is_still_required_and_checked(kind: str) -> None:
    module, _ = WHOLE[kind]
    for section, required in module.SETTINGS.items():
        data = _alone(kind)
        data.pop(section, None)
        assert bool(module.validate(data)) is required, section
    assert module.validate({**_alone(kind), "privilege": {"firm_domains": "firm.example"}})


def test_an_attorney_row_naming_a_format_is_refused_without_formats() -> None:
    data = _alone("demand")
    who = next(iter(data["attorneys"]))
    data["attorneys"] = {who: {**data["attorneys"][who], "format": "boxed"}}
    assert any("names no entry in formats" in p for p in demand_firm.validate(data))
