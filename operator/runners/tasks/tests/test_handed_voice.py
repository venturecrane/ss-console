"""The voice a task is handed with its library (document_deliverables/support/handed.py), chosen by the seat's own selection
(voice_inputs.VoiceOps over operator_connector_sdk.library.voice) for the attorney the task is laid out for. Here,
where the SDK and the task runner are installed; the routes themselves are in document_deliverables/support/tests/
test_handed_routes.py. Every firm, attorney, file, rule and preference is test_attorney_voice.py's, invented."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tasks import wording_rules_store
from operator_connector_sdk.library import voice
from test_attorney_voice import ANN, RESPONSE, _workspace_examples, seat  # noqa: F401 - seat is a pytest fixture, used by name
from document_deliverables.library.by_hand import voice_inputs
from document_deliverables.support import handed

ANN_WHOSE = {"key": "ann field", "name": ANN, "source": "matter"}


class _Voice(voice_inputs.VoiceOps):
    """The seat's voice op over the fixture's stores, the library's examples less ``drop``'s files."""

    def __init__(self, seat: SimpleNamespace, drop: str = "") -> None:
        self.fixture, self.drop = seat, drop

    def voice_stores(self, kind: str) -> dict[str, Any] | None:
        spec = self.fixture.spec
        held = [e for e in _workspace_examples(self.fixture) if not (self.drop and e["attorney"] == self.drop)]
        return {
            "examples": held if kind == RESPONSE else [],
            "roster": (self.fixture.roster / "attorneys.json").read_bytes(),
            "wording": (spec / wording_rules_store.WORDING_REL).read_bytes(),
            "read": lambda rel: (spec / rel).read_bytes() if (spec / rel).is_file() else None,
        }


def _lay(tmp: Path, seat: SimpleNamespace, whose: dict[str, Any] | None, drop: str = "") -> tuple[dict, Path, list]:
    """``handed.lay`` with the real voice op and a library that answers every attorney's or the signer's files."""
    asked: list[dict[str, Any]] = []
    ops = _Voice(seat, drop)

    def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
        asked.append({"op": op, **args})
        return ops.op_voice(**args) if op == "voice" else {"ok": True, "base": 0, "examples": 0, "kinds": [RESPONSE]}

    examples = tmp / "examples"
    examples.mkdir()
    got = handed.lay(call, RESPONSE, tmp / "base", examples, handed.chosen(whose))
    return got, examples, asked


def _record(examples: Path) -> dict[str, Any]:
    return json.loads((examples / voice_inputs.RECORD).read_text())


def test_an_attorney_with_her_own_finals_is_handed_hers_beside_the_firms(tmp_path: Path, seat) -> None:
    got, examples, _asked = _lay(tmp_path, seat, ANN_WHOSE)
    assert got["ok"] and got["voice"]["codes"] == [voice.OWN]
    assert sorted(p.name for p in (examples / voice_inputs.FOLDER).iterdir()) == [
        "special interrogatories - ann field - 1.docx",
        "special interrogatories - firm - 1.docx",
    ]
    told = (examples / voice_inputs.TEXT).read_text()
    assert "examples/voice/special interrogatories - ann field - 1.docx" in told
    assert "examples/voice/special interrogatories - firm - 1.docx" in told


def test_an_attorney_with_none_of_her_own_still_gets_her_rules_and_preferences(tmp_path: Path, seat) -> None:
    """FALSIFIER: drop an attorney's preferences when she has no finished document and her draft loses them."""
    got, examples, _asked = _lay(tmp_path, seat, ANN_WHOSE, drop="ann field")
    assert got["ok"] and got["voice"]["codes"] == [voice.BASELINE_ONLY]
    (v,) = _record(examples).values()
    assert v["own"]["finals"] == [] and v["own"]["rules"] == ["a1a1a1a1"] and len(v["own"]["preferences"]) == 1
    assert "> Never use Latin phrases." in (examples / voice_inputs.TEXT).read_text()


def test_no_signer_gets_every_attorneys_files_and_the_firms_voice_only(tmp_path: Path, seat) -> None:
    got, examples, asked = _lay(tmp_path, seat, None)
    library, voice_read = (a for a in asked if a["op"] in ("library", "voice"))
    assert "whose" not in library and voice_read["whose"] == {}  # every attorney's files; the firm's voice
    assert got["ok"] and got["voice"]["codes"] == [voice.NO_ATTORNEY]
    (v,) = _record(examples).values()
    assert v["attorney"] is None and v["own"]["finals"] == [] and v["firm"]["finals"] == ["firm-srog"]
    assert sorted(p.name for p in (examples / voice_inputs.FOLDER).iterdir()) == [
        "special interrogatories - firm - 1.docx"
    ]


def test_an_attorney_whose_preferences_cannot_be_trusted_gets_the_rest_and_the_record_says_so(
    tmp_path: Path, seat
) -> None:
    """FALSIFIER: refuse the whole voice, and an attorney whose preferences file is damaged never has a row laid out
    (review, 2026-12-21). Her finals and rules are laid out, her preferences left out, the code kept."""
    (seat.spec / "preferences" / "ann.json").write_bytes(b'{"body": "changed after it was accepted, invented"}')
    got, examples, _asked = _lay(tmp_path, seat, ANN_WHOSE)
    assert got["ok"] and got["voice"]["codes"] == [voice.OWN]
    (v,) = _record(examples).values()
    assert v["not_read"] == "preferences_unusable" and v["own"]["preferences"] == [] and v["own"]["finals"]
    assert set((handed.record(examples) or {}).values()) == {"preferences_unusable"}
    assert "Never use Latin phrases." not in (examples / voice_inputs.TEXT).read_text()
