"""The rehearsal's memory copy hides the notes named in a list kept outside the repo, and reads back which notes
the lead opened. Every name is invented."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import rehearse_memory


def test_named_notes_and_their_index_lines_are_hidden_and_the_rest_kept(tmp_path: Path) -> None:
    mem = tmp_path / "memory"
    mem.mkdir()
    (mem / "note_answer.md").write_text("the answer, invented\n")
    (mem / "note_format.md").write_text("a format note, invented\n")
    (mem / "MEMORY.md").write_text("- [Answer](note_answer.md)\n- [Format](note_format.md)\n- a loose line to drop\n")
    hide = tmp_path / "hide.txt"
    hide.write_text("note_answer.md\n- a loose line to drop\n")
    settings = tmp_path / "lead-settings.json"
    settings.write_text(json.dumps({"disableAllHooks": True}))
    out = rehearse_memory.hide(mem, hide, tmp_path / "copy" / "memory", settings)
    copy = tmp_path / "copy" / "memory"
    assert sorted(p.name for p in copy.iterdir()) == ["MEMORY.md", "note_format.md"]
    assert (copy / "MEMORY.md").read_text() == "- [Format](note_format.md)\n"
    assert json.loads(out.read_text()) == {"disableAllHooks": True, "autoMemoryDirectory": str(copy)}


def test_the_notes_the_lead_opened_are_read_from_its_transcript(tmp_path: Path) -> None:
    mem = tmp_path / "memory"
    mem.mkdir()

    def read(path: Path) -> str:
        block = {"type": "tool_use", "name": "Read", "input": {"file_path": str(path)}}
        return json.dumps({"message": {"content": [block]}})

    talk = tmp_path / "t.jsonl"
    talk.write_text("\n".join([read(mem / "MEMORY.md"), read(mem / "note_format.md"), read(tmp_path / "x.txt"),
                               read(mem / "note_format.md"), "not json"]))  # fmt: skip
    assert rehearse_memory.opened(mem, talk) == ["MEMORY.md", "note_format.md"]
