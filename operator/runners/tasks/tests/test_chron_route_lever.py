"""The firm's workspace chronology route switch, ``levers.chron_route``: ``direct`` or ``sessions``, absent meaning
direct (document_deliverables/support/direct_model.py reads it through the seat's chron_facts). A wrong value is refused
when the firm's settings are checked, so a mistyped switch never silently means direct. Invented settings only.
"""

from __future__ import annotations

import copy

from tasks.medchron import config as config_mod
from jobs_testkit import FIRM_CONFIG


def test_the_route_switch_accepts_direct_or_sessions_and_may_be_absent() -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    assert not [p for p in config_mod.validate(data) if "chron_route" in p], "absent: direct"
    for value in ("direct", "sessions"):
        data["levers"]["chron_route"] = value
        assert not [p for p in config_mod.validate(data) if "chron_route" in p], value
    data["levers"]["chron_route"] = "session"
    assert any("levers.chron_route" in p for p in config_mod.validate(data))


def test_the_batch_setting_accepts_each_workspace_chronology_step_nobody_waits_on() -> None:
    """``labels``, ``revise``, ``measure``, ``sort`` and ``cite`` (packs/law_ca/chronology/direct.py): accepted when
    the firm names them; a misspelt one is refused, so a typo never silently leaves a step one call at a time."""
    data = copy.deepcopy(FIRM_CONFIG)
    data["levers"]["batch_stages"] = ["vision", "facts", "write", "labels", "revise", "measure", "sort", "cite"]
    assert not [p for p in config_mod.validate(data) if "batch_stages" in p]
    data["levers"]["batch_stages"] = ["citation"]
    assert any("`citation` is not a batchable stage" in p for p in config_mod.validate(data))
