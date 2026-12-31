"""No instruction has the Operator send a person a holding line (2026-12-30).

"Let me look into that" was sent in 7 of 35 requests because the skills and the tools ordered it: it was how a
request reached whoever would finish it. The turn's silence does that now (``shared.silence.HAND_OVER``). The one
place that may still hold the sentence is the detector, for a reply that says it unasked.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from shared import reply_could_not, silence
from tests.test_relay_steps import mod  # noqa: F401 - the fixture
from tests.test_reply import _record_origin, relay_mod  # noqa: F401 - fixture reuse

OPERATOR = Path(__file__).resolve().parents[2]
DETECTOR = OPERATOR / "hermes-smd-overlay" / "shared" / "reply_could_not.py"
READ_BY_THE_MODEL = (
    "skills/**/*.md",
    "templates/**/*.md",
    "connectors/*/*_connector/**/*.py",
    "hermes-smd-overlay/plugins/**/*.py",
    "hermes-smd-overlay/shared/**/*.py",
)


def _folded(path: Path) -> str:
    """The file as one line: a sentence wrapped, or split between two string literals, reads whole."""
    text = path.read_text(encoding="utf-8").replace("\\'", "'")
    return "".join(c for c in text.lower() if c.isalnum())


def _holding(path: Path) -> bool:
    return "".join(c for c in reply_could_not.LOOK_INTO.lower() if c.isalnum()) in _folded(path)


def test_only_the_detector_holds_the_sentence() -> None:
    files = [p for g in READ_BY_THE_MODEL for p in OPERATOR.glob(g) if "tests" not in p.parts]
    assert len(files) > 200
    assert [str(p.relative_to(OPERATOR)) for p in files if _holding(p)] == [
        str(DETECTOR.relative_to(OPERATOR))
    ]


def test_a_sentence_split_between_two_literals_is_still_seen(tmp_path) -> None:
    split = tmp_path / "x.py"
    split.write_text("""A = ('Let me look into '\n    "that. I'll reply in this thread.")\n""")
    assert _holding(split)


@pytest.mark.parametrize("note", ["The list is filed; the index is left.", "Nothing was found."])
def test_a_seat_that_sends_a_turns_text_sends_no_closing_note(relay_mod, note) -> None:  # noqa: F811
    """The variation: a seat whose final text IS its reply (AgentMail). The note is for whoever finishes the email."""
    plugin, _d1, sent = relay_mod
    _record_origin(message_id="m-left", session="s-left")
    out = plugin._deliver_text_reply("s-left", f"{note}\n\n[SILENT]", attempted=False)
    assert out == "silent" and sent == []
    assert silence.closing_note(f"{note}\n\n[SILENT]") == (note, True)
