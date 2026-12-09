"""A first draft of every kind that takes revisions runs as it did before them, brief for brief.

The revision path (documents/revise/) ships with the modules it shares with code-cut first-draft exhibits
(discovery/exhibits.py, exhibits.py) and a propounded set's own checks (documents/propounded.py), wired into
revisions only. Each kind's real plug-in is run here through its draft, check and file steps, on two paths: a
clean draft, and a draft the check finds fault with, so it is drafted again and checked again. Every brief a
run is given is compared byte for byte with the brief main gave for the same inputs
(fixtures/first_draft_briefs.json, written by main's plug-ins), and what is filed is what main filed: the
agent's own documents and exhibits, the note when the check left something, an exhibit PDF with no role.

The stand-in Ctx of test_document_job.py answers only the call keys a first draft makes; any other run (an
exhibit list rewritten, say) fails at once. To write the fixture from another tree's plug-ins, run this file
there with FIRST_DRAFT_BRIEFS_OUT=<path>."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import companion
from packs.law_ca.documents import job
from packs.law_ca.tests.test_document_job import Ctx
from workrunner.core.registry import load_plugin

KINDS = Path(__file__).resolve().parents[1] / "kinds"
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "first_draft_briefs.json"
#: Each kind that takes revisions, with the documents its first draft lists.
PARENTS = {
    "discovery_responses": [{"file": "Responses.docx", "set_type": "special_interrogatories", "requests": ["1"],
                             "exhibits": ["Exhibit 1.pdf"]}],
    "discovery_set": [{"file": "Set.docx", "requests": ["1"], "count_asked": None, "count_written": 1}],
    "mediation_brief": [{"file": "Brief.docx"}],
    "legal_memo": [{"file": "Memo.docx"}],
    "depo_outline": [{"file": "Outline.docx"}],
}  # fmt: skip
PATHS = ("clean", "revised")


class Calls(Ctx):
    """The stand-in Ctx, keeping each run's call key and brief in order."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.calls: list[str] = []
        self.briefs: list[str] = []

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs.append(brief)
        return super().work(call_key, brief, reads=reads, timeout_s=timeout_s)


def _verdicts(listed: list[dict[str, Any]], fault: str | None) -> dict[str, Any]:
    """The check's reply: every request ok, and on a fault one finding on the first document."""
    docs = []
    for n, d in enumerate(listed):
        found = [{"code": fault, "say": "The file gives another date."}] if fault and n == 0 else []
        requests = [{"request": r, "verdict": "ok"} for r in d.get("requests") or []]
        docs.append({"file": d["file"], "document_findings": found, "requests": requests})
    return {"documents": docs}


def _run(tmp: Path, kind: str, path: str) -> tuple[Calls, Any]:
    plugin = load_plugin(KINDS / kind / "plugin.py", f"_first_draft_{kind}_{path}")
    listed = PARENTS[kind]
    made: dict[str, Any] = {d["file"]: b"PK the agent's own document" for d in listed}
    made |= {x: b"%PDF the agent's own exhibit" for d in listed for x in d.get("exhibits") or []}
    made["result.json"] = {"documents": listed, "need": None}
    clean = {"check.json": _verdicts(listed, None)}
    runs = {"draft": made, "check": clean}
    if path == "revised":
        fault = plugin.JOB.spec.checker_codes[0]
        runs = {"draft": made, "check": {"check.json": _verdicts(listed, fault)}, "redraft": made, "recheck": clean}
    ctx = Calls(runs=runs, tmp=tmp)
    drafted = plugin.run_step("draft", ctx)
    assert isinstance(drafted, job.Done), drafted
    ctx.results["draft"] = drafted.result
    checked = plugin.run_step("check", ctx)
    assert isinstance(checked, job.Done), checked
    ctx.results["check"] = checked.result
    plugin.run_step("file", ctx)
    return ctx, checked


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("kind", sorted(PARENTS))
def test_a_first_draft_runs_and_files_as_before_revisions(tmp_path: Path, kind: str, path: str) -> None:
    ctx, checked = _run(tmp_path, kind, path)
    key = f"{kind}/{path}"
    out = os.environ.get("FIRST_DRAFT_BRIEFS_OUT")
    if out:  # writing the fixture from this tree's plug-ins (main's), never a comparison
        have = json.loads(Path(out).read_text()) if Path(out).exists() else {}
        Path(out).write_text(json.dumps({**have, key: dict(zip(ctx.calls, ctx.briefs))}, indent=1, sort_keys=True))
        return
    assert ctx.calls == (["draft", "check"] if path == "clean" else ["draft", "check", "redraft", "recheck"])
    main = json.loads(GOLDEN.read_text(encoding="utf-8"))[key]
    assert sorted(main) == sorted(ctx.calls)
    for call, brief in zip(ctx.calls, ctx.briefs):
        assert brief == main[call], f"{key}: the {call} brief is not main's"
    made = {d["file"] for d in PARENTS[kind]} | {x for d in PARENTS[kind] for x in d.get("exhibits") or []}
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) - {companion.NAME} == made  # the agent's own files
    assert companion.NAME not in filed  # the recheck left nothing: no note for the attorney
    assert checked.result["revised"] is (path == "revised")
    for name, payload in filed.items():
        assert "revises" not in payload  # a first draft replaces nothing
        if name.endswith(".pdf"):
            assert "role" not in payload  # recorded as main records it (an older seat's recorder takes no other)
