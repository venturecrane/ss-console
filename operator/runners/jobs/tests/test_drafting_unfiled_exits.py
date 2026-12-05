"""The upload stage's exits a drafting job reports, each by its own reason.

Review 2026-12-04: a send whose outcome is unknown (exit 3) and a filing record
older than the ``sent`` flag (exit 4) were both reported as "the read-back is
short", a wait that resolves itself. Neither is: the upload never sends either
name again, so a person reads the folder on the matter. Every value invented.
"""

from __future__ import annotations

import json

import pytest

from bin.lib import work_health_drafting as triage
from drafting_testkit import make_inputs, make_job, seat_with, standard_docs
from jobs.demand import deliver
from jobs.drafting import endings, review_first
from jobs.drafting.forms import lane_hook as form_hook
from jobs.drafting.outcome import REASON
from jobs.drafting.run import SHORT, DraftingRun
from jobs.filing import EXIT_PRE_FLAG, EXIT_SEND_UNKNOWN, EXIT_SHORT
from jobs.stages import upload


def _at_file(tmp_path, pricing_path, monkeypatch, code: int) -> DraftingRun:
    """A job whose documents are built, filed through an upload that ends ``code``."""
    seat = seat_with(standard_docs())
    r = DraftingRun(
        make_job(tmp_path / "job", cls="memo"),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(pricing_path),
        seat_factory=lambda: seat,
        client=object(),
        log=lambda _m: None,
        readback_pause=0.0,
    )
    (deliver.out_dir(r.data) / "upload_manifest.json").write_text(json.dumps([]), encoding="utf-8")
    r._done("manifest")
    monkeypatch.setattr(review_first, "gate", lambda *a, **k: False)
    monkeypatch.setattr(form_hook, "first_set_gate", lambda *a, **k: False)
    monkeypatch.setattr(deliver, "file_to_matter", lambda *a, **k: {"exit": code, "said": "upload: stopped"})
    return r


@pytest.mark.parametrize(
    ("code", "reason"),
    [(EXIT_SEND_UNKNOWN, "filing_send_unknown"), (EXIT_PRE_FLAG, "filing_record_predates")],
)
def test_an_unresolved_filing_is_reported_as_itself_never_as_a_short_read_back(
    tmp_path, pricing_path, monkeypatch, code, reason
):
    """FALSIFIER: map exits 3 and 4 to ``SHORT`` again and SMD waits for files
    that will never appear, while the matter's folder holds an unknown send."""
    v = _at_file(tmp_path, pricing_path, monkeypatch, code).run()
    assert v.outcome == "failed" and REASON.match(v.reason), v.reason
    assert v.reason == f"{reason}: {upload.EXITS[code][1]}"
    assert "read-back is short" not in v.reason
    assert endings.ending(reason) == endings.Ending("smd", ("failed",), False, "none")
    assert "Read the job's folder on the matter" in str(triage.next_step("drafting", reason))


def test_a_short_read_back_is_still_a_short_read_back(tmp_path, pricing_path, monkeypatch):
    v = _at_file(tmp_path, pricing_path, monkeypatch, EXIT_SHORT).run()
    assert (v.outcome, v.reason) == ("failed", SHORT)
