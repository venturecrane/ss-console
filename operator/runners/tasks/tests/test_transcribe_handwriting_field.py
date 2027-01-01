"""The transcription's ``HANDWRITING:`` field stays out of demand and drafting text.

The page prompt is the chronology's (``stages/vision.SYSTEM``), whose REQUIRED
first line is ``HANDWRITING: yes|no``. The chronology turns that line into its
page mark (``handwriting_field``); the demand and drafting transcription
(``demand/transcribe.py``) kept the raw reply, so the field line sat in the
source text their drafters read (the 2026-11-10 kinds of work review, finding F2).

Each case runs the REAL ``transcribe.run`` over a real one-page PDF through the
REAL ``llm.Doorway`` and usage ledger, at $0: a fresh page answered by a fake
client, and a resumed task whose saved partial holds a raw reply from before the
fix.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from anthropic.types import Message, TextBlock, Usage
from tasks.demand import transcribe
from tasks.ledger import Ledger
from tasks.llm import Doorway
from tasks.stages import vision


class Client:
    """Answers every page with ``reply``; counts the calls."""

    def __init__(self, reply: str) -> None:
        self.reply, self.calls = reply, 0
        self.messages = self

    def create(self, **params: Any) -> Message:
        self.calls += 1
        return Message(
            id="msg_test",
            type="message",
            role="assistant",
            model=str(params["model"]),
            content=[TextBlock(type="text", text=self.reply)],
            stop_reason="end_turn",
            stop_sequence=None,
            usage=Usage(input_tokens=1500, output_tokens=60),
        )


def _task(tmp_path: Path) -> tuple[Path, Path]:
    data = tmp_path / "data"
    data.mkdir()
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(pdf))
    text = data / "doc-1.txt"
    text.write_text("[p.1]\n\x01\x02\n", encoding="utf-8")
    row = {
        "id": "doc-1",
        "name": "scan.pdf",
        "source_path": str(pdf),
        "pages": 1,
        "transcribe": "all",
        "text_path": str(text),
    }
    (data / "extracted.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    return data, text


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_a_fresh_page_reaches_the_source_text_without_the_field(tmp_path, answer):
    """MUTATION: keep the raw reply in ``_merge`` and the field line is in the text."""
    data, text = _task(tmp_path)
    client = Client(f"HANDWRITING: {answer}\nBP 142/102 on 2024-03-01.")
    door = Doorway(ledger=Ledger(data / "usage-ledger.jsonl"), client=client, log=lambda _m: None)
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1)
    out = text.read_text(encoding="utf-8")
    assert client.calls == 1
    assert "HANDWRITING" not in out
    assert out == "[p.1] (machine transcription)\nBP 142/102 on 2024-03-01.\n"


def test_a_resumed_task_drops_the_field_from_a_page_it_already_paid_for(tmp_path):
    data, text = _task(tmp_path)
    (data / "partial").mkdir()
    (data / "partial" / "doc-1.jsonl").write_text(
        json.dumps({"page": 1, "text": "HANDWRITING: no\nVisit on 2024-03-01."}) + "\n", encoding="utf-8"
    )
    client = Client("never asked")
    door = Doorway(ledger=Ledger(data / "usage-ledger.jsonl"), client=client, log=lambda _m: None)
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1)
    assert client.calls == 0
    assert text.read_text(encoding="utf-8") == "[p.1] (machine transcription)\nVisit on 2024-03-01.\n"


def test_the_chronology_page_mark_is_unchanged():
    """The chronology keeps its own reading of the field: ``[handwritten]`` on
    yes, nothing on no, and a reply without the field marked handwritten."""
    assert vision.handwriting_field("HANDWRITING: yes\nBP 142/102") == "[handwritten]\nBP 142/102"
    assert vision.handwriting_field("HANDWRITING: no\nBP 142/102") == "BP 142/102"
    assert vision.handwriting_field("BP 142/102") == "[handwritten]\nBP 142/102"
    assert vision.handwriting_field(vision.FAILED) == vision.FAILED
