"""Whether a firm's confirmed wording rules are on for this seat, and the page SMD
gets when the store that holds them cannot be trusted.

The seat's spec applier writes each rule with the kinds and the attorney it covers
to ``classes/work_product/wording.json`` (overlay ``shared/wording_rules.py``),
read through ``wording_rules_store``. The switch is the seat's
``logic_in_code.wording_rules`` (the connector's copy of ``logic_in_code.py``,
which this venv installs).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from smokeball_connector import logic_in_code

from . import seat_layout, wording_rules_store

ENV_DIR = "TASKS_SPEC_DIR"
#: The spec applier's install dir (``core/caretaker/firm_files_loop.py``).
DEFAULT_DIR = seat_layout.SPECS
#: The seat switch (``logic_in_code.WORDING_RULES``).
SWITCH = logic_in_code.WORDING_RULES
#: The proof alert that puts an untrustworthy store on SMD's desk: the code the
#: layout rules already page with (``proof/gate.py`` CODES), one vocabulary.
UNUSABLE_CODE = "rule_store_unusable"


def _spec_dir() -> Path:
    return Path(os.environ.get(ENV_DIR) or DEFAULT_DIR)


def switched_on() -> bool:
    return logic_in_code.load_switch(SWITCH).enforcing


def alert_unusable(d: Any, task_id: str) -> None:
    """Before the child runs, switched on: an untrustworthy store goes on SMD's desk."""
    if not switched_on():
        return
    store = wording_rules_store.read(_spec_dir())
    if store.status == wording_rules_store.UNUSABLE:
        from .proof import watch

        watch.alert(d, task_id, UNUSABLE_CODE, store.reason)


__all__ = [
    "DEFAULT_DIR",
    "ENV_DIR",
    "SWITCH",
    "UNUSABLE_CODE",
    "alert_unusable",
    "switched_on",
]
