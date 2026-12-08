"""A first draft of every kind that now takes revisions runs as it did before them: the agent's own documents
and exhibits filed, no exhibit cut by code and no run to fix an exhibit list, and no propounded set check.

The revision path (documents/revise/) ships with the modules it shares with code-cut first-draft exhibits
(discovery/exhibits.py, exhibits.py) and a propounded set's own checks (documents/propounded.py), wired into
revisions only. Each kind's real plug-in is run here, its draft, check and file steps, through the stand-in
Ctx of test_document_job.py, whose work runs answer only the call keys a first draft made before; any other
run (an exhibit list rewritten, say) fails at once."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import companion
from packs.law_ca.documents import job
from packs.law_ca.tests.test_document_job import Ctx
from workrunner.core.registry import load_plugin

KINDS = Path(__file__).resolve().parents[1] / "kinds"
#: Each kind that takes revisions, with the documents its first draft lists.
PARENTS = {
    "discovery_responses": [{"file": "Responses.docx", "set_type": "special_interrogatories", "requests": ["1"],
                             "exhibits": ["Exhibit 1.pdf"]}],
    "discovery_set": [{"file": "Set.docx", "requests": ["1"], "count_asked": None, "count_written": 1}],
    "mediation_brief": [{"file": "Brief.docx"}],
    "legal_memo": [{"file": "Memo.docx"}],
    "depo_outline": [{"file": "Outline.docx"}],
}  # fmt: skip


class Calls(Ctx):
    """The stand-in Ctx, keeping each run's call key in order."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.calls: list[str] = []
        self.briefs: list[str] = []

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs.append(brief)
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)


@pytest.mark.parametrize("kind", sorted(PARENTS))
def test_a_first_draft_runs_and_files_as_before_revisions(tmp_path: Path, kind: str) -> None:
    plugin = load_plugin(KINDS / kind / "plugin.py", f"_first_draft_{kind}")
    listed = PARENTS[kind]
    made: dict[str, Any] = {d["file"]: b"PK the agent's own document" for d in listed}
    made |= {x: b"%PDF the agent's own exhibit" for d in listed for x in d.get("exhibits") or []}
    made["result.json"] = {"documents": listed, "need": None}
    clean = {"documents": [{"file": d["file"], "document_findings": [],
                            "requests": [{"request": r, "verdict": "ok"} for r in d.get("requests") or []]}
                           for d in listed]}  # fmt: skip
    ctx = Calls(runs={"draft": made, "check": {"check.json": clean}}, tmp=tmp_path)
    drafted = plugin.run_step("draft", ctx)
    assert isinstance(drafted, job.Done), drafted
    ctx.results["draft"] = drafted.result
    checked = plugin.run_step("check", ctx)
    assert isinstance(checked, job.Done), checked
    ctx.results["check"] = checked.result
    plugin.run_step("file", ctx)
    assert ctx.calls == ["draft", "check"]  # no exhibit run, no redraft: the draft was clean
    # The drafter is told neither what code decided about a propounded set nor that code cuts the exhibits.
    assert not any("Code read the request and decided" in b or "Do NOT make exhibit PDFs" in b for b in ctx.briefs)
    assert checked.result["noted"] == []  # no propounded check, no exhibit note: nothing for the attorney
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) == set(made) - {"result.json"} and companion.NAME not in filed  # the agent's own files
    for name, payload in filed.items():
        assert "revises" not in payload  # a first draft replaces nothing
        if name.endswith(".pdf"):
            assert payload["role"] == "exhibit"  # recorded as an exhibit, so a later revision knows it
