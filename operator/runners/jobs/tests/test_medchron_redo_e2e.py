"""A redo end to end through the real driver (2026-12-02, ``jobs/medchron/redo_seed.py``).

A delivered job's directory also holds what its merge and later stages wrote:
its filed body, its exhibit merges, its audit release, and SMD's hand
corrections. An earlier seeding carried the stale files into the redo, which
then shipped the old body (without its Prior Medical History) and the old
exhibit merges in its Limitations; a later one dropped SMD's corrections. This
test delivers a job, plants exactly those files in it, seeds a redo from it,
and runs the redo: the filed body is the redo's own, from the redo's merge on,
SMD's correction is in it, and every entry the delivered job already paid for
costs nothing again.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs.medchron import dag, redo, redo_live, redo_seed
from jobs.stages import merge as merge_mod
from test_decisions_driver import REAL_MAP, _driver, _NoNetwork, _Stream, _text_msg
from jobs_testkit import seed_folders

OLD = "01M8TBR8000000000000000000"
TOKEN = f"{OLD}-0001"

#: The map's answer with a pre-incident visit added, so the job has a Prior
#: Medical History to summarize.
MAP = REAL_MAP.replace(
    "## ENTRIES\n",
    "## ENTRIES\n12/01/2025\nExample Clinic | Patient Complaints & Limitations\n\n"
    "The patient reports neck stiffness before the collision. (FILE: f1.pdf, p. 2)\n\n",
    1,
).replace("## INDEX\n", "## INDEX\n2025-12-01 | Example Clinic | M54.2 | f1.pdf\n", 1)
STALE_MERGE = [
    {
        "kept": 1,
        "kept_title": "Old Clinic",
        "dropped_old": 2,
        "files_kept": ["old-kept-copy.pdf"],
        "files_dropped": ["old-stale-duplicate.pdf"],
        "pages": 3,
    }
]


class _Client(_NoNetwork):
    """The driver's scripted client, with a pre-incident visit: the filter
    calls it material and the summary repeats its entries (so it cites only
    what they cite). Counts every paid call by kind."""

    def _kind(self, kw: dict[str, Any]) -> str:
        sysm = self._system(kw)
        if "triaging PRE-INCIDENT" in sysm:
            return "filter"
        if "Prior Medical History section" in sysm:
            return "summarize"
        if "ENTRY READ:" in sysm:
            return "entry_read"
        if "INDEPENDENT PRE-DELIVERY REVIEW" in sysm:
            return "review"
        if "classify single pages" in sysm:
            return "classify"
        if kw.get("tool_choice"):
            return "verify"
        return "other"

    def __init__(self) -> None:
        super().__init__()
        self.kinds: list[str] = []

    def create(self, **kw: Any) -> Any:
        self.kinds.append(self._kind(kw))
        if self.kinds[-1] == "summarize":
            self.calls.append(kw)
            return _text_msg(kw["messages"][0]["content"])
        return super().create(**kw)

    def stream(self, **kw: Any) -> Any:
        self.kinds.append(self._kind(kw))
        kind = self.kinds[-1]
        if kind == "filter":
            self.calls.append(kw)
            return _Stream(_text_msg("1 | MATERIAL | prior neck care, same region as the claim"))
        if kind == "summarize":
            self.calls.append(kw)
            return _Stream(_text_msg(kw["messages"][0]["content"]))
        if kind in ("entry_read", "review"):
            return super().stream(**kw)
        self.calls.append(kw)
        return _Stream(_text_msg(MAP))


def _set_job(job_dir: Path, **fields: Any) -> None:
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    body.update(fields)
    (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))


def test_a_seeded_redo_files_its_own_merge_and_pays_nothing_for_unchanged_entries(
    tmp_path: Path,
    job_dir: Path,
    firm_config_path: Path,
    pricing_path: Path,
    data_root: Path,
    fake_pipeline: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_folders(data_root, ["MEDICAL"])
    first = _Client()
    o = _driver(job_dir, firm_config_path, pricing_path, client=first).run()[0]
    assert o.outcome == "delivered", o
    assert first.kinds.count("filter") == 1 and first.kinds.count("entry_read") >= 1, first.kinds
    sd = data_root / "example-matter"
    run = sd / "runs" / "alpha"
    delivered = (run / "final-chronology.md").read_text()
    assert "Prior Medical History" in delivered and "neck stiffness before the collision" in delivered

    # What the delivered job's merge and later stages left behind, made stale.
    (run / "entries_scoped_final.md").write_text("01/20/2026\nOLD BODY\nThe old filed body. (Exhibit 1 - p. 2)")
    (run / "entries_final.md").write_text("01/20/2026\nOLD BODY\nThe old filed body. (Exhibit 1 - p. 2)")
    (run / "exhibit_merges.json").write_text(json.dumps(STALE_MERGE))
    (sd / "drops.json").write_text(json.dumps({}))  # recorded nothing: a decision present would refuse the redo
    (run / "tripwire-release.json").write_text(json.dumps({"released": ["everything"]}))

    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(sd, staged, ["alpha"])
    shutil.move(str(sd), str(data_root / "old-delivered"))  # the redo reads only its staging
    sd.mkdir()
    assert redo_seed.seed(staged, sd, ["alpha"], [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)])
    for stale in ("entries_scoped_final.md", "entries_final.md", "exhibit_merges.json", "tripwire-release.json"):
        assert not (run / stale).exists(), stale
    assert not (sd / "drops.json").exists()  # a decision file is never copied into a redo

    _set_job(job_dir, redo_of=OLD, redo_newer="none")

    def merged(sr: Any) -> int:
        """The merge, and the record PR 4316's merge writes itself (stand-in until it lands)."""
        rc = merge_mod.run(sr)
        if rc == 0:
            (sr.slug_dir / "runs" / sr.unit.unit / redo.COLLAPSE_FILE).write_text(
                json.dumps({"ran": True, "drops": 0, "words_before": 1, "words_after": 1})
            )
        return rc

    monkeypatch.setattr(redo, "record", lambda rd, dst, firm_form=None, convert=None: 2)
    # The lane's live answer just before filing: no newer chronology (``redo_live``).
    monkeypatch.setattr(redo_live, "ask", lambda _jd: "none")
    again = _Client()
    d = _driver(job_dir, firm_config_path, pricing_path, client=again)
    d._runner_override = {"merge": merged}
    o = d.run()[0]
    assert o.outcome == "delivered", o

    body = (run / "final-chronology.md").read_text()
    # The redo's own body, from its own merge on.
    assert "OLD BODY" not in body
    assert (run / redo.COLLAPSE_FILE).is_file() and (run / "entries_final.md").is_file()
    assert "neck pain after the collision" in body
    # Its Prior Medical History, which the old body lacked once copied.
    assert "Prior Medical History" in body and "neck stiffness before the collision" in body
    # Limitations name only the redo's own exhibit merges (here: none).
    assert "old-stale-duplicate.pdf" not in body and "old-kept-copy.pdf" not in body
    merges = run / "exhibit_merges.json"
    assert not merges.exists() or json.loads(merges.read_text()) == []
    # Nothing already paid for is paid again: no map, no pre-incident verdict,
    # no scanned-page label, no entry read.
    paid = [k for k in again.kinds if k in ("other", "filter", "classify", "entry_read")]
    assert paid == [], again.kinds
