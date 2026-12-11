"""SMD's redo of a delivered chronology in the current form: the runner's half
(2026-12-02, ``jobs/medchron/redo.py``, ``redo_seed.py``, ``redo_form.py``).
The redo rebuilds from the delivered job's saved work and re-runs only from the
merge on; an unseeded redo reads nothing; the delivered labels stand only when
the rebuilt exhibits hold the same pages and the same question was asked;
condense reuses nothing; both documents' pages are measured on rendered pages;
the root command fetches the filed chronology, proves it, measures it, stages
and asks the broker with a ``redo`` block, and its dry run prices the rebuild
at $0. Synthetic values."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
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


# -- the saved work: only what comes before the merge is seeded --------------------


def _delivered_work(root: Path, unit: str = "alpha") -> Path:
    """A delivered job's data/<slug>/ with every kind of file a redo meets:
    what the stages before the merge wrote, and what the merge and later
    stages wrote (which must never reach the redo's own directory)."""
    src = root / "old" / "data" / "example"
    run, out = src / "runs" / unit, src / "out" / unit
    (run / "entry_read").mkdir(parents=True)
    out.mkdir(parents=True)
    (src / "extracted.jsonl").write_text('{"id": "d-1", "pages": 3}\n')
    for rel, body in (("text/d-1.txt", "page text"), ("raw/f1.pdf", "pdf"), (f"units/{unit}.json", "{}")):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(body)
    (src / "scanned_labels.json").write_text("{}")
    (src / "review-policy.json").write_text("{}")
    (src / "drops.json").write_text("{}")  # recorded nothing (a recorded decision refuses the redo)
    for name in ("clusters.md", "merged.md", "entries.md", "map-001.md", "entries_final.md"):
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
        "exhibit_merges.json",
        "collapse.json",
    ):
        (run / name).write_text("{}")
    # A saved paid answer (visit_cut's index request) and visit_recut's cap.
    (run / "visit_answers").mkdir()
    (run / "visit_answers" / "index-0a1b.json").write_text("{}")
    (run / "visit_recut.json").write_text("{}")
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
    "01/02/2026\nPhysical therapy visit\nLong routine text one. (Exhibit 1 - p. 1)\n\n"
    "01/09/2026\nPhysical therapy visit\nLong routine text two. (Exhibit 1 - p. 2)"
)
ENTRIES_AFTER = (
    "01/02/2026\nPhysical therapy visit\nShort one. (Exhibit 1 - p. 1)\n\n"
    "01/09/2026\nPhysical therapy visit\nShort two. (Exhibit 1 - p. 2)"
)
TOKEN = f"{OLD}-0001"
SEEDED = {
    "extracted.jsonl",
    "text/d-1.txt",
    "raw/f1.pdf",
    "units/alpha.json",
    "runs/alpha/state.json",
    "runs/alpha/visit_answers/index-0a1b.json",
}


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_a_staged_redo_holds_exactly_the_allow_list_and_a_read_only_side_copy(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    dest = redo_seed.staging(tmp_path / "run", TOKEN)
    got = redo_seed.stage(src, dest, ["alpha"])
    assert _files(dest / "seed") == SEEDED
    assert got == {"files": len(SEEDED), "prior_files": got["prior_files"], "units": ["alpha"]}
    prior = dest / "prior"
    assert (prior / "runs" / "alpha" / "entries_condensed.md").read_text() == ENTRIES_AFTER
    assert (prior / "out" / "alpha" / "Exhibit 1 - Clinic.pdf").is_file() and (prior / "scanned_labels.json").is_file()
    with pytest.raises(PermissionError):
        (prior / "runs" / "alpha" / "merged.md").write_text("changed")
    # The matcher itself: a later stage's file is never on the list.
    for rel in ("runs/alpha/entries_scoped_final.md", "runs/alpha/exhibit_merges.json", "drops.json",
                "runs/alpha/tripwire-release.json", "runs/alpha/entry_read/N1.read1.json", "out/alpha/x.pdf",
                "runs/alpha/merged.md", "runs/alpha/collapse.json", "runs/alpha/sub/entries.md",
                "runs/alpha/map-001.md", "runs/alpha/chunk-0001.md", "runs/alpha/clusters.md",
                "runs/alpha/entries.md", "runs/alpha/visits.json", "runs/alpha/visit-packets/001.txt",
                "runs/alpha/visit_recut.json", "runs/alpha/map-03.md.retired", "runs/alpha/chunk-03.txt.retired",
                "runs/alpha/visit_check.json", "runs/alpha/visit_check/entries.md.orig"):  # fmt: skip
        assert not redo_seed.allowed(Path(rel)), rel
    # The visit stages' saved paid answers ride along: keyed by their request,
    # a redo asking the same request reads one and pays nothing.
    assert redo_seed.allowed(Path("runs/alpha/visit_answers/index-0a1b.json"))
    with pytest.raises(redo_seed.SeedMissing, match="already staged"):
        redo_seed.stage(src, dest, ["alpha"])
    with pytest.raises(redo_seed.SeedMissing):
        redo_seed.stage(src, redo_seed.staging(tmp_path / "run", f"{OLD}-0002"), ["beta"])
    with pytest.raises(redo_seed.SeedMissing):
        redo_seed.staging(tmp_path / "run", "../x")


def test_a_second_staging_never_touches_one_already_staged(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    first = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, first, ["alpha"])
    before = _files(first)
    second = redo_seed.staging(tmp_path / "run", f"{OLD}-0002")
    redo_seed.stage(src, second, ["alpha"])
    shutil.rmtree(second)  # the second run's refusal removes only its own
    assert _files(first) == before


def test_the_seed_reopens_every_stage_from_visit_cut_on_once(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "new" / "data" / "example"
    reopen = [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)]
    assert redo_seed.seed(staged, slug, ["alpha"], reopen) is True
    assert _files(slug) == SEEDED | {redo_seed.MARKER}
    assert (slug.parent / redo_seed.PRIOR / "runs" / "alpha" / "entries_scoped_final.md").is_file()
    st = RunState.load_or_new(state_path(slug.parent, "example", "alpha"), slug="example", unit="alpha")
    before = [x.name for x in dag.stages()][: [x.name for x in dag.stages()].index("visit_cut")]
    assert all(st.is_done(n) for n in before) and "download" in before and "build_units" in before
    assert not any(st.is_done(n) for n in reopen)
    assert {"visit_cut", "map", "merge", "visit_check", "group", "render", "upload"} <= set(reopen)
    assert st.outcome is None and st.dollars() == 0.0
    assert not staged.exists()
    # A resume keeps its own state: the seed is never laid down twice.
    st.finish("merge", status="done", exit_code=0, dollars=1.0, pages=None)
    assert redo_seed.seed(staged, slug, ["alpha"], reopen) is False
    st2 = RunState.load_or_new(state_path(slug.parent, "example", "alpha"), slug="example", unit="alpha")
    assert st2.is_done("merge")


def test_the_lane_seeds_a_redo_from_its_own_staging_when_it_writes_the_job(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    d = MedchronLane.__new__(MedchronLane)
    d.run_dir = tmp_path / "run"
    redo_seed.stage(src, redo_seed.staging(d.run_dir, TOKEN), ["alpha"])
    slug = tmp_path / "jobs" / "J1" / "data" / "example"
    d._seed_redo({"redo_of": OLD, "redo_staging": TOKEN, "units": [{"unit": "alpha"}]}, slug)
    assert (slug / redo_seed.MARKER).is_file() and (slug / "units" / "alpha.json").is_file()
    # Nothing staged under its token: logged, and the job's own first stage refuses it.
    d._seed_redo({"redo_of": OLD, "redo_staging": f"{OLD}-0009", "units": [{"unit": "alpha"}]}, tmp_path / "o")
    d._seed_redo({"redo_of": OLD, "units": [{"unit": "alpha"}]}, tmp_path / "p")
    assert not (tmp_path / "o" / redo_seed.MARKER).exists() and not (tmp_path / "p" / redo_seed.MARKER).exists()


def _seeded(tmp_path: Path) -> Path:
    src = _delivered_work(tmp_path)
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "new" / "data" / "example"
    redo_seed.seed(staged, slug, ["alpha"], [x.name for x in dag.stages_from("merge")])
    return slug


def _redo_sr(slug: Path, cfg: Any = None, **kw: Any) -> Any:
    job = SimpleNamespace(redo_of=OLD, incident_date="2026-01-01", injuries="neck", joint=False)
    return SimpleNamespace(
        slug_dir=slug, unit=SimpleNamespace(unit="alpha", client_name="Alpha Example", surname="Example"),
        job=job, cfg=cfg, log=lambda _m: None, **kw,
    )  # fmt: skip


# -- a scanned page keeps its label only where it is the same page -------------------


def test_a_scanned_page_keeps_the_delivered_label_by_the_page_itself(tmp_path: Path) -> None:
    from jobs.medchron import redo_reuse

    slug = _seeded(tmp_path)
    prior = slug.parent / redo_seed.PRIOR
    redo_seed._writable(prior)
    one, two = "visit one " * 8, "visit two " * 8  # enough text for a text signature
    (prior / "out" / "alpha" / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf([one, two]))
    labels = {"labels": {"Ex1p1": "ORDER", "Ex1p2": "RECORD"}, "controls_ok": True, "model": "m", "prompt": "p1"}
    (prior / "scanned_labels.json").write_text(json.dumps(labels))
    new = slug / "out" / "alpha"
    new.mkdir(parents=True)
    (new / "page_map.json").write_text(json.dumps(PAGE_MAP + [dict(PAGE_MAP[0], exhibit=2, title="Other")]))
    (new / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf([two, "a page the old job never saw " * 4]))
    (new / "Exhibit 2 - Other.pdf").write_bytes(make_pdf([one]))
    sr = _redo_sr(slug)
    paths = redo_reuse.exhibits(new)
    got = classify._reused_labels(sr, [(1, 1), (1, 2), (2, 1)], paths, "", ("m", "p1"))  # type: ignore[arg-type]
    # The label follows the page to its new exhibit; a new page is classified again.
    assert got == {"Ex1p1": "RECORD", "Ex2p1": "ORDER"}
    # Another model, or the same prompt name with other words, is another question.
    assert classify._reused_labels(sr, [(1, 1)], paths, "", ("m2", "p1")) == {}  # type: ignore[arg-type]
    assert classify._reused_labels(sr, [(1, 1)], paths, "", ("m", "p2")) == {}  # type: ignore[arg-type]
    unasked = {k: v for k, v in labels.items() if k not in ("model", "prompt")}
    (prior / "scanned_labels.json").write_text(json.dumps(unasked))  # a run that never recorded its question
    assert classify._reused_labels(sr, [(1, 1)], paths, "", ("m", "p1")) == {}  # type: ignore[arg-type]
    # A delivered run whose controls failed lends nothing.
    (prior / "scanned_labels.json").write_text(json.dumps(dict(labels, controls_ok=False)))
    assert classify._reused_labels(sr, [(1, 1)], paths, "", ("m", "p1")) == {}  # type: ignore[arg-type]
    sr.job.redo_of = None
    (prior / "scanned_labels.json").write_text(json.dumps(labels))
    assert classify._reused_labels(sr, [(1, 1)], paths, "", ("m", "p1")) == {}  # type: ignore[arg-type]


# -- condense reuses nothing: every short form is paid --------------------------------


class _Doorway:
    def __init__(self, answer: Any = None) -> None:
        self.sent: list[str] = []
        self.answer = answer

    def call(self, _stage: str, **kw: Any) -> Any:
        text = kw["messages"][0]["content"]
        self.sent.append(text)
        if self.answer is not None:
            return SimpleNamespace(text=self.answer(text), stop_reason="end_turn")
        lines = text.splitlines()
        return SimpleNamespace(text="\n".join([lines[0], lines[1], "Brief. (Exhibit 1 - p. 9)"]))


def test_condense_pays_for_every_entry_in_a_redo(tmp_path: Path, firm_config_path: Path) -> None:
    """The delivered short forms were made from the entries after the exhibit
    merge, a different body than the redo's: none is lent (2026-12-02)."""
    slug = _seeded(tmp_path)
    cfg = config_mod.load(str(firm_config_path))
    prior = slug.parent / redo_seed.PRIOR
    redo_seed._writable(prior)
    filler = " word" * 100
    long_before = ENTRIES_BEFORE.replace("text one.", "text one." + filler).replace("text two.", "text two." + filler)
    (prior / "runs" / "alpha" / "entries_final.md").write_text(long_before)
    door = _Doorway()
    sr = _redo_sr(slug, cfg, doorway=door)
    body, _stats = condense.condense(sr, long_before, "2026-01-01", pause=0)  # type: ignore[arg-type]
    assert len(door.sent) == 2 and "Short one." not in body


# -- the pre-incident filter reuses a verdict by the entry's text --------------------


PRE = (
    "06/02/2025\nExample Clinic\nAllergy follow-up. (Exhibit 1 - p. 1)\n\n"
    "07/09/2025\nExample Clinic\nNeck pain before the collision. (Exhibit 1 - p. 2)"
)


def test_the_filter_asks_again_about_every_visit_the_redo_wrote_anew(tmp_path: Path, firm_config_path: Path) -> None:
    """Keyed by the visit (date and provider key), model, prompt and injuries
    (docs/plans/chron-visit-once/plan.md, "Redo (#4315)"): a visit the redo's
    own merge only reworded is reused; in the visit-first form (``visits.json``)
    every entry of ``merged.md`` was written anew and is asked again."""
    from jobs.stages import scope

    slug = _seeded(tmp_path)
    cfg = config_mod.load(str(firm_config_path))
    prior = slug.parent / redo_seed.PRIOR
    redo_seed._writable(prior)
    run = prior / "runs" / "alpha"
    (run / "entries.md").write_text(PRE)
    (run / "merged.md").write_text("")
    (run / "preincident_triage.txt").write_text("1 | OMIT | unrelated allergy visit\n2 | MATERIAL | prior neck\n")
    _asked(cfg, run, entries=PRE, omitted=[("2025-06-02", "unrelated allergy visit")])
    door = _Doorway(answer=lambda _t: "1 | MATERIAL | recomposed visit, asked again")
    sr = _redo_sr(slug, cfg, doorway=door)
    reworded = PRE.replace("before the collision", "before the crash")
    d = slug / "runs" / "alpha"
    # Reworded by the redo's merge, not recomposed: the delivered verdict stands.
    got = scope._verdicts(sr, d, scope.split_entries(reworded))  # type: ignore[arg-type]
    assert got == {1: ("OMIT", "unrelated allergy visit"), 2: ("MATERIAL", "prior neck")} and door.sent == []
    # Written anew in the visit-first form: asked again, the other visit still reused.
    (d / "visits.json").write_text(json.dumps(DONE))
    (d / "merged.md").write_text(reworded.split("\n\n")[1])
    got = scope._verdicts(sr, d, scope.split_entries(reworded))  # type: ignore[arg-type]
    assert got == {1: ("OMIT", "unrelated allergy visit"), 2: ("MATERIAL", "recomposed visit, asked again")}
    assert len(door.sent) == 1 and "2025-07-09" in door.sent[0] and "2025-06-02" not in door.sent[0]
    assert "1 | OMIT |" in (d / "preincident_triage.txt").read_text()
    # Another provider on the same day is another visit: asked.
    door.sent.clear()
    (d / "merged.md").unlink()
    other = PRE.replace("06/02/2025\nExample Clinic\n", "06/02/2025\nOther Clinic | Allergy\n")
    scope._verdicts(sr, d, scope.split_entries(other))  # type: ignore[arg-type]
    assert len(door.sent) == 1 and "2025-06-02" in door.sent[0]


def _asked(cfg: Any, run: Path, *, entries: str, omitted: list[tuple[str, str]], prompt: str | None = None) -> None:
    """What the delivered filter recorded: its question, and what it kept and left out."""
    from jobs import llm
    from jobs.medchron import prompts, redo_reuse
    from jobs.stages import scope

    sha = prompt or redo_reuse.prompt_sha(prompts.load("filter-system", cfg))
    q = {"model": llm.model_for(cfg, "judgment"), "prompt": sha, "injuries": "neck"}
    (run / redo_reuse.FILTER_QUESTION).write_text(json.dumps(q))
    left = {d for d, _ in omitted}
    kept = [e for e in scope.split_entries(entries) if e["iso"] not in left]
    (run / "entries_scoped.md").write_text("\n\n".join(e["text"] for e in kept))
    (run / "omitted_preincident.json").write_text(json.dumps([{"date": d, "reason": r} for d, r in omitted]))


def test_the_filter_lends_nothing_asked_with_other_words_or_rebuilt_otherwise(
    tmp_path: Path, firm_config_path: Path
) -> None:
    """W3: the key carries the prompt's words, not its name. W5: verdicts given
    by position stand only when they rebuild the delivered job's own kept and
    omitted entries."""
    from jobs.stages import scope

    slug = _seeded(tmp_path)
    cfg = config_mod.load(str(firm_config_path))
    prior = slug.parent / redo_seed.PRIOR
    redo_seed._writable(prior)
    run = prior / "runs" / "alpha"
    (run / "entries.md").write_text(PRE)
    (run / "merged.md").write_text("")
    (run / "preincident_triage.txt").write_text("1 | OMIT | unrelated allergy visit\n2 | MATERIAL | prior neck\n")
    d = slug / "runs" / "alpha"

    def asked_twice() -> int:
        door = _Doorway(answer=lambda _t: "1 | MATERIAL | asked\n2 | MATERIAL | asked")
        scope._verdicts(_redo_sr(slug, cfg, doorway=door), d, scope.split_entries(PRE))  # type: ignore[arg-type]
        return sum("2025-06-02" in t for t in door.sent)  # the entry the delivered job decided

    _asked(cfg, run, entries=PRE, omitted=[("2025-06-02", "unrelated allergy visit")])
    assert asked_twice() == 0  # the same question, rebuilt as delivered: lent
    _asked(cfg, run, entries=PRE, omitted=[("2025-06-02", "unrelated allergy visit")], prompt="0" * 64)
    assert asked_twice() == 1  # the prompt's words changed: every entry asked
    # Same question, but the delivered job left out another entry than the verdicts say.
    _asked(cfg, run, entries=PRE, omitted=[("2025-07-09", "unrelated allergy visit")])
    assert asked_twice() == 1
    (run / "omitted_preincident.json").unlink()  # nothing to prove the numbering against
    assert asked_twice() == 1
    _asked(cfg, run, entries=PRE, omitted=[("2025-06-02", "unrelated allergy visit")])
    (run / "filter-question.json").unlink()  # a delivered job that recorded no question
    assert asked_twice() == 1


# -- the entry audit reuses an answer to the same request about the same pages ------


def test_the_entry_audit_reuses_an_answer_only_about_the_same_pages(tmp_path: Path) -> None:
    from jobs.medchron import redo_reuse
    from jobs.stages import entry_audit_io as IO

    slug = _seeded(tmp_path)
    prior = slug.parent / redo_seed.PRIOR
    redo_seed._writable(prior)
    page = "a clinic note with enough words to sign " * 3
    (prior / "out" / "alpha" / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf([page, "other page " * 9]))
    content = [
        {"type": "text", "text": "Exhibit 1 p. 1"},
        {"type": "image", "source": {}},
        {"type": "text", "text": "Q"},
    ]
    h = IO.request_hash("m", "sys", content)
    (prior / "runs" / "alpha" / "entry_read" / "N1.read1.json").write_text(
        json.dumps({"hash": h, "text": "the old answer", "stop_reason": "end_turn", "model": "m"})
    )
    new = slug / "out" / "alpha"
    new.mkdir(parents=True)
    (new / "page_map.json").write_text(json.dumps(PAGE_MAP))
    (new / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf([page, "other page " * 9]))
    door = _Doorway(answer=lambda _t: "a paid answer")
    sr = _redo_sr(slug, doorway=door)
    d = slug / "runs" / "alpha" / "entry_read"
    ask = IO.Asker(sr, "m", d, False, prior=redo_reuse.PriorAnswers(sr))  # type: ignore[arg-type]
    assert IO.serial(content)[1] == {"type": "image", "exhibit": 1, "page": 1}
    assert ask.ask("N1", "read1", "sys", content) == ("the old answer", "end_turn")
    assert ask.reused == 1 and ask.calls == 0 and door.sent == [] and (d / "N1.read1.json").is_file()
    # The same label on another page is a new question: it is paid.
    (d / "N1.read1.json").unlink()
    (new / "Exhibit 1 - Clinic.pdf").write_bytes(make_pdf(["a different first page " * 4, "other page " * 9]))
    redo_reuse._sigs.cache_clear()
    ask = IO.Asker(sr, "m", d, False, prior=redo_reuse.PriorAnswers(sr))  # type: ignore[arg-type]
    assert ask.ask("N1", "read1", "sys", content)[0] == "a paid answer" and ask.calls == 1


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


# -- "each visit is written once" is true only when visit_cut and visit_check recorded it --


COUNTS = {"visits": 9, "packets": 9, "residual_windows": 1, "set_aside_pages": 4, "residual_pages": 3}
DONE = {"form": "visit_first", "counts": COUNTS, "packets": [], "check": {"checked": 9, "held_visits": 0}}


def _render_sr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, newer: str = "none", after: int = 30, before: int | None = 40
) -> tuple[Any, Path]:
    from jobs.stages import render

    run = tmp_path / "runs" / "alpha"
    run.mkdir(parents=True, exist_ok=True)
    (run / "final-chronology.md").write_text("x")
    monkeypatch.setattr(render, "render_text", lambda *a, **k: 0)
    monkeypatch.setattr(render, "chronology_name", lambda _sr: "c.docx")
    monkeypatch.setattr(redo, "record", lambda rd, dst, firm_form=None: after)
    sr = SimpleNamespace(
        slug_dir=tmp_path,
        unit=SimpleNamespace(unit="alpha"),
        job=SimpleNamespace(redo_of=OLD, incident_date="2026-01-01", redo_newer=newer, redo_pages_before=before),
        cfg=SimpleNamespace(admin_pages="omit"),
        log=lambda _m: None,
    )
    return sr, run


@pytest.mark.parametrize(
    "rec",
    [
        None,  # no record
        {**DONE, "form": "each_writeup"},
        {**DONE, "counts": {**COUNTS, "visits": 0}},  # no visit cut
        {**DONE, "counts": {**COUNTS, "visits": "9"}},  # a count not on record
        {k: v for k, v in DONE.items() if k != "check"},  # visit_check never finished
        {k: v for k, v in DONE.items() if k != "packets"},  # unreadable as a cut
    ],
)
def test_render_holds_a_redo_whose_visits_record_does_not_show_each_visit_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rec: Any
) -> None:
    from jobs.stages import render

    sr, run = _render_sr(tmp_path, monkeypatch)
    if rec is not None:
        (run / redo.VISITS_FILE).write_text(json.dumps(rec))
    assert render.run(sr) == redo.NO_COLLAPSE_EXIT  # type: ignore[arg-type]
    outcome, reason = dag.BY_NAME["render"].exit_map[redo.NO_COLLAPSE_EXIT]
    assert outcome == dag.HELD and reason.startswith("redo_no_collapse: ") and "nothing was filed" in reason
    sr.job.redo_of = None
    assert render.run(sr) == 0  # type: ignore[arg-type]  # not a redo: no record needed


@pytest.mark.parametrize("held", [False, True])
def test_render_holds_a_redo_whose_map_held_a_visit_packet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: bool
) -> None:
    """Render's backstop (2026-12-03): the reply says each visit is written
    once, so a visit packet whose answer the map held (``visit_holds.json``)
    holds the redo; ``map`` and ``visit_check`` stop such a redo first."""
    from jobs.stages import render

    sr, run = _render_sr(tmp_path, monkeypatch)
    (run / redo.VISITS_FILE).write_text(json.dumps(DONE))
    if held:
        (run / "visit_holds.json").write_text("[]")
    assert render.run(sr) == (redo.NO_COLLAPSE_EXIT if held else 0)  # type: ignore[arg-type]


@pytest.mark.parametrize(("before", "after", "code"), [(40, 34, 0), (40, 35, 3), (40, 40, 3), (None, 10, 3)])
def test_render_holds_a_redo_whose_pages_did_not_fall_under_85_percent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: int | None, after: int, code: int
) -> None:
    from jobs.stages import render

    sr, run = _render_sr(tmp_path, monkeypatch, after=after, before=before)
    (run / redo.VISITS_FILE).write_text(json.dumps(DONE))
    assert render.run(sr) == code  # type: ignore[arg-type]
    assert code in (0, redo.NO_COLLAPSE_EXIT)


def test_render_holds_a_redo_when_the_firm_has_a_newer_chronology(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobs.stages import render

    sr, run = _render_sr(tmp_path, monkeypatch, newer="01M8TBR8000000000000000009")
    (run / redo.VISITS_FILE).write_text(json.dumps(DONE))
    assert render.run(sr) == redo.NOT_NEWEST_EXIT  # type: ignore[arg-type]
    outcome, reason = dag.BY_NAME["render"].exit_map[redo.NOT_NEWEST_EXIT]
    assert outcome == dag.HELD and reason.startswith("redo_refused:not_newest: ") and "nothing was filed" in reason
    sr.job.redo_newer = "unknown"  # could not be read is never "none newer"
    assert render.run(sr) == redo.NOT_NEWEST_EXIT  # type: ignore[arg-type]
    sr.job.redo_newer = "none"
    assert render.run(sr) == 0  # type: ignore[arg-type]


def test_the_job_carries_the_delivered_pages_from_the_envelope(job_dir: Path) -> None:
    import inspect

    assert '"redo_pages_before"' in inspect.getsource(MedchronLane._write_job)
    assert job_mod.load(job_dir).redo_pages_before is None
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    body["redo_pages_before"] = 41
    (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))
    assert job_mod.load(job_dir).redo_pages_before == 41


def test_the_job_reads_redo_newer_as_none_a_job_id_or_unknown(job_dir: Path) -> None:
    body = yaml.safe_load((job_dir / "job.yaml").read_text())
    for raw, want in (("none", "none"), (OLD, OLD), ("../x", "unknown"), (None, "unknown")):
        body["redo_newer"] = raw
        (job_dir / "job.yaml").write_text(yaml.safe_dump(body, sort_keys=False))
        assert job_mod.load(job_dir).redo_newer == want


def test_the_lane_asks_the_broker_whether_a_newer_chronology_was_delivered() -> None:
    d = MedchronLane.__new__(MedchronLane)
    d.broker = SimpleNamespace(status=lambda _j: {"redo_newer": None})
    assert d._redo_newer("J2") == "none"
    d.broker = SimpleNamespace(status=lambda _j: {"redo_newer": "01M8TBR8000000000000000009"})
    assert d._redo_newer("J2") == "01M8TBR8000000000000000009"
    d.broker = SimpleNamespace(status=lambda _j: {})
    assert d._redo_newer("J2") == "unknown"

    def down(_j: str) -> Any:
        raise OSError("broker down")

    d.broker = SimpleNamespace(status=down)
    assert d._redo_newer("J2") == "unknown"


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
    run = tmp_path / "jobs" / "J1" / "data" / "example" / "runs" / "alpha"
    # The record's counts ride the row; nothing else of the record does.
    rec = {**DONE, "counts": {**COUNTS, "pages_per_visit_max": 12}, "visits": [{"vid": "v1"}]}
    (run / redo.VISITS_FILE).write_text(json.dumps(rec))
    d._redo_fields("J1", fields)
    assert fields["delivery"]["redo"]["visits"] == COUNTS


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


FILED = b"the delivered docx, as filed"
CITED = "a" * 64


def _base(**kw: Any) -> dict[str, Any]:
    """The broker's record of what the delivered job filed (``medchron_redo.base``)."""
    b = {
        "matter_id": "m-1",
        "client_keys": ["alpha example"],
        "document_ids": ["f1"],
        "file_id": "doc-9",
        "sha256": hashlib.sha256(FILED).hexdigest(),
        "name": "Alpha Example - Medical Chronology 08-01-26.docx",
        "hand_delivered": False,
        "cited_sources": {"alpha": {"f1": CITED}},
    }
    return {**b, **kw}


def _redo_d(tmp_path: Path, base: dict[str, Any] | None = None, state: str = "delivered") -> Any:
    def request(r: dict[str, Any]) -> dict[str, Any]:
        if r.get("redo_base"):
            return {"ok": True, "job": {"id": OLD, "state": state, "redo_base": _base() if base is None else base}}
        return {"ok": True, "jobs": []}

    return SimpleNamespace(
        job_dir=lambda j: tmp_path / "jobs" / j, customer_slug="example", broker=SimpleNamespace(_request=request)
    )


def _own_work(data: Path, sha: str = CITED, ids: tuple[str, ...] = ("f1",)) -> None:
    """What the delivered job wrote about itself: its clients and what it pulled."""
    (data / "units.json").write_text(json.dumps({"alpha": {"surname": "Example"}}))
    (data / "raw_manifest.jsonl").write_text(
        "".join(json.dumps({"id": i, "ok": True, "sha256": sha}) + "\n" for i in ids)
    )


@pytest.fixture
def filed(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The matter's copy of the delivered chronology, read by drafting's fetch."""
    from jobs.drafting.revise import fetch_filed

    got: dict[str, Any] = {"bytes": FILED, "calls": []}

    def fetch(_seat: Any, matter: str, fid: str, dest: Path, _name: str) -> None:
        got["calls"].append((matter, fid))
        dest.write_bytes(got["bytes"])

    monkeypatch.setattr(fetch_filed, "fetch", fetch)
    return got


SEAT = lambda: object()  # noqa: E731 - the fake seat the fetch never uses


def _old_job(tmp_path: Path, *, env: dict[str, Any] | None = None) -> Any:
    data = tmp_path / "jobs" / OLD / "data" / "example"
    (data / "runs" / "alpha").mkdir(parents=True)
    (data / "runs" / "alpha" / "clusters.md").write_text("x")
    _own_work(data)
    if env is not None:
        (tmp_path / "jobs" / OLD / "envelope.json").write_text(json.dumps(env))
    return _redo_d(tmp_path)


def test_the_command_measures_the_filed_chronology_and_asks_with_a_redo_block(
    tmp_path: Path, filed: dict[str, Any]
) -> None:
    env = {
        "matter": {"id": "m-1", "number": "2099-EX-0001"},
        "units": [{"unit": "alpha"}],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "requested_by": "ignored@example.test",
        "request_ref": "ignored",
        "allowance_remaining_pages": 9,
    }
    d = _old_job(tmp_path, env=env)
    req = redo_form.plan(d, OLD, by="Sam", source="new form", cap=150, convert=_fake_convert(41), seat_factory=SEAT)
    assert req["action"] == "medchron_job_submit"
    assert req["redo"] == {
        "of": OLD,
        "by": "Sam",
        "why": "new form",
        "pages_before": 41,
        "old_sha256": hashlib.sha256(FILED).hexdigest(),
        "staging": req["redo"]["staging"],
    }
    # The base is the matter's own copy, by the file id the delivery recorded.
    assert filed["calls"] == [("m-1", "doc-9")]
    # A fresh token each run, never the old job's id: no run touches another's staging.
    assert req["redo"]["staging"].startswith(OLD + "-") and redo_seed.staging(Path("/r"), req["redo"]["staging"])
    again = redo_form.plan(d, OLD, by="Sam", source="new form", cap=150, convert=_fake_convert(41), seat_factory=SEAT)
    assert again["redo"]["staging"] != req["redo"]["staging"]
    # Only the work; who asked and the thread come from the broker's own row.
    assert set(req["envelope"]) == {"matter", "units", "incident", "cap_usd"} and req["envelope"]["cap_usd"] == 150.0


def test_the_command_takes_saved_copies_once_the_old_dir_is_wiped(tmp_path: Path, filed: dict[str, Any]) -> None:
    d = _redo_d(tmp_path)
    with pytest.raises(Refused, match="--saved-work"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=150, convert=_fake_convert(3), seat_factory=SEAT)
    work = _delivered_work(tmp_path)
    _own_work(work)
    req = redo_form.plan(
        d, OLD, by="Sam", source="x", cap=150, work=str(work), convert=_fake_convert(3), seat_factory=SEAT
    )
    assert req["envelope"] == {"cap_usd": 150.0} and req["redo"]["pages_before"] == 3
    assert req["work"] == {"source": str(work), "units": ["alpha"]}
    env = tmp_path / "env.json"
    env.write_text(json.dumps({"incident": {"date": "2026-01-15", "source": "administrator_request"}}))
    req = redo_form.plan(
        d, OLD, by="Sam", source="x", cap=150, envelope=str(env), work=str(work), convert=_fake_convert(3),
        seat_factory=SEAT,
    )  # fmt: skip
    assert req["envelope"]["incident"]["date"] == "2026-01-15"


def test_the_command_refuses_before_anything_is_asked(tmp_path: Path, filed: dict[str, Any]) -> None:
    d = _old_job(tmp_path)
    with pytest.raises(Refused, match="--by"):
        redo_form.plan(d, OLD, by=" ", source="x", cap=150, convert=_fake_convert(3), seat_factory=SEAT)
    with pytest.raises(Refused, match="--cap"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=0, convert=_fake_convert(3), seat_factory=SEAT)

    def broken(_docx: Path, _out: Path) -> Path:
        raise redo.Unmeasured("no converter")

    with pytest.raises(Refused, match="could not be measured"):
        redo_form.plan(d, OLD, by="Sam", source="x", cap=150, convert=broken, seat_factory=SEAT)


def test_the_broker_not_queuing_is_a_refusal(tmp_path: Path) -> None:
    broker = SimpleNamespace(_request=lambda req: {"ok": True, "accepted": False, "reason": "not one"})
    with pytest.raises(Refused, match="not one"):
        redo_form.submit(SimpleNamespace(broker=broker), {"action": "medchron_job_submit"})
    sent: list[dict[str, Any]] = []
    ok = SimpleNamespace(_request=lambda req: sent.append(req) or {"ok": True, "accepted": True, "job_id": "J2"})
    assert redo_form.submit(SimpleNamespace(broker=ok), {"action": "a", "work": {"source": "/x"}})["job_id"] == "J2"
    assert sent == [{"action": "a"}]  # where root staged from is never the broker's


def test_the_command_refuses_a_second_redo_before_it_stages_anything(tmp_path: Path) -> None:
    rows = [{"id": "J2", "redo_of": OLD, "state": "running"}, {"id": "J1", "redo_of": None, "state": "delivered"}]
    d = SimpleNamespace(broker=SimpleNamespace(_request=lambda _r: {"ok": True, "jobs": rows}))
    assert redo_form.in_flight(d, OLD) == "J2"
    rows[0]["state"] = "held"
    assert redo_form.in_flight(d, OLD) == "J2"
    # A failed redo is the broker's to judge (its handled marks), never the runner's.
    rows[0]["state"] = "failed"
    assert redo_form.in_flight(d, OLD) is None


def test_the_dry_run_counts_with_the_keys_the_run_reuses_answers_by(tmp_path: Path, firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    work = _delivered_work(tmp_path)
    run = work / "runs" / "alpha"
    clusters = (
        "## 01/02/2026 | Clinic\n\n01/02/2026\nClinic\nVisit. (Exhibit 1 - p. 1)\n\n"
        "01/02/2026\nClinic\nVisit. (Exhibit 1 - p. 1)\n"
    )
    (run / "clusters.md").write_text(clusters)
    (run / "entries.md").write_text(PRE)
    (run / "merged.md").write_text("")
    (run / "preincident_triage.txt").write_text("1 | OMIT | unrelated allergy visit\n")
    _asked(cfg, run, entries=PRE, omitted=[("2025-06-02", "unrelated allergy visit")])
    env = {"incident": {"date": "2026-01-01"}, "injuries": "neck", "units": [{"unit": "alpha"}]}
    est = redo_form.estimate(work, ["alpha", "beta"], cfg, env)
    a = est["alpha"]
    assert a["visits"] == a["merged_in_code"] + a["merges_to_buy"]
    assert a["entries_changed"] == a["entry_reads_at_most"] >= a["merges_to_buy"]
    # Entry 1 has the delivered job's verdict; entry 2 was never decided: paid.
    assert (a["preincident_verdicts_reused"], a["preincident_verdicts_paid"]) == (1, 1)
    assert "short_forms_reused" not in a  # every short form is paid
    assert est["beta"] == {"error": "no clusters.md saved"}
    assert "preincident_verdicts_paid" not in redo_form.estimate(work, ["alpha"], cfg)["alpha"]
