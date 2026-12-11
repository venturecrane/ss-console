"""The paid sample of a few visits (``medchron/visits/sample``), at $0 on the
fictional sample matter with a scripted client.

The front half of the sample build runs as ``test_visit_first_path``'s does,
then the real ``visit_cut`` labels every page (the stand-in answers it), which
saves the labeller's answers in the run. The sample then cuts from those saved
answers alone, writes the named visits with the real writer and checks each
with the real ``visit_check``, into a scratch dir.

What it proves: only the named visits reach the writer, and no labelling
request is made; nothing under the job's slug dir is written; a cap below the
first call stops it before that call; and a page with no saved label refuses
it before anything is spent.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs.medchron import config as config_mod
from jobs.medchron.sample import pipeline, spec
from jobs.medchron.visits import index as IX, packets as K, sample as S
from jobs.stages import visit_cut
from test_visit_first_path import MATTER, SPECS, VISIT_HEAD, StandInWriter


class Writer(StandInWriter):
    """The stand-in writer, and a repair answer that changes nothing."""

    def __init__(self, heading: str) -> None:
        super().__init__(heading)
        self.repairs: list[str] = []

    def answer(self, text: str) -> str:
        if text.lstrip().startswith("{") and '"paragraphs"' in text:
            with self.lock:
                self.repairs.append(text)
            return json.dumps({"replace": [], "add": []})
        return super().answer(text)


#: The console's rate card, read from this checkout: CI installs the runner as a package, so the sample's own
#: fallback (beside its installed file) does not reach the checkout.
CARD = Path(__file__).resolve().parents[3] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


@pytest.fixture(autouse=True)
def _card(monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs import budget

    monkeypatch.setenv(budget.PRICING_ENV, str(CARD))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    plan = spec.load(SPECS / f"{MATTER}.yaml")
    root = tmp_path_factory.mktemp("visit-sample")
    b = pipeline.Build(plan, root)
    blobs = pipeline.write_records(plan, root / "records", b.log.append)
    (root / "job").mkdir(parents=True)
    (root / "job" / "job.yaml").write_text(yaml.safe_dump(pipeline._job_yaml(plan, root), sort_keys=False))
    (root / "job" / "firm.yaml").write_text(yaml.safe_dump(pipeline.firm_config(plan), sort_keys=False))
    pipeline._lay_out(b, blobs)
    sr = pipeline._stage_run(b)
    pipeline._seed_front(b, sr)
    d = b.slug_dir / "runs" / b.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    labeller = Writer(plan.encounters[0].paras[0].heading)
    sr = replace(pipeline._stage_run(b), client_factory=lambda: labeller)
    mp = pytest.MonkeyPatch()
    mp.setattr(K, "PACKET_SHARE", 0.02)
    try:
        assert visit_cut.run(sr) == 0, "\n".join(b.log[-30:])
    finally:
        mp.undo()
    rec = json.loads((d / "visits.json").read_text(encoding="utf-8"))
    vids = sorted({p["vid"] for p in rec["packets"] if p["kind"] == "visit"})
    multi = [v for v in vids if sum(1 for p in rec["packets"] if p["vid"] == v) > 1]
    return {"plan": plan, "root": root, "d": d, "vids": vids, "multi": multi,
            "cfg": config_mod.load(str(root / "job" / "firm.yaml")), "heading": plan.encounters[0].paras[0].heading}  # fmt: skip


def _tree(top: Path) -> dict[str, str]:
    return {str(p.relative_to(top)): hashlib.sha256(p.read_bytes()).hexdigest() for p in top.rglob("*") if p.is_file()}


def _run(
    built: dict[str, Any], d: Path, vids: list[str], cap: float, stamp: str, resume: Path | None = None
) -> tuple[int, list[str], Writer]:
    w = Writer(built["heading"])
    mp = pytest.MonkeyPatch()
    mp.setattr(K, "PACKET_SHARE", 0.02)  # the cut the job's run made
    try:
        rc, lines = S.run(built["root"] / "job", d, vids, cap, built["cfg"], client_factory=lambda: w, stamp=stamp,
                          resume=resume)  # fmt: skip
    finally:
        mp.undo()
    return rc, lines, w


def test_only_the_named_visits_are_written_and_checked_and_nothing_of_the_job_changes(built):
    named = ([*built["multi"][:1]] + [v for v in built["vids"] if v not in built["multi"]][:1])[:2]
    slug = built["d"].parent.parent
    before = _tree(slug)
    rc, lines, w = _run(built, built["d"], named, 50.0, "t1")
    assert rc == 0, lines
    assert len(w.repairs) <= len(named), "one repair per visit at most"
    assert all("passed" in ln or "HELD" in ln for ln in lines if ln[:1] == "v"), lines
    assert not w.index, "no labelling request: the saved answers are read"
    got = {VISIT_HEAD.match(t).group(1) for t in w.requests}  # type: ignore[union-attr]
    assert got == set(named), (got, named)
    if built["multi"]:
        assert sum(1 for t in w.requests if t.startswith(f"[visit {named[0]} ")) > 1, "every part of the visit"
    assert _tree(slug) == before, "nothing under the job's slug dir is written"
    scratch = slug.parent / S.SAMPLES / f"{built['d'].name}-t1"
    assert (scratch / "runs" / built["d"].name / "visits.json").is_file()
    for v in named:
        row = next(ln for ln in lines if ln.startswith(f"{v}:"))
        assert "entry words" in row and "held_by_class" in row and "reported_by_class" in row and "spend" in row
        for said in (
            "rows extracted",
            "rows after merge",
            "ceiling",
            "missing rows after repair",
            "stray numbers",
            "repeats",
        ):  # the fact-list writer's lines (``compose_facts``)
            assert said in row, (said, row)
    assert any(ln.startswith("residual windows:") for ln in lines), lines
    assert lines[-1].startswith("total spend")


def test_a_cap_below_the_first_call_stops_before_it(built):
    rc, lines, w = _run(built, built["d"], built["vids"][:2], 0.000001, "t2")
    assert rc == 1, lines
    assert not w.requests and not w.repairs, "the call that would pass the cap is never made"
    assert any("STOPPED" in ln for ln in lines) and "stopped before" in lines[-1]


def test_a_page_with_no_saved_label_refuses_before_any_call(built, tmp_path):
    slug = built["d"].parent.parent
    copy = tmp_path / "data" / slug.name
    shutil.copytree(slug, copy)
    answers = sorted((copy / "runs" / built["d"].name / IX.DIR).glob("*"))
    assert answers, "the run saved its labeller answers"
    answers[0].unlink()
    rc, lines, w = _run(built, copy / "runs" / built["d"].name, built["vids"][:1], 50.0, "t3")
    assert rc == 2 and lines[0].startswith("REFUSED") and "no saved label" in lines[0], lines
    assert not w.requests and not w.index


def test_a_visit_with_no_packet_is_refused(built):
    rc, lines, w = _run(built, built["d"], ["v999"], 50.0, "t4")
    assert rc == 2 and "v999" in lines[0] and not w.requests


def test_resume_carries_on_in_the_earlier_scratch_dir_and_writes_no_visit_twice(built):
    named = built["vids"][:1]
    rc, lines, w = _run(built, built["d"], named, 50.0, "t5")
    assert rc == 0 and w.requests, lines
    scratch = built["d"].parent.parent.parent / S.SAMPLES / f"{built['d'].name}-t5"
    rc, lines, w2 = _run(built, built["d"], named, 50.0, "ignored", resume=scratch)
    assert rc == 0 and lines[0].endswith(str(scratch)), lines
    assert not w2.requests, "a visit already written is not written again"
    assert not (scratch.parent / f"{built['d'].name}-ignored").exists()


def test_resume_into_a_dir_that_is_no_sample_is_refused(built, tmp_path):
    rc, lines, w = _run(built, built["d"], built["vids"][:1], 50.0, "t6", resume=tmp_path / "nothing")
    assert rc == 2 and "no earlier sample" in lines[0] and not w.requests
