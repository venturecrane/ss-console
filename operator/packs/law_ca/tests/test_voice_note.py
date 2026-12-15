"""The voice code chose for a job reaches the drafter's and the checker's briefs (documents/voice_note.py).

The workspace lays out ``examples/voice.txt`` before the job runs (workrunner_adapters/voice_inputs.py); a
job laid out without it is briefed exactly as before. Every name here is invented.
"""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import job, voice_note
from packs.law_ca.tests.test_document_job import GENERAL, KINDS, MEMO, Ctx, _runs

SAID = "## THE VOICE (chosen by code)\n\nThis document is Ann Field's.\n> Never use Latin phrases."


def _briefs(tmp: Path) -> dict[str, str]:
    ctx = Ctx(runs=_runs(MEMO, {"documents": [{"file": "Memo.docx", "document_findings": []}]}), tmp=tmp)
    j = job.Job(GENERAL, KINDS / "legal_memo")
    drafted = j.run_step("draft", ctx)
    ctx.results["draft"] = drafted.result
    j.run_step("check", ctx)
    return ctx.brief_of


def test_the_drafter_and_the_checker_are_told_the_voice(tmp_path: Path) -> None:
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / voice_note.TEXT).write_text(SAID + "\n")
    told = _briefs(tmp_path)
    assert told["draft"].endswith(SAID + "\n") and told["check"].endswith(SAID + "\n")


def test_without_a_voice_the_briefs_are_as_before(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    before = _briefs(tmp_path / "a")
    (tmp_path / "b" / "examples").mkdir(parents=True)
    (tmp_path / "b" / "examples" / voice_note.TEXT).write_text("")
    assert _briefs(tmp_path / "b") == before
    assert all("THE VOICE" not in b for b in before.values())
