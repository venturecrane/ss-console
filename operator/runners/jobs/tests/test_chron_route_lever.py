"""The firm's workspace chronology route switch, ``levers.chron_route``: ``direct`` or ``sessions``, absent meaning
direct (workrunner_adapters/direct_model.py reads it through the seat's chron_facts). A wrong value is refused
when the firm's settings are checked, so a mistyped switch never silently means direct. Invented settings only.
"""

from __future__ import annotations

import copy

from jobs.medchron import config as config_mod
from jobs_testkit import FIRM_CONFIG


def test_the_route_switch_accepts_direct_or_sessions_and_may_be_absent() -> None:
    data = copy.deepcopy(FIRM_CONFIG)
    assert not [p for p in config_mod.validate(data) if "chron_route" in p], "absent: direct"
    for value in ("direct", "sessions"):
        data["levers"]["chron_route"] = value
        assert not [p for p in config_mod.validate(data) if "chron_route" in p], value
    data["levers"]["chron_route"] = "session"
    assert any("levers.chron_route" in p for p in config_mod.validate(data))
