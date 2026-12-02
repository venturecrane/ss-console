"""SMD's redo of a delivered chronology in the current form: the runner's half
(2026-12-02, ``jobs/medchron/redo.py``, ``redo_seed.py``, ``redo_form.py``).
The redo rebuilds from the delivered job's saved work and re-runs only from the
merge on; an unseeded redo reads nothing; the delivered labels stand only when
the rebuilt exhibits hold the same pages; condense reuses an unchanged entry's
short form; both documents' pages are measured on rendered pages; the root
command measures, stages and asks the broker with a ``redo`` block, and its dry
run prices the rebuild at $0. Synthetic values."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from jobs.hand_delivery import Refused
from jobs.medchron import config as config_mod, dag, job as job_mod, redo, redo_form, redo_seed
from jobs.medchron.state import RunState, state_path
from jobs.medchron.lane import MedchronLane
from jobs.stages import classify, condense, listing
from jobs.stages.base import StageRun
from jobs_testkit import make_pdf

OLD = "01M8TBR8000000000000000000"


def _fake_convert(pages: int):
    """A converter that 'renders' a document of ``pages`` pages (a real PDF)."""

    def convert(docx: Path, out_dir: Path) -> Path:
        pdf = out_dir / (docx.stem + ".pdf")
        pdf.write_bytes(make_pdf(["page"] * pages))
        return pdf

    return convert


def _redo_job(job_dir: Path) -> None:
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    body["redo_of"] = OLD
    (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))


# -- the job reads redo_of ---------------------------------------------------------


def test_the_job_reads_redo_of_only_as_a_job_id(job_dir: Path) -> None:
    assert job_mod.load(job_dir).redo_of is None
    _redo_job(job_dir)
    assert job_mod.load(job_dir).redo_of == OLD
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    body["redo_of"] = "../../etc"
    (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))
    assert job_mod.load(job_dir).redo_of is None


# -- an unseeded redo reads nothing -----------------------------------------------


def _sr(job_dir: Path, firm: Path, data_root: Path, seat: Any, log: list[str] | None = None) -> StageRun:
    job = job_mod.load(job_dir)
    lines = log if log is not None else []
    return StageRun(
        job=job,
        cfg=config_mod.load(str(firm)),
        unit=job.units[0],
        slug_dir=data_root / "example-matter",
        decided={},
        log=lines.append,
        seat_factory=lambda: seat,
    )


def test_an_unseeded_redo_is_refused_before_it_lists_the_matter(
    job_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    _redo_job(job_dir)

    def never() -> Any:
        raise AssertionError("an unseeded redo must not reach the firm's system")

    assert listing.run(_sr(job_dir, firm_config_path, data_root, None)) == listing.UNSEEDED_EXIT
    sr = _sr(job_dir, firm_config_path, data_root, None)
    sr.seat_factory = never  # type: ignore[misc]
    assert listing.run(sr) == listing.UNSEEDED_EXIT
    outcome, reason = dag.BY_NAME["list_matter"].exit_map[listing.UNSEEDED_EXIT]
    assert outcome == dag.REFUSED and "saved work" in reason


# -- the saved work: staged, seeded once, rebuilt from the merge on ------------------


def _delivered_work(root: Path, unit: str = "alpha") -> Path:
    """A delivered job's data/<slug>/ with every kind of file a redo meets."""
    src = root / "old" / "data" / "example"
    run, out = src / "runs" / unit, src / "out" / unit
    (run / "entry_read").mkdir(parents=True)
    out.mkdir(parents=True)
    (src / "extracted.jsonl").write_text('{"id": "d-1", "pages": 3}\n')
    (src / "text").mkdir()
    (src / "text" / "d-1.txt").write_text("page text")
    (src / "scanned_labels.json").write_text("{}")
    (src / "review-policy.json").write_text("{}")
    for name in ("clusters.md", "merged.md", "entries.md"):
        (run / name).write_text(f"{name}\n")
    (run / "entries_scoped_final.md").write_text(ENTRIES_BEFORE)
    (run / "entries_condensed.md").write_text(ENTRIES_AFTER)
    (run / "entry_read" / "N1.read1.json").write_text('{"hash": "h", "text": "ok"}')
    for name in (
        "usage-ledger.jsonl",
        "delivery.json",
        "entry_read.json",
        "tripwire-release.json",
        "review_repair.json",
    ):
        (run / name).write_text("{}")
    st = RunState.load_or_new(state_path(src.parent, "example", unit), slug="example", unit=unit)
    for name in [x.name for x in dag.stages()]:
        st.start(name, input_sha=None)
        st.finish(name, status="done", exit_code=0, dollars=12.5, pages=None)
    st.end("delivered", "every stage done")
    (out / "page_map.json").write_text(json.dumps(PAGE_MAP))
    (out / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf(["visit one", "visit two"]))
    (out / "auditpages").mkdir()
    (out / "auditpages" / "p1.png").write_bytes(b"png")
    return src


PAGE_MAP = [{"exhibit": 1, "title": "Clinic", "files": [{"id": "d-1", "start_page": 1}], "total_pages": 2}]
ENTRIES_BEFORE = (
    "01/02/2026\nPhysical therapy visit\nLong routine text one. [Exhibit 1 p. 1]\n\n"
    "01/09/2026\nPhysical therapy visit\nLong routine text two. [Exhibit 1 p. 2]"
)
ENTRIES_AFTER = (
    "01/02/2026\nPhysical therapy visit\nShort one. [Exhibit 1 p. 1]\n\n"
    "01/09/2026\nPhysical therapy visit\nShort two. [Exhibit 1 p. 2]"
)


def test_staging_keeps_the_work_and_never_the_old_spend_delivery_or_reviews(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    dest = tmp_path / "run" / redo_seed.SEED_DIR / OLD
    got = redo_seed.stage(src, dest, ["alpha"])
    run = dest / "runs" / "alpha"
    for kept in ("extracted.jsonl", "text/d-1.txt", "scanned_labels.json"):
        assert (dest / kept).is_file(), kept
    for kept in ("clusters.md", "merged.md", "entries.md", "state.json", "entry_read/N1.read1.json"):
        assert (run / kept).is_file(), kept
    assert not (dest / "out").exists() and not (dest / "review-policy.json").exists()
    for gone in (
        "usage-ledger.jsonl",
        "delivery.json",
        "entry_read.json",
        "tripwire-release.json",
        "review_repair.json",
    ):
        assert not (run / gone).exists(), gone
    prior = run / redo_seed.PRIOR
    assert (prior / "entries_condensed.md").read_text() == ENTRIES_AFTER
    assert json.loads((prior / "exhibit_pages.json").read_text())["1"]
    assert got["units"] == ["alpha"]
    with pytest.raises(redo_seed.SeedMissing):
        redo_seed.stage(src, dest, ["beta"])


def test_the_seed_reopens_every_stage_from_the_merge_on_once(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    staged = redo_seed.staging(tmp_path / "run", OLD)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "new" / "data" / "example"
    reopen = [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)]
    assert redo_seed.seed(staged, slug, ["alpha"], reopen) is True
    st = RunState.load_or_new(state_path(slug.parent, "example", "alpha"), slug="example", unit="alpha")
    before = [x.name for x in dag.stages()][: [x.name for x in dag.stages()].index("merge")]
    assert all(st.is_done(n) for n in before) and "download" in before and "map" in before
    assert not any(st.is_done(n) for n in reopen) and {"merge", "group", "render", "upload"} <= set(reopen)
    assert st.outcome is None and st.dollars() == 0.0
    assert not staged.exists() and (slug / redo_seed.MARKER).is_file()
    # A resume keeps its own state: the seed is never laid down twice.
    st.finish("merge", status="done", exit_code=0, dollars=1.0, pages=None)
    assert redo_seed.seed(staged, slug, ["alpha"], reopen) is False
    st2 = RunState.load_or_new(state_path(slug.parent, "example", "alpha"), slug="example", unit="alpha")
    assert st2.is_done("merge")


def test_the_lane_seeds_a_redo_when_it_writes_the_job(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    d = MedchronLane.__new__(MedchronLane)
    d.run_dir = tmp_path / "run"
    redo_seed.stage(src, redo_seed.staging(d.run_dir, OLD), ["alpha"])
    slug = tmp_path / "jobs" / "J1" / "data" / "example"
    d._seed_redo({"redo_of": OLD, "units": [{"unit": "alpha"}]}, slug)
    assert (slug / redo_seed.MARKER).is_file() and (slug / "runs" / "alpha" / "clusters.md").is_file()
    # Nothing staged: logged, and the job's own first stage refuses it.
    d._seed_redo({"redo_of": "01M8TBR8000000000000000001", "units": [{"unit": "alpha"}]}, tmp_path / "other")
    assert not (tmp_path / "other" / redo_seed.MARKER).exists()


# -- the delivered labels stand only on the same pages --------------------------------


def _seeded(tmp_path: Path) -> Path:
    src = _delivered_work(tmp_path)
    staged = redo_seed.staging(tmp_path / "run", OLD)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "new" / "data" / "example"
    redo_seed.seed(staged, slug, ["alpha"], [x.name for x in dag.stages_from("merge")])
    out = slug / "out" / "alpha"
    out.mkdir(parents=True)
    (out / "page_map.json").write_text(json.dumps(PAGE_MAP))
    return slug


def test_the_labels_stand_when_the_rebuilt_exhibits_hold_the_same_pages(tmp_path: Path) -> None:
    slug = _seeded(tmp_path)
    (slug / "out" / "alpha" / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf(["visit one", "visit two"]))
    assert redo_seed.pages_match(slug, "alpha")
    sr = SimpleNamespace(slug_dir=slug, unit=SimpleNamespace(unit="alpha"), log=lambda _m: None)
    assert classify._redo_keeps_labels(sr, slug / "scanned_labels.json")  # type: ignore[arg-type]
    assert (slug / "runs" / "alpha" / "entry_read" / "N1.read1.json").is_file()


def test_other_pages_classify_again_and_set_the_saved_answers_aside(tmp_path: Path) -> None:
    slug = _seeded(tmp_path)
    (slug / "out" / "alpha" / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf(["visit two", "visit one"]))
    assert not redo_seed.pages_match(slug, "alpha")
    sr = SimpleNamespace(slug_dir=slug, unit=SimpleNamespace(unit="alpha"), log=lambda _m: None)
    assert not classify._redo_keeps_labels(sr, slug / "scanned_labels.json")  # type: ignore[arg-type]
    assert not (slug / "runs" / "alpha" / "entry_read").exists()
    assert (slug / "runs" / "alpha" / redo_seed.PRIOR / "entry_read_set_aside" / "N1.read1.json").is_file()


# -- condense reuses an unchanged entry's short form ----------------------------------


class _Doorway:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def call(self, _stage: str, **kw: Any) -> Any:
        text = kw["messages"][0]["content"]
        self.sent.append(text)
        lines = text.splitlines()
        return SimpleNamespace(text="\n".join([lines[0], lines[1], "Brief. [Exhibit 1 p. 9]"]))


def test_condense_sends_only_an_entry_the_merge_changed(tmp_path: Path, firm_config_path: Path) -> None:
    slug = _seeded(tmp_path)
    filler = " word" * 100
    long_before = ENTRIES_BEFORE.replace("text one.", "text one." + filler).replace("text two.", "text two." + filler)
    prior = slug / "runs" / "alpha" / redo_seed.PRIOR
    (prior / "entries_scoped_final.md").write_text(long_before)
    changed = long_before.replace("text two.", "text two, changed by the merge.")
    door = _Doorway()
    sr = SimpleNamespace(
        slug_dir=slug,
        unit=SimpleNamespace(unit="alpha"),
        job=SimpleNamespace(redo_of=OLD),
        cfg=config_mod.load(str(firm_config_path)),
        doorway=door,
        log=lambda _m: None,
    )
    body, stats = condense.condense(sr, changed, "2026-01-01", pause=0)  # type: ignore[arg-type]
    assert stats["reused"] == 1 and len(door.sent) == 1 and "changed by the merge" in door.sent[0]
    assert "Short one. [Exhibit 1 p. 1]" in body
    # Not a redo: nothing is reused.
    sr.job = SimpleNamespace(redo_of=None)
    door.sent.clear()
    condense.condense(sr, changed, "2026-01-01", pause=0)  # type: ignore[arg-type]
    assert len(door.sent) == 2


# -- pages, measured on rendered pages --------------------------------------------


def test_pages_are_counted_on_the_rendered_pdf(tmp_path: Path) -> None:
    docx = tmp_path / "Alpha - Medical Chronology 09-01-26.docx"
    docx.write_bytes(b"docx")
    assert redo.measure(docx, convert=_fake_convert(7)) == 7
    rd = tmp_path / "run"
    rd.mkdir()
    assert redo.record(rd, docx, convert=_fake_convert(5)) == 5
    assert redo.recorded(rd) == 5


def test_a_document_that_cannot_be_rendered_is_unmeasured_never_zero(tmp_path: Path) -> None:
    from jobs.drafting import page_limits

    docx = tmp_path / "a.docx"
    docx.write_bytes(b"docx")

    def broken(_docx: Path, _out: Path) -> Path:
        raise page_limits.Unmeasured("no PDF converter (LibreOffice) on this machine")

    with pytest.raises(redo.Unmeasured, match="LibreOffice"):
        redo.measure(docx, convert=broken)
    with pytest.raises(redo.Unmeasured, match="no document"):
        redo.measure(tmp_path / "missing.docx", convert=_fake_convert(1))
    assert redo.recorded(tmp_path) is None


def test_render_stops_a_redo_whose_pages_cannot_be_measured() -> None:
    outcome, reason = dag.BY_NAME["render"].exit_map[redo.UNMEASURED_EXIT]
    assert outcome == dag.FAILED and reason.startswith("render_unmeasured: ") and "nothing was filed" in reason


# -- "each visit is written once" is true only when the merge recorded it ----------


def test_the_merge_records_that_the_collapse_ran(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs.stages import merge

    run = tmp_path / "runs" / "alpha"
    run.mkdir(parents=True)

    def fake(sr: Any) -> int:
        (run / "merge_route.json").write_text(json.dumps({"clusters": 5, "code": [1, 2, 3], "routed": [{}, {}]}))
        return 0

    monkeypatch.setattr(merge, "run", fake)
    sr = SimpleNamespace(slug_dir=tmp_path, unit=SimpleNamespace(unit="alpha"))
    assert dag.BY_NAME["merge"].runner is redo.merge_recorded
    assert redo.merge_recorded(sr) == 0
    assert redo.collapse(run) == {"visits": 5, "in_code": 3, "by_model": 2}
    monkeypatch.setattr(merge, "run", lambda _sr: 3)
    (run / redo.COLLAPSE_FILE).unlink()
    assert redo.merge_recorded(sr) == 3 and redo.collapse(run) is None


def test_render_holds_a_redo_whose_merge_left_no_collapse_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobs.stages import render

    run = tmp_path / "runs" / "alpha"
    run.mkdir(parents=True)
    (run / "final-chronology.md").write_text("x")
    monkeypatch.setattr(render, "render_text", lambda *a, **k: 0)
    monkeypatch.setattr(render, "chronology_name", lambda _sr: "c.docx")
    monkeypatch.setattr(redo, "record", lambda rd, dst: 9)
    sr = SimpleNamespace(
        slug_dir=tmp_path,
        unit=SimpleNamespace(unit="alpha"),
        job=SimpleNamespace(redo_of=OLD, incident_date="2026-01-01"),
        cfg=None,
        log=lambda _m: None,
    )
    assert render.run(sr) == redo.NO_COLLAPSE_EXIT  # type: ignore[arg-type]
    outcome, reason = dag.BY_NAME["render"].exit_map[redo.NO_COLLAPSE_EXIT]
    assert outcome == dag.HELD and reason.startswith("redo_no_collapse: ")
    (run / redo.COLLAPSE_FILE).write_text(json.dumps({"visits": 1, "in_code": 1, "by_model": 0}))
    assert render.run(sr) == 0  # type: ignore[arg-type]
    sr.job.redo_of = None
    (run / redo.COLLAPSE_FILE).unlink()
    assert render.run(sr) == 0  # type: ignore[arg-type]  # not a redo: no record needed


# -- the delivered row carries both counts -----------------------------------------


def _lane_with(tmp_path: Path, env: dict[str, Any], pages_after: int | None) -> tuple[MedchronLane, Path]:
    d = MedchronLane.__new__(MedchronLane)
    jd = tmp_path / "jobs" / "J1"
    run = jd / "data" / "example" / "runs" / "alpha"
    run.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps(env))
    if pages_after is not None:
        (run / redo.PAGES_FILE).write_text(json.dumps({"pages": pages_after}))
    d.job_dir = lambda _j: jd  # type: ignore[method-assign]
    d.customer_slug = "example"
    return d, jd


def test_a_redos_delivered_row_carries_both_counts(tmp_path: Path) -> None:
    env = {"units": [{"unit": "alpha"}], "redo_of": OLD, "redo_pages_before": 41}
    d, _ = _lane_with(tmp_path, env, 19)
    fields: dict[str, Any] = {"delivery": {"files": []}}
    d._redo_fields("J1", fields)
    assert fields["delivery"]["redo"] == {"of": OLD, "pages_before": 41, "pages_after": 19, "admin_pages": "include"}
    (tmp_path / "jobs" / "J1" / "data" / "example" / "runs" / "alpha" / redo.COLLAPSE_FILE).write_text(
        json.dumps({"visits": 4, "in_code": 4, "by_model": 0})
    )
    d._redo_fields("J1", fields)
    assert fields["delivery"]["redo"]["collapse"] == {"visits": 4, "in_code": 4, "by_model": 0}


def test_an_ordinary_delivery_carries_no_redo_block(tmp_path: Path) -> None:
    d, _ = _lane_with(tmp_path, {"units": [{"unit": "alpha"}]}, None)
    fields: dict[str, Any] = {"delivery": {"files": []}}
    d._redo_fields("J1", fields)
    assert "redo" not in fields["delivery"]


def test_the_job_yaml_carries_redo_of_and_seeds_from_the_envelope() -> None:
    import inspect

    assert '"redo_of"' in inspect.getsource(MedchronLane._write_job)
    assert "_seed_redo" in inspect.getsource(MedchronLane._write_job)


# -- the root command -----------------------------------------------------------------


def _old_job(tmp_path: Path, *, env: dict[str, Any] | None = None) -> tuple[Any, Path]:
    jd = tmp_path / "jobs" / OLD
    out = jd / "data" / "example" / "out" / "alpha"
    out.mkdir(parents=True)
    docx = out / "Alpha Example - Medical Chronology 08-01-26.docx"
    docx.write_bytes(b"the delivered docx")
    (out / "Alpha Example - Billing Worksheet 08-01-26.docx").write_bytes(b"other")
    (jd / "data" / "example" / "runs" / "alpha").mkdir(parents=True)
    (jd / "data" / "example" / "runs" / "alpha" / "clusters.md").write_text("x")
    if env is not None:
        (jd / "envelope.json").write_text(json.dumps(env))
    return SimpleNamespace(job_dir=lambda j: tmp_path / "jobs" / j, customer_slug="example"), docx


def test_the_command_measures_the_old_document_and_asks_with_a_redo_block(tmp_path: Path) -> None:
    env = {
        "matter": {"id": "m-1", "number": "2099-EX-0001"},
        "units": [{"unit": "alpha"}],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "requested_by": "ignored@example.test",
        "request_ref": "ignored",
        "allowance_remaining_pages": 9,
    }
    d, docx = _old_job(tmp_path, env=env)
    req = redo_form.plan(d, OLD, by="Sam", source="new form", cap=150, convert=_fake_convert(41))
    assert req["action"] == "medchron_job_submit"
    assert req["redo"] == {
        "of": OLD,
        "by": "Sam",
        "why": "new form",
        "pages_before": 41,
        "old_sha256": hashlib.sha256(docx.read_bytes()).hexdigest(),
    }
    # Only the work; who asked and the thread come from the broker's own row.
    assert set(req["envelope"]) == {"matter", "units", "incident", "cap_usd"} and req["envelope"]["cap_usd"] == 150.0


def test_the_command_takes_saved_copies_once_the_old_dir_is_wiped(tmp_path: Path) -> None:
    d = SimpleNamespace(job_dir=lambda j: tmp_path / "jobs" / j, customer_slug="example")
    saved = tmp_path / "saved.docx"
    saved.write_bytes(b"saved copy")
    with pytest.raises(Refused, match="--old-docx"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=150, convert=_fake_convert(3))
    with pytest.raises(Refused, match="--saved-work"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=150, old_docx=str(saved), convert=_fake_convert(3))
    work = _delivered_work(tmp_path)
    req = redo_form.plan(
        d, OLD, by="Sam", source="x", cap=150, old_docx=str(saved), work=str(work), convert=_fake_convert(3)
    )
    assert req["envelope"] == {"cap_usd": 150.0} and req["redo"]["pages_before"] == 3
    assert req["work"] == {"source": str(work), "units": ["alpha"]}
    env = tmp_path / "env.json"
    env.write_text(json.dumps({"incident": {"date": "2026-01-15", "source": "administrator_request"}}))
    req = redo_form.plan(
        d,
        OLD,
        by="Sam",
        source="x",
        cap=150,
        old_docx=str(saved),
        envelope=str(env),
        work=str(work),
        convert=_fake_convert(3),
    )
    assert req["envelope"]["incident"]["date"] == "2026-01-15"


def test_the_command_refuses_before_anything_is_asked(tmp_path: Path) -> None:
    d, _ = _old_job(tmp_path)
    with pytest.raises(Refused, match="--by"):
        redo_form.plan(d, OLD, by=" ", source="x", cap=150, convert=_fake_convert(3))
    with pytest.raises(Refused, match="--cap"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=0, convert=_fake_convert(3))

    def broken(_docx: Path, _out: Path) -> Path:
        raise redo.Unmeasured("no converter")

    with pytest.raises(Refused, match="could not be measured"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=150, convert=broken)


def test_the_broker_not_queuing_is_a_refusal(tmp_path: Path) -> None:
    broker = SimpleNamespace(_request=lambda req: {"ok": True, "accepted": False, "reason": "not one"})
    with pytest.raises(Refused, match="not one"):
        redo_form.submit(SimpleNamespace(broker=broker), {"action": "medchron_job_submit"})
    sent: list[dict[str, Any]] = []
    ok = SimpleNamespace(_request=lambda req: sent.append(req) or {"ok": True, "accepted": True, "job_id": "J2"})
    assert redo_form.submit(SimpleNamespace(broker=ok), {"action": "a", "work": {"source": "/x"}})["job_id"] == "J2"
    assert sent == [{"action": "a"}]  # where root staged from is never the broker's


def test_the_dry_run_prices_the_rebuild_at_no_cost(tmp_path: Path, firm_config_path: Path) -> None:
    work = _delivered_work(tmp_path)
    run = work / "runs" / "alpha"
    clusters = (
        "## 01/02/2026 | Clinic\n\n01/02/2026\nClinic\nVisit. [Exhibit 1 p. 1]\n\n"
        "01/02/2026\nClinic\nVisit. [Exhibit 1 p. 1]\n"
    )
    (run / "clusters.md").write_text(clusters)
    est = redo_form.estimate(work, ["alpha", "beta"], config_mod.load(str(firm_config_path)))
    a = est["alpha"]
    assert a["visits"] == a["merged_in_code"] + a["merges_to_buy"]
    assert a["entries_changed"] == a["entry_reads_at_most"] >= a["merges_to_buy"]
    assert a["saved_entry_answers"] == 1
    assert est["beta"] == {"error": "no clusters.md saved"}
