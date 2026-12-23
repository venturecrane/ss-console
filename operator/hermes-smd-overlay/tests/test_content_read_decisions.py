"""Every read tool is decided: a matter-content read or not (``shared.matter_binding._CONTENT_READ_TOOLS``).

No generated source marks a tool as reading a matter's substance: the connector manifests carry action classes
only (``read``, ``internal_write``, ...), and a READ covers a matter listing as much as a document's text. So the
content set is declared in one place, and this test makes adding a READ tool a decision: a new one is in neither
the content set nor ``fixtures/content_read_decisions.json`` and the test fails until someone puts it in one. It
matters twice: a content read binds the turn to its matter, and counts toward the whole-email read bound
(``shared.whole_email.READS_BEFORE_HANDOVER``).
"""

from __future__ import annotations

import json
from pathlib import Path

from shared import matter_binding
from shared.action_classes import TOOL_ACTION_CLASS_MAP, ActionClass

DECISIONS = Path(__file__).parent / "fixtures" / "content_read_decisions.json"


def _decided() -> set[str]:
    return set(json.loads(DECISIONS.read_text(encoding="utf-8"))["not_content_reads"])


def _undecided(registry) -> list[str]:
    reads = {name for name, klass in registry.items() if klass is ActionClass.READ}
    return sorted(reads - matter_binding._CONTENT_READ_TOOLS - _decided())


def test_every_read_tool_is_decided() -> None:
    undecided = _undecided(TOOL_ACTION_CLASS_MAP)
    assert undecided == [], (
        f"decide each: a matter-content read (matter_binding) or not (the fixture): {undecided}"
    )


def test_no_decision_is_stale_or_both() -> None:
    decided = _decided()
    assert not decided & matter_binding._CONTENT_READ_TOOLS
    gone = sorted(n for n in decided if TOOL_ACTION_CLASS_MAP.get(n) is not ActionClass.READ)
    assert gone == [], f"no longer a READ tool; drop from the fixture: {gone}"
    assert all(
        TOOL_ACTION_CLASS_MAP.get(n) is ActionClass.READ for n in matter_binding._CONTENT_READ_TOOLS
    )


def test_a_new_read_tool_fails_until_decided() -> None:
    """FALSIFIER: a made-up read tool added to the registry is reported, by name."""
    added = "mcp_othercase_read_matter_page"
    assert _undecided({**TOOL_ACTION_CLASS_MAP, added: ActionClass.READ}) == [added]
