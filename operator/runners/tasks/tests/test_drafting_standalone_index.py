"""The firm's stand-alone Index of Exhibits (plan 2026-12-01, "The design", B,
second bullet; Examples 4 and 6; Named risks 3 and 4).

Written BEFORE the feature, as its answer key: the builder makes these pass.
Today (2026-12-01) the index is always written inside the production response
(``exhibit_index.write``, ``finish.py:408-413``). A firm that stated a later
rule asks for the index as its own document. One firm config value switches it
(``ALONE_PATH`` below), so a firm without it receives exactly what it does today.

Every name, file, number and sentence here is invented (Example / Exampletown).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from drafting_testkit import make_inputs

#: Where the firm's switch for the stand-alone index lives in drafting-firm.yaml,
#: and its "on" value. THE BUILDER MAY RENAME OR MOVE IT: change only this line
#: (and the firm file schema / work-kind-inputs-accepted.yaml registry that accept it).
ALONE_PATH: tuple[str, ...] = ("response_scope", "exhibits", "index_alone")

#: The attorney notes file's name ends so (``finish.Finish._names``).
#: The firm's exhibit table (``response_scope.exhibits``, ``exhibit_plan``): the
#: two kinds of file the standard test matter holds, each in its own exhibit.
TABLE = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "Medical Bills", "categories": ["billing"]},
    ]
}


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path):
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _scope(alone: bool | None) -> dict[str, Any]:
    """The firm's ``response_scope`` section: the exhibit table, and the switch
    set when ``alone`` is not None."""
    fd: dict[str, Any] = {"response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    if alone is not None:
        node = fd
        for k in ALONE_PATH[:-1]:
            node = node.setdefault(k, {})
        node[ALONE_PATH[-1]] = alone
    return fd["response_scope"]


# ---- the firm file accepts the value ---------------------------------------------------------------


def test_the_firm_file_accepts_the_switch_and_refuses_a_non_boolean(tmp_path):
    """The value validates where the builder puts it, and only as true or false.
    FALSIFIER today: the exhibit table is a closed shape, so the key is refused."""
    import yaml
    from tasks.drafting import firm

    def problems(root: Path, alone: Any) -> list[str]:
        make_inputs(root, response_scope=_scope(alone))
        return firm.validate(yaml.safe_load((root / "drafting-firm.yaml").read_text(encoding="utf-8")))

    assert problems(tmp_path / "ok", True) == []
    bad = problems(tmp_path / "bad", "yes")
    assert any(ALONE_PATH[-1] in p for p in bad), bad
