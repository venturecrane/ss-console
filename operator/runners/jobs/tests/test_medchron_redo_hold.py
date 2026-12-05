"""A redo held before it files, for SMD to add to (``medchron/redo_hold.py``,
``medchron/redo_release.py``), and every ending of its release.

WHY (2026-12-04). The delivered chronology being redone had rows added by
hand from another matter's records, which the job never read, and a redo
filed and emailed the attorney as soon as its gates passed. Invented values
only.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_medchron_redo import OLD, _fake_convert

from jobs import resume
from jobs.medchron import dag, redo, redo_form, redo_hold, redo_release
from jobs.proof import holds
from jobs.stages import upload

JOB = "01M9HOLD000000000000000000"
NAME = "Alpha Example - Medical Chronology 12-04-26.docx"


def _docx(path: Path, text: str = "Visit one. Visit two.") -> Path:
    import docx as python_docx

    doc = python_docx.Document()
    doc.add_paragraph(text)
    doc.save(str(path))
    return path


def _sr(tmp_path: Path, *, hold: bool = True, before: int = 100) -> Any:
    """A redo at ``upload``: rendered (its document and page record) and manifested."""
    jd = tmp_path / "job"
    jd.mkdir(exist_ok=True)
    slug = tmp_path / "data" / "firm"
    out, rd = slug / "out" / "alpha", slug / "runs" / "alpha"
    out.mkdir(parents=True, exist_ok=True)
    rd.mkdir(parents=True, exist_ok=True)
    doc = _docx(out / NAME, "The job's own chronology.")
    data = doc.read_bytes()
    manifest = [
        {"name": NAME, "folder": "f", "local_path": str(doc), "sha256": hashlib.sha256(data).hexdigest(),
         "bytes": len(data)},
        {"name": "Notes.docx", "folder": "f", "local_path": str(out / "Notes.docx"), "sha256": "b" * 64,
         "bytes": 3},
    ]  # fmt: skip
    (out / "upload_manifest.json").write_text(json.dumps(manifest))
    (rd / redo.PAGES_FILE).write_text(json.dumps({"pages": 70, "document": NAME, "firm_admin_pages": "omit"}))
    job = SimpleNamespace(redo_of=OLD, redo_hold_before_file=hold, redo_pages_before=before,
                          path=jd / "job.yaml", matter_id="m-1", redo_newer="none")  # fmt: skip
    return SimpleNamespace(job=job, slug_dir=slug, unit=SimpleNamespace(unit="alpha"), seat=None, log=lambda _m: None)


@pytest.fixture
def filed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from jobs import filing

    calls: list[str] = []
    monkeypatch.setattr(filing, "file_into_new_folder", lambda *a, **k: calls.append("filed") or 0)
    return calls


def _release(sr: Any, by: str = "ops@smd.example", why: str = "added the rows SMD read") -> None:
    jd = Path(sr.job.path).parent
    (jd / resume.HELD_RELEASE_MARKER).write_text(json.dumps({"by": by, "why": why}))


def _manifest(sr: Any) -> list[dict[str, Any]]:
    return json.loads((sr.slug_dir / "out" / "alpha" / "upload_manifest.json").read_text())


def _never_newer(_jd: Path) -> str:
    return "none"


# ---- the flag rides the redo block ---------------------------------------------------------


def test_the_flag_rides_the_redo_block_through_the_broker_and_the_job() -> None:
    from workspace_broker import medchron_redo

    assert redo_form._parser().parse_args([OLD, "--by", "a", "--source", "b", "--cap", "5",
                                           "--hold-before-file"]).hold_before_file  # fmt: skip
    raw = {
        "of": OLD,
        "by": "ops",
        "why": "merge",
        "pages_before": 9,
        "old_sha256": "a" * 64,
        "staging": "staged-redo-1",
    }
    assert medchron_redo.parse({"redo": raw})["hold_before_file"] is False
    held = medchron_redo.parse({"redo": {**raw, "hold_before_file": True}})
    assert held["hold_before_file"] is True
    with pytest.raises(medchron_redo.RedoRefused):
        medchron_redo.parse({"redo": {**raw, "hold_before_file": "yes"}})
    assert medchron_redo.mark({"units": []}, held)["redo_hold_before_file"] is True
    assert "redo_hold_before_file" not in medchron_redo.mark({"units": []}, medchron_redo.parse({"redo": raw}))
    # Only root asks for a redo: an agent envelope carrying the flag is refused.
    assert medchron_redo.refusal_for_caller({"envelope": {"redo_hold_before_file": True}}, 1000)
    import inspect

    from jobs.medchron import job as job_mod
    from jobs.medchron.lane import MedchronLane

    assert '"redo_hold_before_file"' in inspect.getsource(MedchronLane._write_job)  # copied into job.yaml
    assert job_mod.Job.__dataclass_fields__["redo_hold_before_file"].default is False


# ---- the hold ---------------------------------------------------------------------------------


def test_a_held_redo_parks_before_upload_and_files_and_sends_nothing(tmp_path: Path, filed: list[str]) -> None:
    sr = _sr(tmp_path)
    assert upload.run(sr, ask_newer=_never_newer) == redo_hold.HOLD_EXIT
    assert upload.run(sr, ask_newer=_never_newer) == redo_hold.HOLD_EXIT  # a plain resume holds again
    assert filed == []
    outcome, reason = dag.BY_NAME["upload"].exit_map[redo_hold.HOLD_EXIT]
    assert outcome == dag.HELD and reason.startswith("redo_held_for_smd: ") and "nothing was filed" in reason
    # Waiting on SMD, paged to SMD under its own code, never the firm's question.
    assert holds.classify("medchron", reason) == (holds.SMD_FINISHING, "redo_held")
    from workspace_broker import hold_class

    assert hold_class.classify("medchron", reason) == (hold_class.SMD_FINISHING, "redo_held")


def test_a_redo_without_the_flag_files_as_before(tmp_path: Path, filed: list[str]) -> None:
    assert upload.run(_sr(tmp_path, hold=False), ask_newer=_never_newer) == 0 and filed == ["filed"]


# ---- ending 1: released and delivered ------------------------------------------------------------


def test_released_without_a_document_files_the_jobs_own_unchanged(tmp_path: Path, filed: list[str]) -> None:
    sr = _sr(tmp_path)
    before = _manifest(sr)
    _release(sr)
    assert upload.run(sr, ask_newer=_never_newer) == 0 and filed == ["filed"]
    assert _manifest(sr) == before
    rec = redo_hold.released(sr.slug_dir / "runs" / "alpha")
    assert rec is not None and rec["replaced"] is False and rec["by"] == "ops@smd.example"
    # The hold is spent: a later resume (a short read-back) files without SMD again.
    (Path(sr.job.path).parent / resume.HELD_RELEASE_MARKER).unlink()
    assert upload.run(sr, ask_newer=_never_newer) == 0 and filed == ["filed", "filed"]


def test_released_with_smds_document_files_it_and_records_it_replaced_the_reviewed_one(
    tmp_path: Path, filed: list[str]
) -> None:
    from workspace_broker import medchron_redo

    sr = _sr(tmp_path)
    reviewed = _manifest(sr)[0]["sha256"]
    merged = _docx(tmp_path / "merged.docx", "The job's own chronology, and SMD's added rows.")
    (Path(sr.job.path).parent / redo_hold.STAGED).write_bytes(merged.read_bytes())
    _release(sr)
    assert upload.run(sr, ask_newer=_never_newer, convert=_fake_convert(80)) == 0 and filed == ["filed"]
    row = _manifest(sr)[0]
    assert (sr.slug_dir / "out" / "alpha" / NAME).read_bytes() == merged.read_bytes()
    assert row["sha256"] == hashlib.sha256(merged.read_bytes()).hexdigest() != reviewed
    assert row["bytes"] == len(merged.read_bytes()) and _manifest(sr)[1]["sha256"] == "b" * 64
    assert not (Path(sr.job.path).parent / redo_hold.STAGED).exists()
    rd = sr.slug_dir / "runs" / "alpha"
    assert redo.recorded(rd) == 80  # the reply states the filed document's pages
    rec = redo_hold.released(rd) or {}
    assert (rec["replaced"], rec["sha_reviewed"], rec["sha_filed"]) == (True, reviewed, row["sha256"])
    # The delivered row carries it, and the broker writes it on the DELIVERED audit row.
    env = {"redo_of": OLD, "redo_pages_before": 100, "units": [{"unit": "alpha"}]}
    block = redo.delivery_block(env, sr.slug_dir)
    assert block is not None and block["pages_after"] == 80 and block["released"]["replaced"] is True
    meta = medchron_redo.released_meta({"redo": block})["redo_released"]
    assert meta == {"replaced": True, "by": "ops@smd.example", "why": "added the rows SMD read",
                    "sha_reviewed": reviewed, "sha_filed": row["sha256"]}  # fmt: skip
    assert medchron_redo.released_meta({"redo": {"of": OLD}}) == {}


# ---- ending 2: the replacement fails the page gate ----------------------------------------------


def test_a_replacement_over_the_page_gate_holds_and_leaves_the_jobs_document(tmp_path: Path, filed: list[str]) -> None:
    sr = _sr(tmp_path, before=100)
    before = _manifest(sr)
    own = (sr.slug_dir / "out" / "alpha" / NAME).read_bytes()
    (Path(sr.job.path).parent / redo_hold.STAGED).write_bytes(_docx(tmp_path / "long.docx").read_bytes())
    _release(sr)
    assert upload.run(sr, ask_newer=_never_newer, convert=_fake_convert(86)) == redo_hold.GATE_EXIT
    assert filed == [] and _manifest(sr) == before
    assert (sr.slug_dir / "out" / "alpha" / NAME).read_bytes() == own
    assert redo_hold.released(sr.slug_dir / "runs" / "alpha") is None
    outcome, reason = dag.BY_NAME["upload"].exit_map[redo_hold.GATE_EXIT]
    assert outcome == dag.HELD and reason.startswith("redo_no_collapse: upload: ")
    assert reason.startswith(redo_hold.RELEASABLE)  # SMD may release a shorter document
    assert holds.classify("medchron", reason) == (holds.SMD_FINISHING, "redo_held")


def test_a_replacement_whose_pages_cannot_be_measured_stays_held_for_smd(tmp_path: Path, filed: list[str]) -> None:
    sr = _sr(tmp_path)
    (Path(sr.job.path).parent / redo_hold.STAGED).write_bytes(_docx(tmp_path / "m.docx").read_bytes())
    _release(sr)

    def broken(_d: Path, _o: Path) -> Path:
        raise RuntimeError("no converter")

    assert upload.run(sr, ask_newer=_never_newer, convert=broken) == redo_hold.UNMEASURED_EXIT
    assert filed == [] and dag.BY_NAME["upload"].exit_map[redo_hold.UNMEASURED_EXIT][1].startswith(redo_hold.CODE)


# ---- the release command ----------------------------------------------------------------------


class _Lane:
    """The daemon's surface the root tool reads: its state, its queue, the job dir."""

    def __init__(self, tmp_path: Path, state: dict[str, Any]) -> None:
        self.queue = tmp_path / "queue"
        self.queue.mkdir(exist_ok=True)
        self.root = tmp_path / "jobs"
        (self.root / JOB).mkdir(parents=True, exist_ok=True)
        (self.root / JOB / "envelope.json").write_text("{}")
        self.state = dict(state)
        self.chowned: list[Path] = []

    def job_dir(self, j: str) -> Path:
        return self.root / j

    def _daemon_state(self, _j: str) -> dict[str, Any]:
        return dict(self.state)

    def _write_state(self, _j: str, **kw: Any) -> None:
        self.state.update(kw)

    def _chown_child(self, p: Path) -> None:
        self.chowned.append(p)


HELD = {"state": "held", "reason": dag.BY_NAME["upload"].exit_map[redo_hold.HOLD_EXIT][1]}


def test_the_release_stages_smds_document_and_the_daemon_carries_who_and_why_to_one_attempt(tmp_path: Path) -> None:
    d = _Lane(tmp_path, HELD)
    merged = _docx(tmp_path / "merged.docx")
    p = redo_release.plan(d, JOB, by="ops@smd.example", why="added three rows", docx=str(merged))
    redo_release.apply(d, p)
    staged = d.job_dir(JOB) / redo_hold.STAGED
    assert staged.read_bytes() == merged.read_bytes() and d.chowned == [staged]
    marker = json.loads((d.queue / f"{resume.MARKER_PREFIX}{JOB}.json").read_text())
    assert marker == {"job_id": JOB, "reason": "added three rows", "redo": [], "release_held": True,
                      "by": "ops@smd.example"}  # fmt: skip
    assert resume.take_requests(d) == [JOB]
    resume.start_run(d, JOB, ["run"])
    got = json.loads((d.job_dir(JOB) / resume.HELD_RELEASE_MARKER).read_text())
    assert got == {"by": "ops@smd.example", "why": "added three rows"}
    from jobs import run_record

    assert run_record.marker_event(marker) == "release"


def test_a_release_without_a_document_clears_an_old_staged_one(tmp_path: Path) -> None:
    d = _Lane(tmp_path, HELD)
    (d.job_dir(JOB) / redo_hold.STAGED).write_bytes(b"old")
    redo_release.apply(d, redo_release.plan(d, JOB, by="ops", why="file it as it is", docx=None))
    assert not (d.job_dir(JOB) / redo_hold.STAGED).exists()


@pytest.mark.parametrize("bad", ["not-a-zip", "empty-docx", "missing"])
def test_an_unreadable_replacement_is_refused_and_the_job_stays_held(tmp_path: Path, bad: str) -> None:
    d = _Lane(tmp_path, HELD)
    path = tmp_path / "x.docx"
    if bad == "not-a-zip":
        path.write_text("plain text, not a document")
    elif bad == "empty-docx":
        _docx(path, "")
    with pytest.raises(redo_release.Refused, match="unreadable"):
        redo_release.plan(d, JOB, by="ops", why="w", docx=str(path))
    assert not list(d.queue.iterdir()) and not (d.job_dir(JOB) / redo_hold.STAGED).exists()
    assert d.state == HELD


# ---- ending 4 and 5: the cap, and a stop by SMD ---------------------------------------------------


@pytest.mark.parametrize(
    "state",
    [
        # The cap holds the job at a paid stage before upload; the release is not for it.
        {"state": "held", "reason": "per_job_cap_usd: this run's projected cost would exceed the job's cap before map"},
        # SMD stopped it (``jobs.stop``): the daemon's state is no longer held.
        {"state": "stopped_by_smd", "reason": "stopped_by_smd: by ops: wrong matter"},
        {"state": "running", "reason": None},
        {"state": "delivered", "reason": None},
        # Another redo hold: the render's own page gate, not SMD's replacement.
        {"state": "held", "reason": "redo_no_collapse: render: the redo's record does not show each visit"},
    ],
)
def test_the_release_refuses_any_job_not_held_before_filing(tmp_path: Path, state: dict[str, Any]) -> None:
    d = _Lane(tmp_path, state)
    with pytest.raises(redo_release.Refused, match="not a redo held before filing"):
        redo_release.plan(d, JOB, by="ops", why="w", docx=None)
    assert not list(d.queue.iterdir())


def test_the_cap_hold_is_the_limits_own_and_the_stop_ends_the_job_for_good() -> None:
    assert holds.classify("medchron", "per_job_cap_usd: x")[1] == "limit_held"
    from jobs import smd_stop

    assert smd_stop.STATE == "stopped_by_smd"


def test_the_release_refuses_when_the_job_is_already_queued_and_needs_who_and_why(tmp_path: Path) -> None:
    d = _Lane(tmp_path, HELD)
    with pytest.raises(redo_release.Refused, match="both required"):
        redo_release.plan(d, JOB, by=" ", why="w", docx=None)
    (d.queue / f"{JOB}.json").write_text("{}")
    with pytest.raises(redo_release.Refused, match="already queued"):
        redo_release.plan(d, JOB, by="ops", why="w", docx=None)


# ---- the triage names it waiting on SMD -----------------------------------------------------------


def test_the_hourly_triage_names_the_hold_waiting_on_smd_not_a_failure() -> None:
    from bin.lib import work_health, work_health_proof

    reason = dag.BY_NAME["upload"].exit_map[redo_hold.HOLD_EXIT][1]
    job = work_health.Job(lane="medchron", job_id=JOB)
    job.events.append((work_health.parse_ts("2026-12-04T15:00:00Z"), "HELD", work_health.reason_token(reason)))
    got = work_health._waiting_on_smd("seat-x", job, "chronology", "HELD", work_health.reason_token(reason))
    assert got is not None and "waiting on SMD" in got.what and "redo_release" in got.todo
    assert work_health._waiting_on_smd("seat-x", job, "chronology", "HELD", "gate") is None
    assert "not a failure" in work_health_proof._PROOF_WORDS["redo_held"]
