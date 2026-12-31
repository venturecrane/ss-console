"""A chronology planned on brief versions newer than the running code goes to help and pays for nothing.

A job records the brief version it was planned with (common.BRIEFS, in the inventory and pages results) and
uses those briefs to the end. If a release that added a version is taken back while such a job is open, the
older code once fell back quietly to its own newest briefs: every request changed, so every run the job had
settled would be paid for again with other words. It now stops at help, naming the version. A version at or
below the code's own still falls back, which is how one brief serves a later set (image_v2 in v2 and on)."""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.tests.chron_support import KIND, Ctx, run
from document_deliverables.runs.core import declaration
from document_deliverables.runs.api import NeedHelp


def test_a_task_planned_on_newer_briefs_goes_to_help_and_pays_for_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Ctx(tmp_path)
    monkeypatch.setattr(common, "BRIEFS", "v3")  # planned by a release that had v3
    step, _ = run(ctx, until="inventory")
    assert step == "inventory" and ctx.results["inventory"]["briefs"] == "v3"
    monkeypatch.setattr(common, "BRIEFS", "v2")  # that release taken back
    step, outcome = run(ctx)
    assert step == "sort" and isinstance(outcome, NeedHelp), (step, outcome)
    assert outcome.stop_code == common.BRIEF_TOO_NEW == "brief_version_unknown"
    assert "v3" in outcome.tried and "v2" in outcome.tried
    assert ctx.calls == []  # no run was made, so none was paid for


def test_a_version_at_or_below_the_codes_own_still_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "BRIEFS", "v3")
    assert common.brief("image", "v2") != common.brief("image", "v1")  # v2's own image brief
    assert common.brief("sort", "v2") == common.brief("sort", "v1")  # sort had no v2: v1 serves it


def test_the_code_refuses_only_what_is_newer_than_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "BRIEFS", "v2")
    with pytest.raises(common.BriefTooNew):
        common.brief("sort", "v3")
    assert common.brief("sort", "v2")


def test_the_stop_is_declared_so_the_runner_opens_help_not_a_kind_defect() -> None:
    assert common.BRIEF_TOO_NEW in declaration.load(KIND / "kind.toml").stops
